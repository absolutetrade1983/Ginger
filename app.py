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
        entry_time = str(t.get("entry_time") or "")
        rows.append({
            "ID": t["id"],
            "Created At": entry_time.replace("T", " ")[:19] if entry_time else "—",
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


def _render_vertical_card(market: str, tf_label: str, tf_val: str, v: dict, trades: list) -> None:
    s = v["setup"]
    sig = s["signal"]
    trend_txt = TREND_LABELS.get(s["trend"], str(s["trend"]))
    candle_raw = s.get("signal_candle")
    candle_txt = str(candle_raw or "—").replace("T", " ")[:19]
    trade = _trade_for_candle(trades, candle_raw, tf_val)
    reason_txt = (v.get("why") or {}).get("reason") or s.get("reason") or "—"

    with st.container(border=True):
        st.markdown(f"**{MARKET_LABELS.get(market, market)} — {sig}**")
        st.write(f"**Spot Ref:** {_fmt_num(v.get('spot'))}")
        st.write(f"**Trend:** {trend_txt}")
        st.caption(f"Reason: {reason_txt}")

        if market == "NIFTY":
            opt = v.get("option") or {}
            if opt.get("error"):
                st.caption(f"Option info: {opt['error']}")
            elif opt:
                strike = opt.get("strike")
                opt_type = opt.get("option_type", "")
                strike_label = f"{strike} {opt_type}".strip() if strike is not None else (opt_type or "—")
                st.write(f"**Strike:** {strike_label}")
                st.write(f"**Symbol:** {opt.get('symbol') or '—'}")

            oi = v.get("oi") or {}
            if oi.get("available"):
                st.write(f"**OI Bias:** {oi.get('bias')} (PCR: {_fmt_num(oi.get('pcr'), 2)})")
                st.caption(f"CE OI: {_fmt_num(oi.get('total_ce_oi'), 0)} | PE OI: {_fmt_num(oi.get('total_pe_oi'), 0)}")
            else:
                st.caption(f"OI: unavailable ({oi.get('reason') or 'no data'})")

        if trade:
            entry_time_txt = str(trade.get("entry_time") or "—").replace("T", " ")[:19]
            st.markdown("**Trade (fixed levels)**")
            st.write(f"**Entry:** {_fmt_num(trade.get('entry_price'))}")
            st.write(f"**Entry Time:** {entry_time_txt}")
            st.write(f"**SL:** {_fmt_num(trade.get('sl'))}")
            st.write(f"**Target:** {_fmt_num(trade.get('target'))}")
            st.write(f"**Status:** {trade.get('status')}")
            if trade.get("status") == "closed":
                st.write(f"**Exit:** {_fmt_num(trade.get('exit_price'))} ({trade.get('exit_reason')})")
        elif sig != "HOLD":
            action_label = "Sell / Entry Ref" if sig == "SELL" else "Buy / Entry Ref"
            entry_ref = s.get("entry_ref") if s.get("entry_ref") is not None else v.get("spot")
            st.markdown("**Setup levels (locked preview)**")
            st.write(f"**{action_label}:** {_fmt_num(entry_ref)}")
            st.write(f"**SL:** {_fmt_num(s.get('sl'))}")
            st.write(f"**Target (TP):** {_fmt_num(s.get('target'))}")
            if market == "NIFTY":
                opt = v.get("option") or {}
                if not opt.get("error") and opt.get("ltp") is not None:
                    opt_entry = opt.get("entry") if opt.get("entry") is not None else opt.get("ltp")
                    st.write(f"**Option Entry (LTP ref):** {_fmt_num(opt_entry)}")
                    st.write(f"**Option LTP:** {_fmt_num(opt.get('ltp'))}")
                    st.write(f"**Option SL:** {_fmt_num(opt.get('sl'))}")
                    st.write(f"**Option Target:** {_fmt_num(opt.get('target'))}")
            st.caption("Is candle ka trade nahi khula (entry skip hua ya ye timeframe trade nahi leta)")

        st.caption(f"Timeframe: {tf_label} | Candle: {candle_txt}")


@st.fragment(run_every=30)
def live(market: str) -> None:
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
            v = signal_engine.peek(market, timeframe=tf_val)
            _render_vertical_card(market, tf_label, tf_val, v, trades_today)
        except Exception as e:
            st.error(f"{tf_label}: {e}")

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
