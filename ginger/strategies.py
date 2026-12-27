"""
Strategy registry. Har strategy DataFrame leti hai aur
+1 (BUY), -1 (SELL) ya 0 (HOLD) return karti hai.
Naya strategy: sirf @strategy("naam") decorator wala function likhein.
"""
import pandas as pd

STRATEGIES = {}


def strategy(name: str):
    def deco(fn):
        STRATEGIES[name] = fn
        return fn
    return deco


@strategy("ema_9_21_cross")
def ema_cross(df: pd.DataFrame) -> int:
    e9 = df.close.ewm(span=9, adjust=False).mean()
    e21 = df.close.ewm(span=21, adjust=False).mean()
    if e9.iloc[-2] <= e21.iloc[-2] and e9.iloc[-1] > e21.iloc[-1]:
        return 1
    if e9.iloc[-2] >= e21.iloc[-2] and e9.iloc[-1] < e21.iloc[-1]:
        return -1
    return 0


@strategy("rsi_14")
def rsi(df: pd.DataFrame) -> int:
    d = df.close.diff()
    up = d.clip(lower=0).ewm(alpha=1 / 14, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / 14, adjust=False).mean()
    r = (100 - 100 / (1 + up / dn)).iloc[-1]
    if r < 30:
        return 1
    if r > 70:
        return -1
    return 0


@strategy("opening_range_breakout")
def orb(df: pd.DataFrame) -> int:
    # Sirf aaj ki pehli 6 candles (5-min => 09:15 se 09:45) ka range
    today = df[df["datetime"].dt.date == df["datetime"].iloc[-1].date()]
    if len(today) < 8:
        return 0
    rng = today.iloc[:6]
    last = today.close.iloc[-1]
    if last > rng.high.max():
        return 1
    if last < rng.low.min():
        return -1
    return 0
    def _pivots(df: pd.DataFrame, k: int = 3):
    """Swing high/low. Sirf wahi pivot jo k candles baad confirm ho chuka ho."""
    highs = df.high.values
    lows = df.low.values
    ph, pl = [], []
    for i in range(k, len(df) - k):
        if highs[i] == highs[i - k:i + k + 1].max():
            ph.append(highs[i])
        if lows[i] == lows[i - k:i + k + 1].min():
            pl.append(lows[i])
    return ph, pl


@strategy("hh_hl_pullback")
def hh_hl_pullback(df: pd.DataFrame) -> int:
    df = df.tail(80).reset_index(drop=True)
    if len(df) < 30:
        return 0

    ph, pl = _pivots(df, k=3)
    if len(ph) < 2 or len(pl) < 2:
        return 0

    h1, h2 = ph[-2], ph[-1]   # pichla aur latest swing high
    l1, l2 = pl[-2], pl[-1]   # pichla aur latest swing low
    last = df.iloc[-1]
    tol = 0.001 * last.close  # 0.1% ka tolerance

    # Uptrend (HH + HL): price HL ke paas aaye aur bullish candle bane
    if h2 > h1 and l2 > l1 and abs(last.low - l2) <= tol and last.close > last.open:
        return 1

    # Downtrend (LH + LL): price LH ke paas aaye aur bearish candle bane
    if h2 < h1 and l2 < l1 and abs(last.high - h2) <= tol and last.close < last.open:
        return -1

    return 0
