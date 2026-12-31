"""Black-Scholes se option greeks aur IV. Koi I/O nahi, isliye test karna aasan hai."""
import math
from datetime import datetime, time

from ginger.config import IST

RISK_FREE_RATE = 0.065  # India ke liye approx 6.5%; zaroorat ho to yahan badlein
MARKET_CLOSE = time(15, 30)


def _norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _norm_pdf(x: float) -> float:
    return math.exp(-0.5 * x * x) / math.sqrt(2.0 * math.pi)


def years_to_expiry(expiry_date, now: datetime | None = None) -> float:
    """Expiry din ke market close (15:30 IST) tak kitne saal bache hain."""
    now = now or datetime.now(IST)
    expiry_dt = datetime.combine(expiry_date, MARKET_CLOSE).replace(tzinfo=IST)
    seconds = (expiry_dt - now).total_seconds()
    return max(seconds, 0.0) / (365.0 * 24 * 3600)


def _d1_d2(S: float, K: float, T: float, r: float, sigma: float) -> tuple[float, float]:
    vol_t = sigma * math.sqrt(T)
    d1 = (math.log(S / K) + (r + 0.5 * sigma * sigma) * T) / vol_t
    return d1, d1 - vol_t


def bs_price(S: float, K: float, T: float, r: float, sigma: float, opt: str) -> float:
    if T <= 0 or sigma <= 0:
        intrinsic = max(S - K, 0.0) if opt == "CE" else max(K - S, 0.0)
        return intrinsic
    d1, d2 = _d1_d2(S, K, T, r, sigma)
    disc = K * math.exp(-r * T)
    if opt == "CE":
        return S * _norm_cdf(d1) - disc * _norm_cdf(d2)
    return disc * _norm_cdf(-d2) - S * _norm_cdf(-d1)


def implied_vol(price: float, S: float, K: float, T: float, r: float, opt: str,
                lo: float = 1e-4, hi: float = 5.0, tol: float = 1e-6, max_iter: int = 200) -> float | None:
    """Bisection se IV. Price intrinsic se kam ho ya T=0 ho to None."""
    if T <= 0 or price <= 0:
        return None
    intrinsic = max(S - K, 0.0) if opt == "CE" else max(K - S, 0.0)
    if price < intrinsic:
        return None

    f_lo = bs_price(S, K, T, r, lo, opt) - price
    f_hi = bs_price(S, K, T, r, hi, opt) - price
    if f_lo * f_hi > 0:
        return None

    for _ in range(max_iter):
        mid = 0.5 * (lo + hi)
        f_mid = bs_price(S, K, T, r, mid, opt) - price
        if abs(f_mid) < tol:
            return mid
        if f_lo * f_mid < 0:
            hi, f_hi = mid, f_mid
        else:
            lo, f_lo = mid, f_mid
    return 0.5 * (lo + hi)


def greeks(S: float, K: float, T: float, r: float, sigma: float, opt: str) -> dict | None:
    """Delta, gamma, theta (rupees per day, per 1 unit) aur vega (per 1% IV change)."""
    if T <= 0 or sigma <= 0:
        return None
    d1, d2 = _d1_d2(S, K, T, r, sigma)
    sqrt_t = math.sqrt(T)
    disc = K * math.exp(-r * T)
    pdf_d1 = _norm_pdf(d1)

    if opt == "CE":
        delta = _norm_cdf(d1)
        theta_yr = -S * pdf_d1 * sigma / (2 * sqrt_t) - r * disc * _norm_cdf(d2)
    else:
        delta = _norm_cdf(d1) - 1.0
        theta_yr = -S * pdf_d1 * sigma / (2 * sqrt_t) + r * disc * _norm_cdf(-d2)

    return {
        "delta": delta,
        "gamma": pdf_d1 / (S * sigma * sqrt_t),
        "theta_per_day": theta_yr / 365.0,
        "vega_per_1pct": S * pdf_d1 * sqrt_t / 100.0,
    }
