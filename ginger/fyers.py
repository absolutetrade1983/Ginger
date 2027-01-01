import json
import os
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd
from fyers_apiv3 import fyersModel
from fyers_apiv3.fyersModel import SessionModel

from ginger.config import IST, secret

# Fyers token roz expire hota hai; disk par save karte hain taaki app.py aur monitor.py dono share kar sakein.
_TOKEN_FILE = Path("data/fyers_token.json")
_state = {"token": None, "day": None}


def _today():
    return datetime.now(IST).date()


def _load_token() -> None:
    if _state["token"] is not None and _state["day"] == _today():
        return
    if _TOKEN_FILE.exists():
        try:
            data = json.loads(_TOKEN_FILE.read_text(encoding="utf-8"))
            if data.get("day") == str(_today()) and data.get("token"):
                _state["token"] = data["token"]
                _state["day"] = _today()
        except Exception:
            pass


def _save_token(token: str) -> None:
    _state["token"] = token
    _state["day"] = _today()
    _TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
    _TOKEN_FILE.write_text(
        json.dumps({"token": token, "day": str(_today())}),
        encoding="utf-8",
    )


def is_logged_in() -> bool:
    _load_token()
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
    _save_token(resp["access_token"])


def _client():
    if not is_logged_in():
        raise RuntimeError("Fyers login karein (Login tab)")
    return fyersModel.FyersModel(
        client_id=secret("FYERS_APP_ID"),
        token=_state["token"],
        is_async=False,
        log_path="",
    )


# Candle cache: Fyers ki daily request limit (Standard plan: 5,000/day) bachane ke liye.
# Monitor.py aur app.py alag processes hain, isliye cache file par hai (data/candle_cache.json).
# Ek candle ka data sirf candle close hone par badalta hai, isliye har (symbol, resolution, days)
# ke liye har candle period mein sirf ek baar fetch karte hain.
_CANDLE_CACHE_FILE = Path("data/candle_cache.json")
_CANDLE_CACHE_GRACE_SECONDS = 20  # candle close ke baad Fyers ko data publish karne ka samay


def _bucket_start(dt: datetime, minutes: int) -> datetime:
    minute_of_day = dt.hour * 60 + dt.minute
    start = minute_of_day - minute_of_day % minutes
    return dt.replace(hour=start // 60, minute=start % 60, second=0, microsecond=0)


def _cache_fresh(fetched_at: datetime, now: datetime, minutes: int) -> bool:
    """Cached data tab tak valid hai jab tak usi candle period mein hain aur fetch grace ke baad hua tha."""
    bucket = _bucket_start(now, minutes)
    return (
        _bucket_start(fetched_at, minutes) == bucket
        and fetched_at >= bucket + timedelta(seconds=_CANDLE_CACHE_GRACE_SECONDS)
    )


def _load_candle_cache() -> dict:
    try:
        return json.loads(_CANDLE_CACHE_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save_candle_cache(cache: dict) -> None:
    try:
        _CANDLE_CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = _CANDLE_CACHE_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(cache), encoding="utf-8")
        os.replace(tmp, _CANDLE_CACHE_FILE)  # atomic: dusre process ko adhura file na mile
    except Exception:
        pass  # cache fail hone par bhi app chalna chahiye


def _rows_to_df(rows: list) -> pd.DataFrame:
    df = pd.DataFrame(rows, columns=["epoch", "open", "high", "low", "close", "volume"])
    df["datetime"] = pd.to_datetime(df["epoch"], unit="s", utc=True).dt.tz_convert(IST)
    return df.drop(columns=["epoch"])


def fetch_crude_candles(symbol: str, days: int = 5, resolution: str = "5") -> pd.DataFrame:
    now = datetime.now(IST)
    key = f"{symbol}|{resolution}|{days}"
    minutes = int(resolution) if str(resolution).isdigit() else None

    if minutes:
        entry = _load_candle_cache().get(key)
        if entry:
            try:
                fetched_at = datetime.fromisoformat(entry["fetched_at"]).astimezone(IST)
                if _cache_fresh(fetched_at, now, minutes):
                    return _rows_to_df(entry["candles"])
            except Exception:
                pass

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
        raise RuntimeError(f"Fyers history error for {symbol}: {r.get('message', r)}")
    candles = r.get("candles") or []
    if not candles:
        raise RuntimeError(f"Fyers ne {symbol} ke liye empty candles bheje")

    if minutes:
        cache = _load_candle_cache()
        cache[key] = {"fetched_at": now.isoformat(), "candles": candles}
        _save_candle_cache(cache)

    return _rows_to_df(candles)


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


def _oi_from_optionchain(client, underlying: str = "NSE:NIFTY50-INDEX") -> dict | None:
    if not hasattr(client, "optionchain"):
        return None
    try:
        resp = client.optionchain(data={"symbol": underlying, "strikecount": 6})
        if not isinstance(resp, dict) or resp.get("s") != "ok":
            return None
        data = resp.get("data") if isinstance(resp.get("data"), dict) else {}
        options_list = data.get("optionsChain") or []
        ce_oi = 0.0
        pe_oi = 0.0
        found = False
        for row in options_list:
            if not isinstance(row, dict):
                continue
            opt_type = str(row.get("option_type") or "").upper()
            oi_val = row.get("oi")
            if oi_val is not None:
                found = True
            oi = float(oi_val or 0.0)
            if opt_type == "CE":
                ce_oi += oi
            elif opt_type == "PE":
                pe_oi += oi
        if not found and ce_oi == 0.0 and pe_oi == 0.0:
            return None
        pcr = (pe_oi / ce_oi) if ce_oi > 0 else None
        if pcr is not None and pcr >= 1.1:
            bias = "BULLISH"
        elif pcr is not None and pcr <= 0.85:
            bias = "BEARISH"
        else:
            bias = "NEUTRAL"
        return {
            "available": True,
            "total_ce_oi": ce_oi,
            "total_pe_oi": pe_oi,
            "pcr": pcr,
            "bias": bias,
            "reason": None,
        }
    except Exception:
        return None


def fetch_oi_summary(symbols: list[str]) -> dict:
    """Option symbols ki list se CE/PE OI, PCR aur soft OI bias nikalta hai."""
    if not symbols:
        return {"available": False, "reason": "no symbols"}
    out = {
        "available": False,
        "total_ce_oi": 0.0,
        "total_pe_oi": 0.0,
        "pcr": None,
        "bias": "NEUTRAL",
        "reason": None,
    }
    try:
        client = _client()
        r = client.quotes(data={"symbols": ",".join(symbols[:50])})
        if r.get("s") == "ok":
            rows = r.get("d") or []
            ce_oi = 0.0
            pe_oi = 0.0
            found_oi = False
            for item in rows:
                if not isinstance(item, dict):
                    continue
                v = item.get("v") if isinstance(item.get("v"), dict) else {}
                sym = str(item.get("symbol") or v.get("symbol") or item.get("n") or "")
                raw_oi = v.get("oi", item.get("oi"))
                if raw_oi is not None:
                    found_oi = True
                oi = float(raw_oi or 0.0)
                if sym.endswith("CE"):
                    ce_oi += oi
                elif sym.endswith("PE"):
                    pe_oi += oi
            if found_oi or ce_oi > 0.0 or pe_oi > 0.0:
                pcr = (pe_oi / ce_oi) if ce_oi > 0 else None
                if pcr is not None and pcr >= 1.1:
                    bias = "BULLISH"
                elif pcr is not None and pcr <= 0.85:
                    bias = "BEARISH"
                else:
                    bias = "NEUTRAL"
                out.update(
                    available=True,
                    total_ce_oi=ce_oi,
                    total_pe_oi=pe_oi,
                    pcr=pcr,
                    bias=bias,
                    reason=None,
                )
                return out

        chain_summary = _oi_from_optionchain(client)
        if chain_summary:
            return chain_summary

        out["reason"] = "quotes/optionchain mein oi field nahi mila"
    except Exception as e:
        out["reason"] = str(e)
    return out
