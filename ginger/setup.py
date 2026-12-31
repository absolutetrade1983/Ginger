"""
Simple price action setup (beginner friendly) with locked levels.

Trend : EMA20 vs EMA50 (closed candle).
Entry : trend ke andar pullback. Pichli 2-3 candles mein EMA20 ke paas touch,
        aur signal candle EMA20 ke trend wali side par band hui.
SL    : signal candle ka low (BUY) / high (SELL), ATR ke bounds ke saath.
Target: 1:2 risk-reward.

Signal candle: LIVE_CANDLE=1 par latest (iloc[-1]), warna closed (iloc[-2]).
"""
import os

import numpy as np
import pandas as pd

RR = 2.0
MIN_SL_ATR = 0.25
MAX_SL_ATR = 4.0
MIN_BARS = 55
PULLBACK_TOL = 0.0025  # 0.25% tolerance
# 1 = latest (forming) candle par signal (fast, bar ke beech mein flip ho sakta hai)
# 0 = sirf closed candle par signal (slow, lekin stable)
LIVE_CANDLE = os.getenv("LIVE_CANDLE", "1") == "1"

# In-memory lock taaki ek baar generate hone par har tick par change na ho
_LOCKED_SETUPS = {}


def _ema(s: pd.Series, n: int) -> pd.Series:
    return s.astype(float).ewm(span=n, adjust=False).mean()


def _atr(df: pd.DataFrame, n: int = 14) -> pd.Series:
    high = df["high"].astype(float)
    low = df["low"].astype(float)
    close = df["close"].astype(float)
    tr = pd.concat(
        [high - low, (high - close.shift()).abs(), (low - close.shift()).abs()],
        axis=1,
    ).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False).mean()


def _sig_idx(df: pd.DataFrame) -> int:
    """Signal candle ka index: LIVE_CANDLE par latest (-1), warna closed (-2)."""
    return len(df) - 1 if LIVE_CANDLE else len(df) - 2


def trend(df: pd.DataFrame) -> int:
    """+1 uptrend (EMA20 > EMA50), -1 downtrend (EMA20 < EMA50), 0 nahi."""
    e20 = _ema(df["close"], 20)
    e50 = _ema(df["close"], 50)
    i = _sig_idx(df)
    e20_v, e50_v = float(e20.iloc[i]), float(e50.iloc[i])
    if e20_v > e50_v:
        return 1
    if e20_v < e50_v:
        return -1
    return 0


def trigger(df: pd.DataFrame) -> int:
    """Pullback trigger. +1 BUY, -1 SELL, 0 none."""
    e20 = _ema(df["close"], 20)
    i = _sig_idx(df)
    c = df.iloc[i]
    e_c = float(e20.iloc[i])
    c_open, c_close = float(c["open"]), float(c["close"])

    start = max(0, i - 3)
    prev_slice = df.iloc[start:i]
    ema_slice = e20.iloc[start:i]

    if prev_slice.empty:
        return 0

    touched_bull = any(
        float(row["low"]) <= float(ema_val) * (1.0 + PULLBACK_TOL)
        for (_, row), ema_val in zip(prev_slice.iterrows(), ema_slice)
    )
    touched_bear = any(
        float(row["high"]) >= float(ema_val) * (1.0 - PULLBACK_TOL)
        for (_, row), ema_val in zip(prev_slice.iterrows(), ema_slice)
    )

    if c_close > c_open and c_close > e_c and touched_bull:
        return 1
    if c_close < c_open and c_close < e_c and touched_bear:
        return -1
    return 0


def setup(df: pd.DataFrame) -> dict:
    i = _sig_idx(df) if df is not None and len(df) >= 2 else -2
    candle_ts = (
        pd.to_datetime(df["datetime"].iloc[i]).isoformat()
        if "datetime" in df.columns
        else str(df.index[i])
    )
    result = {
        "signal": "HOLD",
        "trend": 0,
        "trigger": 0,
        "sl": None,
        "target": None,
        "signal_candle": candle_ts,
        "reason": "HOLD",
    }
    if df is None or len(df) < MIN_BARS:
        result["reason"] = f"data kam hai ({0 if df is None else len(df)} < {MIN_BARS})"
        return result

    t = trend(df)
    g = trigger(df)
    result["trend"] = t
    result["trigger"] = g

    if t == 0:
        result["reason"] = "EMA20 aur EMA50 barabar hain, trend nahi hai"
        return result
    if t != g:
        name = "bullish" if t == 1 else "bearish"
        result["reason"] = f"Trend {name} hai par pullback + {name} candle abhi nahi bani"
        return result

    atr_val = float(_atr(df).iloc[_sig_idx(df)])
    if not np.isfinite(atr_val) or atr_val <= 0.0:
        result["reason"] = "ATR invalid hai"
        return result

    c = df.iloc[_sig_idx(df)]
    price = float(df["close"].iloc[-1])

    if t == 1:
        sl = float(c["low"])
        if (price - sl) < MIN_SL_ATR * atr_val:
            sl = price - MIN_SL_ATR * atr_val
        risk = price - sl
        if risk <= 0.0 or risk > MAX_SL_ATR * atr_val:
            result["reason"] = "BUY SL/risk ATR range ke bahar hai"
            return result
        result.update(signal="BUY", sl=sl, target=price + RR * risk, reason="OK")
    else:
        sl = float(c["high"])
        if (sl - price) < MIN_SL_ATR * atr_val:
            sl = price + MIN_SL_ATR * atr_val
        risk = sl - price
        if risk <= 0.0 or risk > MAX_SL_ATR * atr_val:
            result["reason"] = "SELL SL/risk ATR range ke bahar hai"
            return result
        result.update(signal="SELL", sl=sl, target=price - RR * risk, reason="OK")

    return result


def explain(df: pd.DataFrame) -> dict:
    s = setup(df)
    return {
        "trend": s["trend"],
        "trigger": s["trigger"],
        "reason": s["reason"],
    }
