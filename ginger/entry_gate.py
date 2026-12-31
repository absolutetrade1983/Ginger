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
