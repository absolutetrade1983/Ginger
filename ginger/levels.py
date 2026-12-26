"""SL, target, P&L ka math. Koi I/O nahi, isliye test karna aasan hai."""
from ginger.config import RR, SL_PCT

LONG, SHORT = "LONG", "SHORT"


def option_levels(entry: float, sl_pct: float = SL_PCT, rr: float = RR) -> dict | None:
    """Option premium hamesha LONG hai (CE/PE kharidte hain). SL premium ke neeche, target risk ka rr guna upar."""
    if entry <= 0:
        return None
    risk = round(entry * sl_pct, 2)
    return {"sl": round(entry - risk, 2), "target": round(entry + rr * risk, 2), "risk": risk}


def spot_levels(position: str, entry: float, candle_sl: float, rr: float = RR) -> dict | None:
    """Crude (spot): SL signal candle ke low/high par, target risk ka rr guna."""
    if position == LONG:
        risk = entry - candle_sl
        target = entry + rr * risk
    else:
        risk = candle_sl - entry
        target = entry - rr * risk
    if risk <= 0:
        return None
    return {"sl": round(candle_sl, 2), "target": round(target, 2), "risk": round(risk, 2)}


def hit(position: str, sl: float | None, target: float | None, price: float) -> str | None:
    if sl is None or target is None:
        return None
    if position == LONG:
        if price <= sl:
            return "SL"
        if price >= target:
            return "Target"
    else:
        if price >= sl:
            return "SL"
        if price <= target:
            return "Target"
    return None


def _move(position: str, entry: float, exit_price: float) -> float:
    return (exit_price - entry) if position == LONG else (entry - exit_price)


def trade_pnl(position: str, entry: float, exit_price: float, lot_size: int, lots: int, cost_per_order: float) -> dict:
    qty = lot_size * lots
    gross = round(_move(position, entry, exit_price) * qty, 2)
    costs = round(cost_per_order * 2, 2)  # entry + exit dono orders
    return {"gross": gross, "costs": costs, "net": round(gross - costs, 2)}


def r_multiple(position: str, entry: float, exit_price: float, risk: float | None) -> float | None:
    if not risk:
        return None
    return round(_move(position, entry, exit_price) / risk, 2)
