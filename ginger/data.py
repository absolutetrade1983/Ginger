import httpx
import pandas as pd

from ginger import fyers
from ginger.config import IST, MARKETS, secret

TWELVE_URL = "https://api.twelvedata.com/time_series"


def fetch_twelvedata(symbol: str, interval: str = "5min", outputsize: int = 200) -> pd.DataFrame:
    r = httpx.get(
        TWELVE_URL,
        params={
            "symbol": symbol,
            "interval": interval,
            "outputsize": outputsize,
            "timezone": "Asia/Kolkata",
            "apikey": secret("TWELVEDATA_API_KEY"),
        },
        timeout=15,
    )
    j = r.json()
    if j.get("status") == "error":
        raise RuntimeError(f"Twelve Data: {j.get('message', 'error')}")
    df = pd.DataFrame(j["values"]).iloc[::-1].reset_index(drop=True)
    for c in ["open", "high", "low", "close"]:
        df[c] = df[c].astype(float)
    df["datetime"] = pd.to_datetime(df["datetime"]).dt.tz_localize(IST)
    return df


def fetch_candles(market: str) -> pd.DataFrame:
    m = MARKETS[market]
    if m["source"] == "twelvedata":
        return fetch_twelvedata(m["symbol"])
    if m["source"] == "fyers":
        return fyers.fetch_crude_candles(m["symbol"])
    raise ValueError(f"Unknown source {m['source']}")
