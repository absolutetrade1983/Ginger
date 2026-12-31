import concurrent.futures as cf
from datetime import datetime

import streamlit as st

from ginger import auth, fyers, levels, signal_engine, state, stocks
from ginger.config import COST_PER_ORDER, IST, MARKETS

st.set_page_config(page_title="GINGER AI", layout="wide")
st.title("GINGER AI")
st.caption("Trades background monitor (monitor.py) chalata hai. Ye page sirf dikhata hai.")
state.init_db()

MARKET_LABELS = {"NIFTY": "Nifty (options)", "CRUDEOIL": "Crude Oil MCX (spot)"}
TIMEFRAMES = [("5 min", "5"), ("15 min", "15"), ("30 min", "30")]
TREND_LABELS = {1: "Up", -1: "Down", 0: "Sideways"}
PEEK_TIMEOUT = 25  # seconds; isse zyada der lage to card par message dikhega

_EXECUTOR = cf.ThreadPoolExecutor(max_workers=12)

tab_signal, tab_login, tab_stocks = st.tabs(["Signal", "Login", "Stocks"])

# ---------- LOGIN ----------
with tab_login:
    st.subheader("Angel One (stocks ke liye)")
    if st.button("Angel One login"):
        try:
            auth.login()
            st.success("Angel One login ho gaya (24 ghante valid)")
        except Exception as e:
            st.error(str(e))
    st.caption("Status: " + ("logged in" if auth.is_logged_in() else "logged out"))

    st.divider()
    st.subheader("Fyers (Nifty premium aur Crude ke liye, roz subah ek baar)")
    code = st.query_params.get("auth_code")
    if code and not fyers.is_logged_in():
        try:
            fyers.exchange_auth_code(code)
            st.query_params.clear()
            st.success("Fyers connect ho gaya")
        except Exception as e:
            st.error(str(e))

    manual = st.text_input("Ya auth_code yahan paste karein")
    if st.button("Fyers connect karein") and manual:
        try:
            fyers.exchange_auth_code(manual.strip())
            st.success("Fyers connect ho gaya")
        except Exception as e:
            st.error(str(e))

    st.caption("Fyers status: " + ("connected (aaj ke liye)" if fyers.is_logged_in() else "not connected"))


# ---------- SIGNAL ----------
def _fmt_num(val, decimals: int = 2) -> str:
    if val is None:
        return "—"
    try:
        return f"{float(val):.{decimals}f}"
    except Exception:
        return str(val)


def _fmt_oi(val) -> str:
    if val is None:
        return "—"
    try:
        n = float(val)
    except Exception:
        return str(val)
    if abs(n) >= 1_000_000:
        return f"{n / 1_000_000:.2f}M"
    if abs(n) >= 1_000:
        return f"{n / 1_000:.2f}K"
    return f"{n:.0f}"


def _fmt_ts(val) -> str:
    if val is None:
        return ""
    if isinstance(val, datetime):
        return val.astimezone(IST).strftime("%Y-%m-%d %H:%M:%S") if val.tzinfo else val.strftime("%Y-%m-%d %H:%M:%S")
    txt = str(val).strip()
    if not txt or txt in {"—", "None", "null"}:
        return ""
    return txt.replace("T", " ")[:19]


def _trade_created_at(trade: dict) -> str:
    for key in ("entry_time", "created_at", "created_time", "timestamp", "signal_candle"):
        formatted = _fmt_ts(trade.get(key))
        if formatted:
            return formatted
    return "—"


def trades_view(market: str) -> None:
    trades = state.trades_for_day(market, datetime.now(IST).date())
    if not trades:
        st.write("Aaj abhi koi trade nahi")
        return

    closed_net = 0.0
    open_gross = 0.0
    rows = []
    for t in trades:
        if t["status"] == "closed":
            closed_net += t["net_pnl"] or 0
        elif t.get("last_price"):
            open_gross += levels.trade_pnl(
                t["position"], t["entry_price"], t["last_price"], t["lot_size"], t["lots"], 0
            )["gross"]
        rows.append({
            "ID": t["id"],
            "Created At": _trade_created_at(t),
            "Signal": t["signal"],
            "Symbol": t["symbol"],
            "Entry": round(t["entry_price"], 2),
            "SL": t["sl"],
            "TF": t.get("timeframe", "5"),
            "Target": t["target"],
            "Last": t.get("last_price"),
            "Status": t["status"],
            "Exit": t["exit_price"],
            "Reason": t["exit_reason"],
            "Net P&L": t["net_pnl"],
            "R": t["r_multiple"],
        })

    c1, c2, c3 = st.columns(3)
    c1.metric("Closed net P&L", f"₹{closed_net:,.0f}")
    c2.metric("Open P&L (gross)", f"₹{open_gross:,.0f}")
    c3.metric("Open trades", sum(1 for t in trades if t["status"] == "open"))
    st.dataframe(rows, hide_index=True, use_container_width=True)
    st.caption(f"Costs estimate: ₹{COST_PER_ORDER:.0f} per order")


def _trade_for_candle(trades: list, candle: str | None, tf: str) -> dict | None:
    if not candle:
        return None
    for t in trades:
        if t.get("timeframe") == tf and t.get("signal_candle") == candle:
            return t
    return None


def _trade_t1_t2(trade: dict) -> tuple[float | None, float | None]:
    """NIFTY premium trade: T1 = entry x 1.15 (trade record mein), T2 = target.
    Purane trades (bina t1 ke): T1 = entry se 1R, T2 = target (2R)."""
    entry = trade.get("entry_price")
    if entry is None:
        return None, None
    if trade.get("t1") is not None:
        return trade["t1"], trade.get("target")
    risk = trade.get("risk")
    if not risk and trade.get("sl") is not None:
        risk = abs(entry - trade["sl"])
    if not risk:
        return None, trade.get("target")
    sign = 1 if trade.get("position") == levels.LONG else -1
    t1 = entry + sign * risk
    t2 = trade.get("target")
    if t2 is None:
        t2 = entry + sign * 2 * risk
    return t1, t2


def _render_horizontal_card(market: str, tf_label: str, tf_val: str, v: dict, trades: list) -> None:
    s = v["setup"]
    sig = s["signal"]
    trend_txt = TREND_LABELS.get(s["trend"], str(s["trend"]))
    candle_raw = s.get("signal_candle")
    candle_txt = _fmt_ts(candle_raw) or "—"
    trade = _trade_for_candle(trades, candle_raw, tf_val)

    opt = v.get("option") or {}
    oi = v.get("oi") or {}

    with st.container(border=True):
        if trade:
            if market == "NIFTY":
                strike = opt.get("strike")
                opt_type = opt.get("option_type", "")
                title = f"{sig} {strike} {opt_type}".strip() if strike is not None else f"{sig} {opt_type}".strip()
            else:
                title = f"{sig} {MARKET_LABELS.get(market, market)}"
            st.markdown(f":red[**⚡ {title} @ ₹{_fmt_num(trade.get('entry_price'))}**]")

            t1, t2 = _trade_t1_t2(trade)
            levels_line = [
                f"T1: **₹{_fmt_num(t1)}**",
                f"T2: **₹{_fmt_num(t2)}**",
                f"SL: **₹{_fmt_num(trade.get('sl'))}**",
                f"Status: **{trade.get('status')}**",
            ]
            if trade.get("status") == "closed":
                levels_line.append(f"Exit: **₹{_fmt_num(trade.get('exit_price'))}** ({trade.get('exit_reason')})")
            st.markdown(" · ".join(levels_line))
        else:
            st.markdown(f"**{MARKET_LABELS.get(market, market)} — {sig}**")

        st.markdown(f"Trend: **{trend_txt}** · Signal: **{sig}**")

        if market == "NIFTY" and opt.get("strike") is not None:
            st.markdown(
                f"Strike: **{opt['strike']} {opt.get('option_type', '')}** · "
                f"Symbol: `{opt.get('symbol', '—')}`"
            )
        elif market == "NIFTY" and opt.get("error"):
            st.caption(f"Option leg: {opt['error']}")

        if market == "NIFTY":
            if oi.get("available"):
                st.markdown(" · ".join([
                    f"PCR: **{_fmt_num(oi.get('pcr'), 2)}**",
                    f"CE OI: **{_fmt_oi(oi.get('total_ce_oi'))}**",
                    f"PE OI: **{_fmt_oi(oi.get('total_pe_oi'))}**",
                    f"Bias: **{oi.get('bias')}**",
                ]))
            else:
                st.caption(f"OI: unavailable ({oi.get('reason') or 'no data'})")

        if market == "NIFTY" and v.get("premium_plan"):
            _render_premium_plan(v["premium_plan"], trade)

        sp = v.get("spot_plan")
        if market == "CRUDEOIL" and sp and not trade:
            st.markdown("**Expected move plan**")
            st.markdown(" · ".join([
                f"Expected move: **~{_fmt_num(sp.get('move_pts'))} pts**",
                f"Trigger: **₹{_fmt_num(sp.get('trigger'))}**",
                f"Chase limit: **₹{_fmt_num(sp.get('chase_max'))}**",
                f"Status: **{sp.get('status')}**",
            ]))
            st.caption(
                f"Closed candle {_fmt_num(sp.get('trigger'))} ke paar close ho to {sp.get('signal')} entry. "
                f"Basis: {sp.get('move_basis')}."
            )

        created_txt = _fmt_ts(s.get("created_at")) or "—"
        if trade:
            st.caption(
                f"Signal created: {created_txt} | Entry: {_trade_created_at(trade)} | "
                f"Timeframe: {tf_label} | Candle: {candle_txt}"
            )
        else:
            st.caption(
                f"Signal created: {created_txt} | Is candle ka trade nahi khula | "
                f"Timeframe: {tf_label} | Candle: {candle_txt}"
            )


def _render_premium_plan(pp: dict, trade: dict | None) -> None:
    """Premium entry plan: trigger, expected move, T1, T2, SL aur entry status."""
    st.markdown("**Premium entry plan**")
    st.markdown(" · ".join([
        f"Premium (abhi): **₹{_fmt_num(pp.get('ltp_now'))}**",
        f"Expected move: **~{_fmt_num(pp.get('move_pts'), 1)} pts**",
        f"Entry trigger: **₹{_fmt_num(pp.get('trigger'))}**",
    ]))
    st.markdown(" · ".join([
        f"T1: **₹{_fmt_num(pp.get('t1'))}**",
        f"T2: **₹{_fmt_num(pp.get('t2'))}**",
        f"SL: **₹{_fmt_num(pp.get('sl'))}**",
    ]))
    st.caption(
        f"Closed candle {_fmt_num(pp.get('trigger'))} ke upar close ho to {pp.get('signal')} entry. "
        f"Chase limit ₹{_fmt_num(pp.get('chase_max'))}. Basis: {pp.get('move_basis')}."
    )
    if trade:
        st.caption("Entry ho chuki hai.")
    elif pp.get("entry_ok"):
        st.caption(f"Entry condition poori hai: {pp.get('entry_why')}")
    else:
        st.caption(f"Entry abhi nahi: {pp.get('entry_why')}")


def _peek_with_timeout(market: str, tf_val: str) -> dict:
    fut = _EXECUTOR.submit(signal_engine.peek, market, timeframe=tf_val)
    return fut.result(timeout=PEEK_TIMEOUT)


@st.fragment(run_every=30)
def live(market: str) -> None:
    st.caption(f"Last refresh: {datetime.now(IST).strftime('%H:%M:%S')} IST")

    if market == "CRUDEOIL" and not fyers.is_logged_in():
        st.warning("Crude ke liye pehle Fyers login karein (Login tab).")
        return
    if market == "NIFTY" and not fyers.is_logged_in():
        st.warning("Nifty premium ke liye pehle Fyers login karein (Login tab).")
        return

    trades_today = state.trades_for_day(market, datetime.now(IST).date())
    for tf_label, tf_val in TIMEFRAMES:
        st.subheader(f"Time Frame {tf_label} Signal")
        try:
            v = _peek_with_timeout(market, tf_val)
            _render_horizontal_card(market, tf_label, tf_val, v, trades_today)
        except cf.TimeoutError:
            st.warning(
                f"{tf_label}: {PEEK_TIMEOUT} second mein data nahi aaya. "
                "Fyers ya candle source slow hai ya atka hua hai. 30 second mein auto retry hoga."
            )
        except Exception as e:
            st.error(f"{tf_label}: {type(e).__name__}: {e}")

    st.divider()
    trades_view(market)
    st.caption("Har 30 second mein refresh. Trades background monitor kholta aur band karta hai.")


with tab_signal:
    market = st.radio("Market", list(MARKETS), format_func=lambda m: MARKET_LABELS[m], horizontal=True)
    live(market)

# ---------- STOCKS ----------
with tab_stocks:
    q = st.text_input("Stock/symbol search (jaise RELIANCE)")
    if st.button("Search"):
        if not auth.is_logged_in():
            st.warning("Pehle Angel One login karein.")
        elif q:
            try:
                st.dataframe(stocks.search(q))
            except Exception as e:
                st.error(str(e))
