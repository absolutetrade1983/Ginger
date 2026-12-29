"""
Simple price action setup (beginner friendly).

Trend : EMA20 vs EMA50 (closed candle).
Entry : trend ke andar pullback. Pichli candle ne EMA20 ko chhua, aur
        signal candle EMA20 ke trend wali side par band hui, sahi color ke saath.
SL    : signal candle ka low (BUY) / high (SELL), ATR ke bounds ke saath.
Target: 1:2 risk-reward.

Closed candle = iloc[-2]. Forming candle (iloc[-1]) sirf price ke liye.
"""
import numpy as np
import pandas as pd

RR = 2.0
MIN_SL_ATR = 0.25
MAX_SL_ATR = 3.5
MIN_BARS = 55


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
    BUY : pichli candle ka low EMA20 ke neeche/barabar tha, aur
          signal candle green hai aur EMA20 ke upar band hui.
    SELL: pichli candle ka high EMA20 ke upar/barabar tha, aur
          signal candle red hai aur EMA20 ke neeche band hui.
    """
    e20 = _ema(df["close"], 20)
    p, c = df.iloc[-3], df.iloc[-2]
    e_p, e_c = float(e20.iloc[-3]), float(e20.iloc[-2])

    p_low, p_high = float(p["low"]), float(p["high"])
    c_open, c_close = float(c["open"]), float(c["close"])

    if c_close > c_open and c_close > e_c and p_low <= e_p:
        return 1
    if c_close < c_open and c_close < e_c and p_high >= e_p:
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
    }
    if df is None or len(df) < MIN_BARS:
        return result

    t = trend(df)
    g = trigger(df)
    result["trend"] = t
    result["trigger"] = g

    if t == 0 or t != g:
        return result

    atr_val = float(_atr(df).iloc[-2])
    if not np.isfinite(atr_val) or atr_val <= 0.0:
        return result

    c = df.iloc[-2]
    price = float(df["close"].iloc[-1])

    if t == 1:
        sl = float(c["low"])
        if (price - sl) < MIN_SL_ATR * atr_val:
            sl = price - MIN_SL_ATR * atr_val
        risk = price - sl
        if risk <= 0.0 or risk > MAX_SL_ATR * atr_val:
            return result
        result.update(signal="BUY", sl=sl, target=price + RR * risk)
    else:
        sl = float(c["high"])
        if (sl - price) < MIN_SL_ATR * atr_val:
            sl = price + MIN_SL_ATR * atr_val
        risk = sl - price
        if risk <= 0.0 or risk > MAX_SL_ATR * atr_val:
            return result
        result.update(signal="SELL", sl=sl, target=price - RR * risk)

    return result


def explain(df: pd.DataFrame) -> dict:
    """Diagnostic: signal kyun HOLD hai. Trade logic nahi badalta."""
    if df is None or len(df) < MIN_BARS:
        return {"reason": f"data kam hai ({0 if df is None else len(df)} < {MIN_BARS})"}
    t = trend(df)
    g = trigger(df)
    info = {"trend": t, "trigger": g}
    if t == 0:
        info["reason"] = "EMA20 aur EMA50 barabar hain, trend nahi hai"
    elif t != g:
        name = "bullish" if t == 1 else "bearish"
        info["reason"] = f"Trend {name} hai par pullback + {name} candle abhi nahi bani"
    else:
        info["reason"] = "Trend + pullback trigger ok; SL/risk check baaki"
    return info
