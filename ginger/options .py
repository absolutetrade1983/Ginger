"""
NIFTY option leg selection (strike + expiry + Fyers symbol).

Index signal (BUY/SELL) ko option leg mein badalta hai:
  BUY  -> CE (call) kharidna
  SELL -> PE (put) kharidna
Strike choice: ATM / ITM / OTM (secret NIFTY_STRIKE se).
Expiry: current weekly (NIFTY weekly expiry Tuesday maana gaya hai).
"""
from datetime import date, timedelta

NIFTY_STEP = 50
EXPIRY_WEEKDAY = 1  # Monday=0 ... Tuesday=1
FYERS_MONTH_CODE = {10: "O", 11: "N", 12: "D"}  # 1-9 same, 10-12 letters


def atm_strike(spot: float, step: int = NIFTY_STEP) -> int:
    return int(round(spot / step) * step)


def pick_strike(spot: float, opt_type: str, choice: str = "ATM", step: int = NIFTY_STEP) -> int:
    """choice: ATM, ITM ya OTM. opt_type: CE ya PE."""
    choice = choice.upper()
    if choice not in ("ATM", "ITM", "OTM"):
        raise ValueError(f"NIFTY_STRIKE ATM/ITM/OTM mein se ek ho, mila: {choice}")
    base = atm_strike(spot, step)
    if choice == "ATM":
        return base
    if opt_type == "CE":
        # CE ITM = spot se neeche, OTM = spot se upar
        return base - step if choice == "ITM" else base + step
    if opt_type == "PE":
        # PE ITM = spot se upar, OTM = spot se neeche
        return base + step if choice == "ITM" else base - step
    raise ValueError(f"opt_type CE ya PE hona chahiye, mila: {opt_type}")


def weekly_expiry(today: date) -> date:
    """Aaj ya usse agli Tuesday (weekly expiry). Holiday shift ho to NIFTY_EXPIRY secret se override karein."""
    return today + timedelta(days=(EXPIRY_WEEKDAY - today.weekday()) % 7)


def is_monthly_expiry(expiry: date) -> bool:
    """Mahine ka aakhri Tuesday (monthly expiry) hai to True. Ek hafta aage jaane par mahina badle, to yeh aakhri Tuesday hai."""
    return (expiry + timedelta(days=7)).month != expiry.month


def fyers_symbol(expiry: date, strike: int, opt_type: str) -> str:
    """Fyers format:
      weekly : NSE:NIFTY{YY}{M}{DD}{STRIKE}{CE|PE}  jaise NSE:NIFTY2612294000CE (M: 1-9, O, N, D)
      monthly: NSE:NIFTY{YY}{MMM}{STRIKE}{CE|PE}    jaise NSE:NIFTY26DEC25350CE (mahine ka aakhri Tuesday, din nahi hota)
    """
    if is_monthly_expiry(expiry):
        return f"NSE:NIFTY{expiry:%y}{expiry:%b}".upper() + f"{strike}{opt_type}"
    m = expiry.month
    month_part = FYERS_MONTH_CODE.get(m, str(m))
    return f"NSE:NIFTY{expiry:%y}{month_part}{expiry.day:02d}{strike}{opt_type}"


def pick_leg(spot: float, opt_type: str, choice: str, today: date, expiry_override: str | None = None) -> dict:
    strike = pick_strike(spot, opt_type, choice)
    expiry = date.fromisoformat(expiry_override) if expiry_override else weekly_expiry(today)
    return {
        "symbol": fyers_symbol(expiry, strike, opt_type),
        "strike": strike,
        "opt_type": opt_type,
        "expiry": expiry.isoformat(),
        "spot_at_entry": spot,
    }
