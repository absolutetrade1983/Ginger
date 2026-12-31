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
    trades = state.trades_for_
