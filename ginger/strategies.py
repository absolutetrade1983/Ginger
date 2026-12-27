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
    def _smc_state(df: pd.DataFrame, k: int = 3, zone_life: int = 50):
    h, l, o, c = df.high.values, df.low.values, df.open.values, df.close.values
    n = len(df)
    trend = 0
    sh = sl = None                     # confirmed swing high / low: (bar, price)
    ev = {}                            # event naam -> bar index
    bull, bear = [], []                # zones: (low, high, created_bar)

    for t in range(2 * k, n):
        p = t - k                      # ye pivot ab confirm hua
        if h[p] == h[p - k:p + k + 1].max():
            sh = (p, h[p])
        if l[p] == l[p - k:p + k + 1].min():
            sl = (p, l[p])

        # Liquidity sweep
        if sl and l[t] < sl[1] and c[t] > sl[1]:
            ev["sweep_bull"] = t
            sl = None
        if sh and h[t] > sh[1] and c[t] < sh[1]:
            ev["sweep_bear"] = t
            sh = None

        # BOS / CHoCH + order block
        if sh and c[t] > sh[1]:
            trend = 1
            ev["bull_break"] = t
            for j in range(t - 1, sh[0] - 1, -1):
                if c[j] < o[j]:
                    bull.append((l[j], h[j], t))
                    break
            sh = None
        if sl and c[t] < sl[1]:
            trend = -1
            ev["bear_break"] = t
            for j in range(t - 1, sl[0] - 1, -1):
                if c[j] > o[j]:
                    bear.append((l[j], h[j], t))
                    break
            sl = None

        # Fair value gap
        if t >= 2:
            if l[t] > h[t - 2] and c[t - 1] > o[t - 1]:
                bull.append((h[t - 2], l[t], t))
            if h[t] < l[t - 2] and c[t - 1] < o[t - 1]:
                bear.append((h[t], l[t - 2], t))

        # Purani zones hatao, aur jo price ne tod di ho
        bull = [z for z in bull if t - z[2] <= zone_life and c[t] >= z[0]]
        bear = [z for z in bear if t - z[2] <= zone_life and c[t] <= z[1]]

    return trend, ev, bull, bear


@strategy("smc_combo")
def smc_combo(df: pd.DataFrame) -> int:
    df = df.tail(300).reset_index(drop=True)
    if len(df) < 30:
        return 0

    trend, ev, bull, bear = _smc_state(df)
    t = len(df) - 1
    o = df.open.iloc[-1]
    l = df.low.iloc[-1]
    h = df.high.iloc[-1]
    c = df.close.iloc[-1]

    def recent(name):
        return ev.get(name, -999) >= t - 20

    bull_touch = any(l <= zh and c >= zl for zl, zh, _ in bull)
    bear_touch = any(h >= zl and c <= zh for zl, zh, _ in bear)

    # Long: uptrend, haal mein bullish sweep ya BOS, price bullish zone mein wapas aaye, bullish candle
    if trend == 1 and (recent("sweep_bull") or recent("bull_break")) and bull_touch and c > o:
        return 1

    # Short: downtrend, bearish sweep ya BOS, price bearish zone mein wapas aaye, bearish candle
    if trend == -1 and (recent("sweep_bear") or recent("bear_break")) and bear_touch and c < o:
        return -1

    return 0
