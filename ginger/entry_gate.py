"""Premium-based entry plan (NIFTY options).

Logic:
  1. Expected move = option premium ki recent ATR (closed candles) x PREMIUM_MOVE_MULT.
     Option candles na mile to premium ka PREMIUM_MOVE_PCT fallback.
  2. Trigger = current premium + expected move. Ye sirf ek level hai, prediction nahi.
  3. Entry tab jab closed option candle ka close trigger ke upar ho.
     Live price trigger chhoone se entry nahi hoti.
  4. Trigger se PREMIUM_CHASE_PCT se zyada upar entry nahi (chase guard).

Ye pure functions hain: koi I/O nahi, isliye test karna aasan hai.
"""
import os

import numpy as np
import pandas as pd

from ginger.levels import option_levels

PREMIUM_GATE = os.getenv("PREMIUM_GATE", "1") == "1"
PREMIUM_MOVE_MULT = float(os.getenv("PREMIUM_MOVE_MULT", "1.0"))
PREMIUM_MOVE_PCT = float(os.getenv("PREMIUM_MOVE_PCT", "0.08"))    # fallback: premium ka 8%
PREMIUM_CHASE_PCT = float(os.getenv("PREMIUM_CHASE_PCT", "0.05"))  # trigger se 5% upar nahi
T1_PCT = float(os.getenv("T1_PCT", "0.15"))                        # T1 = entry se 15% upar (sirf marker, exit nahi)
T2_PCT = float(os.getenv("T2_PCT", "0.30"))                        # T2 = entry se 30% upar (actual exit target)
ATR_N = 14


def expected_move(option_candles: pd.DataFrame | None, ltp: float) -> tuple[float, str]:
    """Premium ke kitne points move ki umeed hai, aur kis basis par."""
    if option_candles is not None and len(option_candles) >= ATR_N + 1:
        h = option_candles["high"].astype(float)
        l = option_candles["low"].astype(float)
        c = option_candles["close"].astype(float)
        tr = pd.concat([h - l, (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1).max(axis=1)
        atr = float(tr.tail(ATR_N).mean())
        if np.isfinite(atr) and atr > 0:
            return round(atr * PREMIUM_MOVE_MULT, 2), f"ATR{ATR_N} x {PREMIUM_MOVE_MULT}"
    return round(ltp * PREMIUM_MOVE_PCT, 2), f"premium ka {PREMIUM_MOVE_PCT:.0%} (fallback)"


def build_plan(ltp: float, option_candles: pd.DataFrame | None = None) -> dict:
    """Entry plan: trigger premium, SL aur target (trigger par entry maan kar)."""
    move, basis = expected_move(option_candles, ltp)
    trigger = round(ltp + move, 2)
    lv = option_levels(trigger) or {}
    return {
        "ltp_at_plan": ltp,
        "move_pts": move,
        "move_basis": basis,
        "trigger": trigger,
        "chase_max": round(trigger * (1 + PREMIUM_CHASE_PCT), 2),
        "sl": lv.get("sl"),
        "target": lv.get("target"),
        "risk": lv.get("risk"),
        "t1": round(trigger * (1 + T1_PCT), 2),
        "t1_pct": T1_PCT,
        "t2": round(trigger * (1 + T2_PCT), 2),
        "t2_pct": T2_PCT,
        "text": f"Premium {ltp:.2f} se ~{move:.1f} pts ka move expected. "
                f"Pichhli closed candle {trigger:.2f} ke upar close ho to entry.",
    }


def check_cross(plan: dict, ltp_now: float, option_candles: pd.DataFrame | None) -> tuple[bool, str]:
    """Entry allowed? Closed option candle ka close trigger ke upar hona chahiye."""
    trigger = plan["trigger"]
    if option_candles is not None and len(option_candles) >= 2:
        ref = float(option_candles["close"].iloc[-2])
        ref_name = "closed close"
    else:
        ref = ltp_now
        ref_name = "live LTP (candles nahi mile)"

    if ref < trigger:
        return False, f"{ref_name} {ref:.2f} < trigger {trigger:.2f}"
    if ltp_now > plan["chase_max"]:
        return False, f"LTP {ltp_now:.2f} > chase limit {plan['chase_max']:.2f}, entry skip"
    return True, f"{ref_name} {ref:.2f} >= trigger {trigger:.2f}"


# ---------- CRUDE (spot) expected move ----------
# Crude mein options premium nahi hota, isliye expected move spot candles ki ATR14 se nikalta hai.
CRUDE_PLAN_GATE = os.getenv("CRUDE_PLAN_GATE", "1") == "1"
CRUDE_MOVE_MULT = float(os.getenv("CRUDE_MOVE_MULT", "1.0"))
CRUDE_MOVE_PCT = float(os.getenv("CRUDE_MOVE_PCT", "0.002"))   # fallback: spot ka 0.2%
CRUDE_CHASE_PCT = float(os.getenv("CRUDE_CHASE_PCT", "0.002"))  # trigger se 0.2% aage nahi


def spot_expected_move(df: pd.DataFrame | None, price: float) -> tuple[float, str]:
    if df is not None and len(df) >= ATR_N + 1:
        h = df["high"].astype(float)
        l = df["low"].astype(float)
        c = df["close"].astype(float)
        tr = pd.concat([h - l, (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1).max(axis=1)
        atr = float(tr.tail(ATR_N).mean())
        if np.isfinite(atr) and atr > 0:
            return round(atr * CRUDE_MOVE_MULT, 2), f"spot ATR{ATR_N} x {CRUDE_MOVE_MULT}"
    return round(price * CRUDE_MOVE_PCT, 2), f"spot {CRUDE_MOVE_PCT:.1%} (fallback)"


def build_spot_plan(sig: str, entry_ref: float, sl: float | None, df: pd.DataFrame | None) -> dict:
    """Crude entry plan: trigger = signal candle ka close +/- expected move, chase limit trigger ke paas."""
    move, basis = spot_expected_move(df, entry_ref)
    buy = sig == "BUY"
    trigger = round(entry_ref + move, 2) if buy else round(entry_ref - move, 2)
    chase = round(trigger * (1 + CRUDE_CHASE_PCT), 2) if buy else round(trigger * (1 - CRUDE_CHASE_PCT), 2)
    return {
        "signal": sig,
        "entry_ref": round(entry_ref, 2),
        "sl": sl,
        "move_pts": move,
        "move_basis": basis,
        "trigger": trigger,
        "chase_max": chase,
        "status": "pending",
    }


def check_spot_cross(plan: dict, closed_close: float, price_now: float) -> tuple[bool, str]:
    """Closed candle ka close trigger ke us paar hona chahiye; live price chase limit ke andar."""
    trig = plan["trigger"]
    chase = plan["chase_max"]
    buy = plan["signal"] == "BUY"
    if (buy and closed_close < trig) or (not buy and closed_close > trig):
        return False, f"closed close {closed_close:.2f} trigger {trig:.2f} ke paar nahi"
    if (buy and price_now > chase) or (not buy and price_now < chase):
        return False, f"live {price_now:.2f} chase limit {chase:.2f} ke bahar, skip"
    return True, f"closed close {closed_close:.2f} trigger {trig:.2f} paar"
