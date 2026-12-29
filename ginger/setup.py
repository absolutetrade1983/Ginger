"""
Simple price action setup (beginner friendly).

Trend : EMA20 vs EMA50 (closed candle).
Entry : trend ke andar pullback. Pichli 2-3 candles mein EMA20 ke paas touch,
        aur signal candle EMA20 ke trend wali side par band hui.
SL    : signal candle ka low (BUY) / high (SELL), ATR ke bounds ke saath.
Target: 1:2 risk-reward.

Closed candle = iloc[-2]. Forming candle (iloc[-1]) sirf price ke liye.
"""
import numpy as np
import pandas as pd

RR = 2.0
MIN_SL_ATR = 0.25
MAX_SL_ATR = 4.0
MIN_BARS = 55
PULLBACK_TOL = 0.0025  # 0.25% tolerance taaki exact touch na chhoote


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


def trend(df: pd.DataFrame) -> int:
    """+1 uptrend (EMA20 > EMA50), -1 downtrend (EMA20 < EMA50), 0 nahi."""
    e20 = _ema(df["close"], 20)
    e50 = _ema(df["close"], 50)
    e20_v, e50_v = float(e20.iloc[-2]), float(e50.iloc[-2])
    if e20_v > e50_v:
        return 1
    if e20_v < e50_v:
        return -1
    return 0


def trigger(df: pd.DataFrame) -> int:
    """
    Pullback trigger. +1 BUY, -1 SELL, 0 none.
    BUY : pichli 2-3 candles mein low EMA20 ke paas/neeche aaya ho,
          aur signal candle green ho aur EMA20 ke upar band hui ho.
    SELL: pichli 2-3 candles mein high EMA20 ke paas/upar gaya ho,
          aur signal candle red ho aur EMA20 ke neeche band hui ho.
    """
    e20 = _ema(df["close"], 20)
    c = df.iloc[-2]
    e_c = float(e20.iloc[-2])
    c_open, c_close = float(c["open"]), float(c["close"])

    lookback_start = max(0, len(df) - 5)
    prev_slice = df.iloc[lookback_start:-2]
    ema_slice = e20.iloc[lookback_start:-2]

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
    candle_ts = (
        pd.to_datetime(df["datetime"].iloc[-2]).isoformat()
        if "datetime" in df.columns
        else str(df.index[-2])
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

    atr_val = float(_atr(df).iloc[-2])
    if not np.isfinite(atr_val) or atr_val <= 0.0:
        result["reason"] = "ATR invalid hai"
        return result

    c = df.iloc[-2]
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
    """Diagnostic: signal kyun HOLD hai. Trade logic nahi badalta."""
    s = setup(df)
    return {
        "trend": s["trend"],
        "trigger": s["trigger"],
        "reason": s["reason"],
    }
