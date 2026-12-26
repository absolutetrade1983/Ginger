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
