from datetime import datetime

import streamlit as st

from ginger import auth, fyers, levels, signal_engine, state, stocks
from ginger.config import COST_PER_ORDER, IST, MARKETS

st.set_page_config(page_title="GINGER AI", layout="wide")
st.title("GINGER AI")
st.caption("Trades background monitor (monitor.py) chalata hai. Ye page sirf dikhata hai.")
state.init_db()

MARKET_LABELS = {"NIFTY": "Nifty (options)", "CRUDEOIL": "Crude Oil MCX (spot)"}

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

    if st.button("Fyers login link banao"):
        st.link_button("Fyers par login karein", fyers.login_url())

    manual = st.text_input("Ya auth_code yahan paste karein")
    if st.button("Fyers connect karein") and manual:
        try:
            fyers.exchange_auth_code(manual.strip())
            st.success("Fyers connect ho gaya")
        except Exception as e:
            st.error(str(e))

    st.caption("Fyers status: " + ("connected (aaj ke liye)" if fyers.is_logged_in() else "not connected"))


# ---------- SIGNAL ----------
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
            "Time": t["entry_time"][11:19],
            "Signal": t["signal"],
            "Symbol": t["symbol"],
            "Entry": round(t["entry_price"], 2),
            "SL": t["sl"],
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
    st.dataframe(rows, hide_index=True)
    st.caption(f"Costs estimate: ₹{COST_PER_ORDER:.0f} per order")


@st.fragment(run_every=30)
def live(market: str) -> None:
    if market == "CRUDEOIL" and not fyers.is_logged_in():
        st.warning("Crude ke liye pehle Fyers login karein (Login tab).")
        return
    if market == "NIFTY" and not fyers.is_logged_in():
        st.warning("Nifty premium ke liye pehle Fyers login karein (Login tab).")
        return
    try:
        v = signal_engine.peek(market)
    except Exception as e:
        st.error(str(e))
        return

    s = v["setup"]
    c1, c2, c3 = st.columns(3)
    c1.metric("Spot", f"{v['spot']:.2f}")
    c2.metric("Signal", s["signal"])
    c3.metric("Trend", {1: "Up", -1: "Down", 0: "Sideways"}[s["trend"]])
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
