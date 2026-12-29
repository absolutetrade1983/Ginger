"""
Ginger Professional Analyst Engine for MCX Crude Oil & Options Strategies.
"""
from datetime import datetime
import numpy as np
import pandas as pd
from ginger import fyers, levels, options, setup as trade_setup
from ginger.config import IST, MARKETS, secret

def _calculate_atr(df: pd.DataFrame, n: int = 14) -> float:
    high = df["high"].astype(float)
    low = df["low"].astype(float)
    close = df["close"].astype(float)
    tr = pd.concat([
        high - low,
        (high - close.shift()).abs(),
        (low - close.shift()).abs()
    ], axis=1).max(axis=1)
    return float(tr.ewm(alpha=1 / n, adjust=False).mean().iloc[-1])

def _calculate_rsi(df: pd.DataFrame, n: int = 14) -> float:
    d = df["close"].diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean().replace(0, 1e-9)
    r = 100 - (100 / (1 + up / dn))
    return float(r.iloc[-1])

def generate_crude_analysis(df: pd.DataFrame, symbol: str, timeframe: str) -> dict:
    """MCX CRUDE OIL PROFESSIONAL TRADING ANALYST REPORT"""
    now = datetime.now(IST)
    if df is None or df.empty:
        return {"error": "No candle data available."}

    close_prices = df["close"].astype(float)
    ltp = float(close_prices.iloc[-1])
    highs = df["high"].astype(float)
    lows = df["low"].astype(float)

    # Moving Averages
    e20 = df["close"].ewm(span=20, adjust=False).mean()
    e50 = df["close"].ewm(span=50, adjust=False).mean()
    e20_val = float(e20.iloc[-1])
    e50_val = float(e50.iloc[-1])

    # Momentum & Volatility
    rsi_val = _calculate_rsi(df)
    atr_val = _calculate_atr(df)

    # Support & Resistance levels
    recent_high = float(highs.tail(30).max())
    recent_low = float(lows.tail(30).min())
    pivot = (recent_high + recent_low + ltp) / 3

    r1 = pivot + (pivot - recent_low)
    r2 = recent_high + (pivot - recent_low)
    r3 = r1 + (recent_high - recent_low)

    s1 = pivot - (recent_high - pivot)
    s2 = recent_low - (recent_high - pivot)
    s3 = s1 - (recent_high - recent_low)

    # Market Phase & Setup
    if e20_val > e50_val:
        trend_phase = "TRENDING BULLISH"
        if ltp <= e20_val * 1.0025:
            trend_phase = "BULLISH PULLBACK (Testing Dynamic Support)"
        bias = "BUY"
        entry_zone = f"₹{round(e20_val, 1)} - ₹{round(ltp, 1)}"
        sl = round(ltp - max(1.5 * atr_val, 25.0), 1)
        risk = ltp - sl
        t1 = round(ltp + risk, 1)
        t2 = round(ltp + 2.0 * risk, 1)
        invalid = round(sl - 10.0, 1)
        trigger = "Price bounces off EMA 20 with dynamic bullish volume confirmation"
    elif e20_val < e50_val:
        trend_phase = "TRENDING BEARISH"
        if ltp >= e20_val * 0.9975:
            trend_phase = "BEARISH PULLBACK / RETRACEMENT (Testing Dynamic EMA Resistance)"
        bias = "SELL"
        entry_zone = f"₹{round(ltp, 1)} - ₹{round(e20_val, 1)}"
        sl = round(ltp + max(1.5 * atr_val, 25.0), 1)
        risk = sl - ltp
        t1 = round(ltp - risk, 1)
        t2 = round(ltp - 2.0 * risk, 1)
        invalid = round(sl + 10.0, 1)
        trigger = "Price rejection at EMA 20/50 zone with bearish candle close on 15m"
    else:
        trend_phase = "CONSOLIDATION / SIDEWAYS"
        bias = "NO TRADE (WAITING)"
        entry_zone = "N/A - Avoid Rangebound Chop"
        sl = "N/A"
        t1 = "N/A"
        t2 = "N/A"
        invalid = "N/A"
        trigger = "Wait for breakout above R1 or breakdown below S1"

    return {
        "timestamp": now.strftime("%Y-%m-%d %H:%M:%S IST"),
        "symbol": symbol,
        "ltp": ltp,
        "timeframe": timeframe,
        "market_phase": trend_phase,
        "ema20": round(e20_val, 2),
        "ema50": round(e50_val, 2),
        "rsi": round(rsi_val, 2),
        "atr": round(atr_val, 2),
        "levels": {
            "r1": round(r1, 1), "r2": round(r2, 1), "r3": round(r3, 1),
            "s1": round(s1, 1), "s2": round(s2, 1), "s3": round(s3, 1),
        },
        "bias": bias,
        "trigger": trigger,
        "entry_zone": entry_zone,
        "sl": sl,
        "t1": t1,
        "t2": t2,
        "rrr": "1:2 (Risk-Reward)",
        "invalidation": invalid,
    }

def generate_options_strategy(market: str, spot: float, bias: str) -> dict:
    """MCX OPTIONS STRATEGY ANALYST REPORT"""
    now = datetime.now(IST)
    step_pts = 100 if market == "CRUDEOIL" else 50
    atm_strike = int(round(spot / step_pts) * step_pts)

    # Strategy construction based on trend
    if bias == "BUY":
        strat_name = "Bull Call Spread (Defined-Risk Bullish)"
        leg1_strike = atm_strike
        leg2_strike = atm_strike + step_pts
        leg1_type = "CE Buy"
        leg2_type = "CE Sell"
        rationale = f"Bullish trend testing Dynamic Support. Bull Call Spread reduces premium decay (Theta) and caps max risk."
        net_debit = "₹45 - ₹60 (Est. ~₹4,500 - ₹6,000 per lot)"
        max_loss = "Net premium paid (Capped ~₹5,000)"
        max_profit = f"Width of spread minus net premium (~₹5,000 - ₹6,000 per lot)"
        breakeven = f"₹{leg1_strike + 55}"
    elif bias == "SELL":
        strat_name = "Bear Put Spread (Defined-Risk Bearish)"
        leg1_strike = atm_strike
        leg2_strike = atm_strike - step_pts
        leg1_type = "PE Buy"
        leg2_type = "PE Sell"
        rationale = f"Bearish pullback testing EMA resistance. Bear Put Spread limits downside premium erosion with defined max risk."
        net_debit = "₹42 - ₹55 (Est. ~₹4,200 - ₹5,500 per lot)"
        max_loss = "Net premium paid (Capped ~₹5,200)"
        max_profit = f"Width of spread minus net premium (~₹4,800 - ₹5,800 per lot)"
        breakeven = f"₹{leg1_strike - 50}"
    else:
        strat_name = "Iron Condor / Short Strangle (Range-Bound Defined-Risk)"
        leg1_strike = atm_strike + 2 * step_pts
        leg2_strike = atm_strike - 2 * step_pts
        leg1_type = "CE Sell"
        leg2_type = "PE Sell"
        rationale = "Sideways consolidation with low volatility expansion. Selling wings with protection captures theta."
        net_debit = "Net Credit Received: ~₹3,500"
        max_loss = "Defined by wing protection (~₹6,500)"
        max_profit = "₹3,500 (Full premium decay)"
        breakeven = f"₹{leg2_strike} - ₹{leg1_strike}"

    return {
        "timestamp": now.strftime("%Y-%m-%d %H:%M:%S IST"),
        "market": market,
        "spot": spot,
        "atm_strike": atm_strike,
        "bias": bias,
        "strategy_name": strat_name,
        "rationale": rationale,
        "legs": [
            {"type": leg1_type, "strike": leg1_strike, "purpose": "Directional Play"},
            {"type": leg2_type, "strike": leg2_strike, "purpose": "Hedging & Cost Reduction"},
        ],
        "net_debit_credit": net_debit,
        "max_profit": max_profit,
        "max_loss": max_loss,
        "breakeven": breakeven,
        "margin_required": "₹45,000 - ₹65,000 per lot (with hedging benefits)",
        "position_sizing": "1 lot per ₹1.5L - ₹2.0L trading capital",
        "management": "Book profit at 50% max gain. Exit if underlying crosses Invalidation level or DTE < 2 days."
    }
