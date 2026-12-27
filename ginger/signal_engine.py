"""Trading engine. Monitor (monitor.py) isko chalata hai, UI nahi.
Trades ka SL/target premium (Nifty) ya spot (crude) par check hota hai."""
from datetime import datetime

from ginger import fyers, levels, options, setup as trade_setup, state
from ginger.config import COST_PER_ORDER, FLIP_CLOSES, IST, MARKETS, MAX_OPEN_TRADES, secret
from ginger.data import fetch_candles


def session_open(market: str, now: datetime) -> bool:
    return now.time() < MARKETS[market]["session_end"]


def _candles(market: str):
    """NIFTY candles Fyers se lao; baaki markets (jaise Crude Oil MCX) purane feed par."""
    if market == "NIFTY":
        symbol = MARKETS[market].get("symbol", "NSE:NIFTY50-INDEX")
        for fn_name in ("history_df", "candles_df", "get_candles"):
            fn = getattr(fyers, fn_name, None)
            if callable(fn):
                return fn(symbol)
        raise RuntimeError(
            "ginger/fyers.py mein historical candles helper (history_df/candles_df/get_candles) nahi mila."
        )
    return fetch_candles(market)


def peek(market: str) -> dict:
    """UI ke liye: sirf signal dekho, koi trade mat kholo."""
    df = _candles(market)
    return {"spot": float(df["close"].iloc[-1]), "setup": trade_setup.setup(df)}


def _current_price(market: str, trade: dict, spot: float | None) -> float | None:
    if market == "NIFTY":
        try:
            return fyers.ltp(trade["symbol"])  # option ka live premium
        except Exception:
            return None
    return spot


def _close(trade: dict, price: float, reason: str, now: datetime) -> None:
    pnl = levels.trade_pnl(
        trade["position"], trade["entry_price"], price, trade["lot_size"], trade["lots"], COST_PER_ORDER
    )
    r = levels.r_multiple(trade["position"], trade["entry_price"], price, trade["risk"])
    state.close_trade(trade["id"], price, reason, now.isoformat(), pnl, r)


def _close_all(market: str, now: datetime, reason: str) -> None:
    spot = None
    try:
        spot = float(_candles(market)["close"].iloc[-1])
    except Exception:
        pass
    for t in state.open_trades(market):
        price = _current_price(market, t, spot) or t.get("last_price") or t["entry_price"]
        _close(t, price, reason, now)


def _instrument(market: str, signal: str, spot: float, now: datetime) -> dict:
    if market == "NIFTY":
        opt = "CE" if signal == "BUY" else "PE"
        leg = options.pick_leg(
            spot,
            opt,
            choice=secret("NIFTY_STRIKE", "ATM"),
            today=now.date(),
            expiry_override=secret("NIFTY_EXPIRY"),
        )
        return {"symbol": leg["symbol"], "position": levels.LONG, "entry": fyers.ltp(leg["symbol"])}
    position = levels.LONG if signal == "BUY" else levels.SHORT
    return {"symbol": MARKETS[market]["symbol"], "position": position, "entry": spot}


def _maybe_open(market: str, s: dict, spot: float, now: datetime) -> None:
    if state.candle_used(market, s["signal_candle"]):
        return  # is candle par pehle hi trade ho chuka hai

    if FLIP_CLOSES:
        for t in state.open_trades(market):
            if t["signal"] != s["signal"]:
                price = _current_price(market, t, spot) or t.get("last_price") or t["entry_price"]
                _close(t, price, "Signal flip", now)

    if len(state.open_trades(market)) >= MAX_OPEN_TRADES:
        return

    inst = _instrument(market, s["signal"], spot, now)
    if market == "NIFTY":
        lv = levels.option_levels(inst["entry"])
    else:
        lv = levels.spot_levels(inst["position"], inst["entry"], s["sl"])
    if not lv:
        return

    m = MARKETS[market]
    state.add_trade({
        "market": market,
        "signal": s["signal"],
        "position": inst["position"],
        "symbol": inst["symbol"],
        "lot_size": m["lot_size"],
        "lots": m["lots"],
        "entry_price": inst["entry"],
        "entry_time": now.isoformat(),
        "sl": lv["sl"],
        "target": lv["target"],
        "risk": lv["risk"],
        "signal_candle": s["signal_candle"],
        "status": "open",
        "last_price": inst["entry"],
        "last_checked": now.isoformat(),
    })


def step(market: str) -> dict:
    now = datetime.now(IST)

    if not session_open(market, now):
        if state.open_trades(market):
            _close_all(market, now, "Session end")
        return {"market": market, "status": "session_closed"}

    df = _candles(market)
    spot = float(df["close"].iloc[-1])
    s = trade_setup.setup(df)

    # 1) Khule trades ka SL / target check
    for t in state.open_trades(market):
        price = _current_price(market, t, spot)
        if price is None:
            continue
        state.touch(t["id"], price, now.isoformat())
        reason = levels.hit(t["position"], t["sl"], t["target"], price)
        if reason:
            _close(t, price, reason, now)

    # 2) Naya signal
    if s["signal"] != "HOLD":
        _maybe_open(market, s, spot, now)

    return {
        "market": market,
        "status": "active",
        "signal": s["signal"],
        "spot": spot,
        "open": len(state.open_trades(market)),
    }
