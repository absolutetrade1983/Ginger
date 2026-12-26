"""
Trading setup: trend filter (EMA 20/50 + ADX 14) + price action trigger
(engulfing / pin bar). Trigger sirf trend ki direction mein valid hai.

Candles: closed candle = iloc[-2] (current forming candle ko nahi dekhte).
SL: signal candle ka low (BUY) / high (SELL). Target: risk ka 2 guna (1:2).
"""
import numpy as np
import pandas as pd

ADX_MIN = 20
RR = 2.0


def _ema(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(span=n, adjust=False).mean()


def adx(df: pd.DataFrame, n: int = 14):
    high, low, close = df.high, df.low, df.close
    up = high.diff()
    down = -low.diff()
    plus_dm = up.where((up > down) & (up > 0), 0.0)
    minus_dm = down.where((down > up) & (down > 0), 0.0)
    tr = pd.concat(
        [high - low, (high - close.shift()).abs(), (low - close.shift()).abs()], axis=1
    ).max(axis=1)
    atr = tr.ewm(alpha=1 / n, adjust=False).mean()
    plus = 100 * plus_dm.ewm(alpha=1 / n, adjust=False).mean() / atr
    minus = 100 * minus_dm.ewm(alpha=1 / n, adjust=False).mean() / atr
    dx = 100 * (plus - minus).abs() / (plus + minus).replace(0, np.nan)
    return dx.ewm(alpha=1 / n, adjust=False).mean(), plus, minus


def trend(df: pd.DataFrame) -> int:
    """+1 uptrend, -1 downtrend, 0 sideways/unclear."""
    e20, e50 = _ema(df.close, 20), _ema(df.close, 50)
    a, plus, minus = adx(df)
    if a.iloc[-2] < ADX_MIN:
        return 0
    if e20.iloc[-2] > e50.iloc[-2] and plus.iloc[-2] > minus.iloc[-2]:
        return 1
    if e20.iloc[-2] < e50.iloc[-2] and minus.iloc[-2] > plus.iloc[-2]:
        return -1
    return 0


def trigger(df: pd.DataFrame) -> int:
    """Closed candle par price action pattern. +1 bullish, -1 bearish, 0 none."""
    p, c = df.iloc[-3], df.iloc[-2]
    body = abs(c.close - c.open)
    upper = c.high - max(c.open, c.close)
    lower = min(c.open, c.close) - c.low
    bull_engulf = p.close < p.open and c.close > c.open and c.close >= p.open and c.open <= p.close
    bear_engulf = p.close > p.open and c.close < c.open and c.open >= p.close and c.close <= p.open
    hammer = body > 0 and lower >= 2 * body and upper <= body
    shooting = body > 0 and upper >= 2 * body and lower <= body
    if bull_engulf or hammer:
        return 1
    if bear_engulf or shooting:
        return -1
    return 0


def setup(df: pd.DataFrame) -> dict:
    t, g = trend(df), trigger(df)
    result = {
        "signal": "HOLD",
        "trend": t,
        "trigger": g,
        "sl": None,
        "target": None,
        "signal_candle": df.datetime.iloc[-2].isoformat(),
    }
    if t == 0 or t != g:
        return result  # trend nahi, ya trigger trend ke against hai

    c = df.iloc[-2]
    price = float(df.close.iloc[-1])
    if t == 1:
        sl = float(c.low)
        risk = price - sl
        if risk <= 0:
            return result
        result.update(signal="BUY", sl=sl, target=price + RR * risk)
    else:
        sl = float(c.high)
        risk = sl - price
        if risk <= 0:
            return result
        result.update(signal="SELL", sl=sl, target=price - RR * risk)
    return result
