"""
Trading setup: trend filter (EMA 20/50 + ADX 14 + VWAP) + momentum guard (RSI 14)
+ volatility/volume sanity (ATR 14 + optional volume) + price action trigger
(engulfing / pin bar).

Candles: closed candle = iloc[-2] (forming candle iloc[-1] ko sirf reference ke liye dekhte hain).
SL: signal candle ka low (BUY) / high (SELL), ATR bounds ke saath. Target: 1:2 RR.
"""
import numpy as np
import pandas as pd

ADX_MIN = 18.0
RR = 2.0
RSI_BUY_MAX = 72.0
RSI_SELL_MIN = 28.0
MIN_SL_ATR = 0.25
MAX_SL_ATR = 3.5
VOL_MULT = 1.1
MIN_BARS = 55


def _ema(s: pd.Series, n: int) -> pd.Series:
    return s.astype(float).ewm(span=n, adjust=False).mean()


def _rsi(close: pd.Series, n: int = 14) -> pd.Series:
    delta = close.astype(float).diff()
    gain = delta.clip(lower=0.0).ewm(alpha=1 / n, adjust=False).mean()
    loss = (-delta.clip(upper=0.0)).ewm(alpha=1 / n, adjust=False).mean()
    rs = gain / loss.replace(0.0, np.nan)
    rsi = 100.0 - (100.0 / (1.0 + rs))
    return rsi.fillna(50.0)


def _atr(df: pd.DataFrame, n: int = 14) -> pd.Series:
    high = df["high"].astype(float)
    low = df["low"].astype(float)
    close = df["close"].astype(float)
    tr = pd.concat(
        [high - low, (high - close.shift()).abs(), (low - close.shift()).abs()],
        axis=1,
    ).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False).mean()


def _vwap(df: pd.DataFrame) -> pd.Series | None:
    """Session-reset VWAP. Agar volume missing ya sab zero ho (indices) toh None."""
    if "volume" not in df.columns:
        return None
    vol = df["volume"].astype(float)
    if float(vol.fillna(0.0).sum()) <= 0.0:
        return None

    typical = (df["high"].astype(float) + df["low"].astype(float) + df["close"].astype(float)) / 3.0
    if "datetime" in df.columns:
        dt = pd.to_datetime(df["datetime"])
        day_key = dt.dt.tz_convert("Asia/Kolkata").dt.date if getattr(dt.dt, "tz", None) else dt.dt.date
        pv = (typical * vol).groupby(day_key).cumsum()
        vv = vol.groupby(day_key).cumsum().replace(0.0, np.nan)
        return pv / vv

    vv = vol.cumsum().replace(0.0, np.nan)
    return (typical * vol).cumsum() / vv


def adx(df: pd.DataFrame, n: int = 14):
    high = df["high"].astype(float)
    low = df["low"].astype(float)
    close = df["close"].astype(float)
    up = high.diff()
    down = -low.diff()
    plus_dm = up.where((up > down) & (up > 0.0), 0.0)
    minus_dm = down.where((down > up) & (down > 0.0), 0.0)
    tr = pd.concat(
        [high - low, (high - close.shift()).abs(), (low - close.shift()).abs()],
        axis=1,
    ).max(axis=1)
    atr = tr.ewm(alpha=1 / n, adjust=False).mean().replace(0.0, np.nan)
    plus = 100.0 * plus_dm.ewm(alpha=1 / n, adjust=False).mean() / atr
    minus = 100.0 * minus_dm.ewm(alpha=1 / n, adjust=False).mean() / atr
    dx = 100.0 * (plus - minus).abs() / (plus + minus).replace(0.0, np.nan)
    return dx.ewm(alpha=1 / n, adjust=False).mean().fillna(0.0), plus.fillna(0.0), minus.fillna(0.0)


def _volume_ok(df: pd.DataFrame) -> bool:
    if "volume" not in df.columns:
        return True
    vol = df["volume"].astype(float)
    if float(vol.fillna(0.0).sum()) <= 0.0:
        return True  # Nifty spot index jahan volume 0 hota hai
    avg_vol = vol.rolling(20, min_periods=5).mean()
    if pd.isna(avg_vol.iloc[-2]) or avg_vol.iloc[-2] <= 0.0:
        return True
    return float(vol.iloc[-2]) >= VOL_MULT * float(avg_vol.iloc[-2])


def trend(df: pd.DataFrame) -> int:
    """+1 uptrend, -1 downtrend, 0 sideways/unclear."""
    e20 = _ema(df["close"], 20)
    e50 = _ema(df["close"], 50)
    a, plus, minus = adx(df)
    vwap = _vwap(df)

    idx = -2
    if float(a.iloc[idx]) < ADX_MIN:
        return 0

    bull_struct = float(e20.iloc[idx]) > float(e50.iloc[idx]) and float(plus.iloc[idx]) > float(minus.iloc[idx])
    bear_struct = float(e20.iloc[idx]) < float(e50.iloc[idx]) and float(minus.iloc[idx]) > float(plus.iloc[idx])

    if bull_struct:
        if vwap is not None and not pd.isna(vwap.iloc[idx]) and float(df["close"].iloc[idx]) < float(vwap.iloc[idx]):
            return 0
        return 1

    if bear_struct:
        if vwap is not None and not pd.isna(vwap.iloc[idx]) and float(df["close"].iloc[idx]) > float(vwap.iloc[idx]):
            return 0
        return -1

    return 0


def trigger(df: pd.DataFrame) -> int:
    """Closed candle par price action pattern. +1 bullish, -1 bearish, 0 none."""
    p, c = df.iloc[-3], df.iloc[-2]
    p_open, p_close = float(p["open"]), float(p["close"])
    c_open, c_close = float(c["open"]), float(c["close"])
    c_high, c_low = float(c["high"]), float(c["low"])

    rng = c_high - c_low
    if rng <= 0.0:
        return 0

    body = abs(c_close - c_open)
    upper = c_high - max(c_open, c_close)
    lower = min(c_open, c_close) - c_low

    bull_engulf = (
        p_close < p_open
        and c_close > c_open
        and c_close >= p_open
        and c_open <= p_close
        and body >= 0.45 * rng
    )
    bear_engulf = (
        p_close > p_open
        and c_close < c_open
        and c_open >= p_close
        and c_close <= p_open
        and body >= 0.45 * rng
    )
    hammer = body > 0.0 and lower >= 2.0 * body and upper <= 0.6 * body
    shooting = body > 0.0 and upper >= 2.0 * body and lower <= 0.6 * body

    if bull_engulf or hammer:
        return 1
    if bear_engulf or shooting:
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

    rsi_val = float(_rsi(df["close"]).iloc[-2])
    atr_val = float(_atr(df).iloc[-2])
    if not np.isfinite(atr_val) or atr_val <= 0.0:
        return result
    if not _volume_ok(df):
        return result

    c = df.iloc[-2]
    price = float(df["close"].iloc[-1])

    if t == 1:
        if rsi_val > RSI_BUY_MAX:
            return result
        sl = float(c["low"])
        if (price - sl) < MIN_SL_ATR * atr_val:
            sl = price - MIN_SL_ATR * atr_val
        risk = price - sl
        if risk <= 0.0 or risk > MAX_SL_ATR * atr_val:
            return result
        result.update(signal="BUY", sl=sl, target=price + RR * risk)
    else:
        if rsi_val < RSI_SELL_MIN:
            return result
        sl = float(c["high"])
        if (sl - price) < MIN_SL_ATR * atr_val:
            sl = price + MIN_SL_ATR * atr_val
        risk = sl - price
        if risk <= 0.0 or risk > MAX_SL_ATR * atr_val:
            return result
        result.update(signal="SELL", sl=sl, target=price - RR * risk)

    return result


def explain(df: pd.DataFrame) -> dict:
    """Diagnostic only: batata hai ki signal kyun HOLD hai. Trade logic nahi badalta."""
    if df is None or len(df) < MIN_BARS:
        return {"reason": f"data kam hai ({0 if df is None else len(df)} < {MIN_BARS})"}
    a, _, _ = adx(df)
    adx_v = float(a.iloc[-2])
    t = trend(df)
    g = trigger(df)
    rsi_v = float(_rsi(df["close"]).iloc[-2])
    vol_ok = _volume_ok(df)
    info = {"adx": round(adx_v, 1), "trend": t, "trigger": g, "rsi": round(rsi_v, 1), "volume_ok": vol_ok}
    if t == 0:
        if adx_v < ADX_MIN:
            info["reason"] = f"Sideways: ADX {adx_v:.1f} < {ADX_MIN}"
        else:
            info["reason"] = f"Trend unclear: ADX {adx_v:.1f} hai par EMA/DI/VWAP align nahi"
    elif t != g:
        name = "bullish" if t == 1 else "bearish"
        info["reason"] = f"Trend {name} hai par us candle par {name} trigger nahi bana"
    elif t == 1 and rsi_v > RSI_BUY_MAX:
        info["reason"] = f"BUY block: RSI {rsi_v:.1f} > {RSI_BUY_MAX} (overbought)"
    elif t == -1 and rsi_v < RSI_SELL_MIN:
        info["reason"] = f"SELL block: RSI {rsi_v:.1f} < {RSI_SELL_MIN} (oversold)"
    elif not vol_ok:
        info["reason"] = f"Volume kam hai (< {VOL_MULT}x average)"
    else:
        info["reason"] = "Trend + trigger + RSI + volume ok; SL/risk check baaki"
    return info
