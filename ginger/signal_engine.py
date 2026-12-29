"""Trading engine. Monitor (monitor.py) isko chalata hai, UI nahi.
Trades ka SL/target premium (Nifty) ya spot (crude) par check hota hai."""
from datetime import datetime

from ginger import fyers, levels, options, setup as trade_setup, state
from ginger.config import COST_PER_ORDER, FLIP_CLOSES, IST, MARKETS, MAX_OPEN_TRADES, secret
from ginger.data import fetch_candles

# Timeframe ke hisaab se kitne din ka data lana hai (EMA50 + ADX14 ke liye)
TIMEFRAME_DAYS = {
    "5": 5,
    "15": 10,
    "30": 15,
}


def session_open(market: str, now: datetime) -> bool:
    return now.time() < MARKETS[market]["session_end"]


def _candles(market: str, timeframe: str = "5"):
    """NIFTY candles Fyers index symbol se lao; baaki markets purane feed par."""
    tf = str(timeframe).replace("min", "").strip()
    days = TIMEFRAME_DAYS.get(tf, 5)

    if market == "NIFTY":
        symbol = MARKETS[market].get("spot_symbol") or "NSE:NIFTY50-INDEX"
        try:
            return fyers.fetch_crude_candles(symbol, days=days, resolution=tf)
        except Exception:
            if symbol != "NSE:NIFTY50-INDEX":
                return fyers.fetch_crude_candles("NSE:NIFTY50-INDEX", days=days, resolution=tf)
            raise

    # Crude Oil MCX (Twelve Data) — agar fetch_candles timeframe accept karta hai to pass karo
    try:
        return fetch_candles(market, timeframe=f"{tf}min")
    except TypeError:
        return fetch_candles(market)


def _nifty_option_preview(spot: float, signal: str, now: datetime) -> dict | None:
    """Signal page ke liye strike/option premium preview.
    HOLD par koi option nahi dikhaya jata, isliye koi CE/PE nahi dikhega."""
    if signal not in ("BUY", "SELL"):
        return None

    opt = "CE" if signal == "BUY" else "PE"
    try:
        leg = options.pick_leg(
            spot,
            opt,
            choice=secret("NIFTY_STRIKE", "ATM"),
            today=now.date(),
            expiry_override=secret("NIFTY_EXPIRY"),
        )
        ltp = fyers.ltp(leg["symbol"])
        lv = levels.option_levels(ltp)
        return {
            "symbol": leg["symbol"],
            "strike": leg.get("strike"),
            "option_type": opt,
            "ltp": ltp,
            "sl": lv["sl"] if lv else None,
            "target": lv["target"] if lv else None,
            "risk": lv["risk"] if lv else None,
        }
    except Exception as e:
        return {"error": str(e)}


def peek(market: str, timeframe: str = "5") -> dict:
    """UI ke liye: sirf signal dekho, koi trade mat kholo.
    NIFTY ke liye strike/option premium levels bhi attach karta hai."""
    now = datetime.now(IST)
    df = _candles(market, timeframe=timeframe)
    spot = float(df["close"].iloc[-1])
    s = trade_setup.setup(df)

    out = {
        "market": market,
        "spot": spot,
        "setup": s,
        "timeframe": f"{str(timeframe).replace('min', '').strip()} min",
    }
    if market == "NIFTY":
        out["option"] = _nifty_option_preview(spot, s["signal"], now)
    out["why"] = trade_setup.explain(df)
    return out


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


def _maybe_open(market: str, timeframe: str, s: dict, spot: float, now: datetime) -> None:
    if state.candle_used(market, timeframe, s["signal_candle"]):
        return  # is timeframe ki is candle par pehle hi trade ho chuka hai

    if FLIP_CLOSES:
        for t in state.open_trades(market, timeframe):
            if t["signal"] != s["signal"]:
                price = _current_price(market, t, spot) or t.get("last_price") or t["entry_price"]
                _close(t, price, "Signal flip", now)

    if len(state.open_trades(market, timeframe)) >= MAX_OPEN_TRADES:
        return

    try:
        inst = _instrument(market, s["signal"], spot, now)
    except Exception as e:
        print(f"[{now.isoformat()}] {market} entry skipped: {e}", flush=True)
        return
    if market == "NIFTY":
        lv = levels.option_levels(inst["entry"])
    else:
        lv = levels.spot_levels(inst["position"], inst["entry"], s["sl"])
    if not lv:
        return

    m = MARKETS[market]
    state.add_trade({
        "market": market,
        "timeframe": timeframe,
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


def step(market: str, timeframe: str = "5") -> dict:
    """Ek market + ek timeframe ke liye: khule trades check, phir naya signal."""
    now = datetime.now(IST)
    timeframe = str(timeframe).replace("min", "").strip()

    if not session_open(market, now):
        if state.open_trades(market):
            _close_all(market, now, "Session end")
        return {"market": market, "status": "session_closed"}

    df = _candles(market, timeframe=timeframe)
    spot = float(df["close"].iloc[-1])
    s = trade_setup.setup(df)

    # 1) Is timeframe ke khule trades ka SL / target check
    for t in state.open_trades(market, timeframe):
        price = _current_price(market, t, spot)
        if price is None:
            continue
        state.touch(t["id"], price, now.isoformat())
        reason = levels.hit(t["position"], t["sl"], t["target"], price)
        if reason:
            _close(t, price, reason, now)

    # 2) Naya signal
    if s["signal"] != "HOLD":
        _maybe_open(market, timeframe, s, spot, now)

    return {
        "market": market,
        "timeframe": timeframe,
        "status": "active",
        "signal": s["signal"],
        "spot": spot,
        "open": len(state.open_trades(market, timeframe)),
    }
