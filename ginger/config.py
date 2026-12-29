import calendar
import os
from datetime import datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

load_dotenv()

IST = ZoneInfo("Asia/Kolkata")
DB_PATH = Path(os.getenv("GINGER_DB", "data/ginger.db"))

# Risk settings
SL_PCT = float(os.getenv("SL_PCT", "0.25"))                 # option premium ka 25% SL
RR = float(os.getenv("RR", "2.0"))                          # risk : reward = 1 : 2
MAX_OPEN_TRADES = int(os.getenv("MAX_OPEN_TRADES", "3"))    # ek time par max khule trades
FLIP_CLOSES = os.getenv("FLIP_CLOSES", "1") == "1"         # opposite signal aaye to opposite trades band karo
COST_PER_ORDER = float(os.getenv("COST_PER_ORDER", "40"))   # estimate: brokerage + taxes + slippage per order (Rs)
MONITOR_SECONDS = int(os.getenv("MONITOR_SECONDS", "30"))


def secret(name: str, default=None):
    """Pehle Streamlit secrets, phir environment variable."""
    try:
        import streamlit as st
        if name in st.secrets:
            return st.secrets[name]
    except Exception:
        pass
    return os.getenv(name, default)


def crude_front_month(now: datetime | None = None) -> str:
    """Approximate front-month CRUDEOILM symbol. Galat lage to CRUDE_SYMBOL secret mein exact symbol daal dein."""
    ref = now or datetime.now(IST)
    y, m = ref.year, ref.month
    if ref.day > 17:
        m += 1
        if m == 13:
            m, y = 1, y + 1
    return f"MCX:CRUDEOILM{str(y)[2:]}{calendar.month_abbr[m].upper()}FUT"


MARKETS = {
    "NIFTY": {
        "mode": "options",
        "session_end": time(15, 30),
        "source": "fyers",
        "spot_symbol": secret("NIFTY_SPOT_SYMBOL", "NSE:NIFTY50-INDEX"),
        "symbol": secret("NIFTY_SYMBOL", "NIFTY 50"),
        "lot_size": int(secret("NIFTY_LOT_SIZE", 75)),      # NSE se current lot size verify karein
        "lots": int(secret("NIFTY_LOTS", 1)),
    },
    "CRUDEOIL": {
        "mode": "spot",
        "session_end": time(23, 30),
        "source": "fyers",
        "symbol": secret("CRUDE_SYMBOL") or crude_front_month(),
        "lot_size": 10,                                       # CRUDEOILM ka lot (barrels)
        "lots": int(secret("CRUDE_LOTS", 1)),
    },
}
