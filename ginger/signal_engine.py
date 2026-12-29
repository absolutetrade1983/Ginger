"""Trading engine. Monitor (monitor.py) isko chalata hai, UI nahi.
Trades ka SL/target premium (Nifty) ya spot (crude) par check hota hai."""
import logging
import re
from datetime import datetime

from ginger import fyers, levels, options, setup as trade_setup, state
from ginger.config import COST_PER_ORDER, FLIP_CLOSES, IST, MARKETS, MAX_OPEN_TRADES, secret
from ginger.data import fetch_candles

log = logging.getLogger("signal_engine")

# Timeframe ke hisaab se kitne din ka data lana hai (EMA50 + ADX14 ke liye)
TIMEFRAME_DAYS = {
    "5": 5,
    "15": 10,
    "30": 15,
}


def session_open(market: str, now: datetime) -> bool:
    return now.time() < MARKETS[market]["session_end"]


def _candles(market: str, timeframe: str = "5"):
    """Market config ke source ke hisaab se candles lao."""
    tf = str(timeframe).replace("min", "").strip()
    days = TIMEFRAME_DAYS.get(tf, 5)
    m = MARKETS[market]

    if market == "NIFTY":
        symbol = m.get("spot_symbol") or "NSE:NIFTY50-INDEX"
        try:
            return fyers.fetch_crude_candles(symbol, days=days, resolution=tf)
        except Exception:
            if symbol != "NSE:NIFTY50-INDEX":
                return fyers.fetch_crude_candles("NSE:NIFTY50-INDEX", days=days, resolution=tf)
            raise

    # CRUDEOIL (config.py mein source="fyers" hai)
    if m.get("source") == "fyers":
        return fyers.fetch_crude_candles(m["symbol"], days=days, resolution=tf)

    # Fallback: purana Twelve Data feed
    try:
        return fetch_candles(market, timeframe=f"{tf}min")
    except TypeError:
        return fetch_candles(market)


def _oi_symbols_around_leg(
    leg: dict, spot: float, now: datetime, steps: tuple[int, ...] = (-2, -1, 0, 1, 2)
) -> list[str]:
    """ATM/selected leg ke aas-paas CE/PE symbols banata hai."""
    sym = str(leg.get("symbol") or "")
    strike = leg.get("strike")
    step_pts = 50
    try:
        base_strike = (
            int(round(float(strike) / step_pts) * step_pts)
            if strike is not None
            else int(round(spot / step_pts) * step_pts)
        )
    except Exception:
        base_strike = int(round(spot / step_pts) * step_pts)

    symbols: list[str] = []
    if sym:
        symbols.append(sym)
        m = re.match(r"^(.*?)(\d{4,6})(CE|PE)$", sym)
        if m:
            prefix = m.group(1)
            for d in steps:
                st_val = base_strike + d * step_pts
                symbols.append(f"{prefix}{st_val}CE")
                symbols.append(f"{prefix}{st_val}PE")
            return list(dict.fromkeys(symbols))

    for d in steps:
        st_val = base_strike + d * step_pts
        for opt_type in ("CE", "PE"):
            try:
                cand = options.pick_leg(
                    float(st_val),
                    opt_type,
                    choice="ATM",
                    today=now.date(),
                    expiry_override=secret("NIFTY_EXPIRY"),
                )
                if cand.get("symbol"):
                    symbols.append(cand["symbol"])
            except Exception:
                continue
    return list(dict.fromkeys(symbols))


def _nifty_option_preview(spot: float, signal: str, now: datetime) -> tuple[dict | None, dict | None]:
    """Signal page ke liye strike/option premium preview aur OI summary."""
    oi_summary = None
    try:
        ref_leg = options.pick_leg(
            spot,
            "CE" if signal != "SELL" else "PE",
            choice=secret("NIFTY_STRIKE", "ATM"),
            today=now.date(),
            expiry_override=secret("NIFTY_EXPIRY"),
        )
        oi_symbols = _oi_symbols_around_leg(ref_leg, spot, now)
        oi_summary = fyers.fetch_oi_summary(oi_symbols)
    except Exception as e:
        oi_summary = {"available": False, "bias": "NEUTRAL", "pcr": None, "reason": str(e)}

    if signal not in ("BUY", "SELL"):
        return None, oi_summary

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
        preview = {
            "symbol": leg["symbol"],
            "strike": leg.get("strike"),
            "option_type": opt,
            "ltp": ltp,
            "sl": lv["sl"] if lv else None,
            "target": lv["target"] if lv else None,
            "risk": lv["risk"] if lv else None,
        }
        return preview, oi_summary
    except Exception as e:
        log.warning("NIFTY option preview error: %s", e)
        return {"error": str(e)}, oi_summary


def peek(market: str, timeframe: str = "5") -> dict:
    """UI ke liye: sirf signal dekho, koi trade mat kholo."""
    now = datetime.now(IST)
    df = _candles(market, timeframe=timeframe)
    if df is None or df.empty:
        raise RuntimeError(f"{market} {timeframe}min: koi candle data nahi mila")
    spot = float(df["close"].iloc[-1])
    s = trade_setup.setup(df)

    out = {
        "market": market,
        "spot": spot,
        "setup": s,
        "timeframe": f"{str(timeframe).replace('min', '').strip()} min",
    }
    if market == "NIFTY":
        opt_preview, oi_summary = _nifty_option_preview(spot, s["signal"], now)
        out["option"] = opt_preview
        out["oi"] = oi_summary
    out["why"] = trade_setup.explain(df)
    return out


def _current_price(market: str, trade: dict, spot: float | None) -> float | None:
    if market == "NIFTY":
        try:
            return fyers.ltp(trade["symbol"])
        except Exception as e:
            log.warning("LTP fail for %s: %s", trade["symbol"], e)
            return None
    return spot


def _close(trade: dict, price: float, reason: str, now: datetime) -> None:
    pnl = levels.trade_pnl(
        trade["position"], trade["entry_price"], price, trade["lot_size"], trade["lots"], COST_PER_ORDER
    )
    r = levels.r_multiple(trade["position"], trade["entry_price"], price, trade["risk"])
    state.close_trade(trade["id"], price, reason, now.isoformat(), pnl, r)


def _close_all(market: str, now: datetime, reason: str, timeframe: str = "5") -> None:
    spot = None
    try:
        spot = float(_candles(market, timeframe=timeframe)["close"].iloc[-1])
    except Exception as e:
        log.warning("_close_all spot fetch fail for %s: %s", market, e)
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
        log.info("%s %smin skipped: candle %s already used", market, timeframe, s["signal_candle"])
        return

    if FLIP_CLOSES:
        for t in state.open_trades(market, timeframe):
            if t["signal"] != s["signal"]:
                price = _current_price(market, t, spot) or t.get("last_price") or t["entry_price"]
                _close(t, price, "Signal flip", now)

    if len(state.open_trades(market, timeframe)) >= MAX_OPEN_TRADES:
        log.info("%s %smin skipped: MAX_OPEN_TRADES (%s) reached", market, timeframe, MAX_OPEN_TRADES)
        return

    try:
        inst = _instrument(market, s["signal"], spot, now)
    except Exception as e:
        log.error("%s %smin entry skipped: %s", market, timeframe, e)
        return

    if market == "NIFTY":
        lv = levels.option_levels(inst["entry"])
    else:
        lv = levels.spot_levels(inst["position"], inst["entry"], s["sl"])
    if not lv:
        log.warning(
            "%s %smin skipped: invalid levels for entry=%s sl=%s",
            market,
            timeframe,
            inst["entry"],
            s.get("sl"),
        )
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
            _close_all(market, now, "Session end", timeframe=timeframe)
        return {"market": market, "timeframe": timeframe, "status": "session_closed"}

    df = _candles(market, timeframe=timeframe)
    if df is None or df.empty:
        return {"market": market, "timeframe": timeframe, "status": "no_data"}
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
