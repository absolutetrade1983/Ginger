from datetime import datetime, timedelta

import pandas as pd
from fyers_apiv3 import fyersModel
from fyers_apiv3.fyersModel import SessionModel

from ginger.config import IST, secret

# Fyers token roz expire hota hai, isliye us din ke liye hi valid rakhte hain.
_state = {"token": None, "day": None}


def _today():
    return datetime.now(IST).date()


def is_logged_in() -> bool:
    return _state["token"] is not None and _state["day"] == _today()


def _session() -> SessionModel:
    return SessionModel(
        client_id=secret("FYERS_APP_ID"),
        redirect_uri=secret("FYERS_REDIRECT_URI"),
        response_type="code",
        state="ginger",
        secret_key=secret("FYERS_SECRET_ID"),
        grant_type="authorization_code",
    )


def login_url() -> str:
    return _session().generate_authcode()


def exchange_auth_code(auth_code: str) -> None:
    s = _session()
    s.set_token(auth_code)
    resp = s.generate_token()
    if resp.get("s") != "ok" or "access_token" not in resp:
        raise RuntimeError(f"Fyers token error: {resp.get('message', resp)}")
    _state.update(token=resp["access_token"], day=_today())


def _client():
    if not is_logged_in():
        raise RuntimeError("Fyers login karein (Login tab)")
    return fyersModel.FyersModel(
        client_id=secret("FYERS_APP_ID"),
        token=_state["token"],
        is_async=False,
        log_path="",
    )


def fetch_crude_candles(symbol: str, days: int = 5, resolution: str = "5") -> pd.DataFrame:
    now = datetime.now(IST)
    data = {
        "symbol": symbol,
        "resolution": resolution,
        "date_format": "1",
        "range_from": (now - timedelta(days=days)).strftime("%Y-%m-%d"),
        "range_to": now.strftime("%Y-%m-%d"),
        "cont_flag": "1",
    }
    r = _client().history(data=data)
    if r.get("s") != "ok":
        raise RuntimeError(f"Fyers history error: {r.get('message', r)}")
    df = pd.DataFrame(r["candles"], columns=["epoch", "open", "high", "low", "close", "volume"])
    df["datetime"] = pd.to_datetime(df["epoch"], unit="s", utc=True).dt.tz_convert(IST)
    return df.drop(columns=["epoch"])


def ltp(symbol: str) -> float:
    """Ek symbol (jaise option leg) ka last traded price."""
    r = _client().quotes(data={"symbols": symbol})
    if r.get("s") != "ok" or not r.get("d"):
        raise RuntimeError(f"Fyers quote error for {symbol}: {r}")
    item = r["d"][0]
    v = item.get("v", {}) if isinstance(item, dict) else {}
    if "lp" not in v:
        raise RuntimeError(f"Fyers quote mein 'lp' nahi mila for {symbol}: {item}")
    return float(v["lp"])
