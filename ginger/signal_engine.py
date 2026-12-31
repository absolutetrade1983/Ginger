"""Trading engine. Monitor (monitor.py) isko chalata hai, UI nahi.
Trades ka SL/target premium (Nifty) ya spot (crude) par check hota hai."""
import json
import logging
import os
import re
from datetime import date, datetime
from pathlib import Path

import pandas as pd

from ginger import fyers, greeks, levels, options, setup as trade_setup, state
from ginger.config import COST_PER_ORDER, FLIP_CLOSES, IST, MARKETS, MAX_OPEN_TRADES, secret
from ginger.data import fetch_candles
from ginger import entry_gate

log = logging.getLogger("signal_engine")

TIMEFRAME_DAYS = {
    "5": 5,
    "15": 10,
    "30": 15,
}

_LOCK_FILE = Path("data/signal_locks.json")

# ---------- Greeks gate (lenient defaults; env se badal sakte hain) ----------
GREEKS_GATE = os.getenv("GREEKS_GATE", "1") == "1"       # 0 kar do to gate poori tarah band
RISK_FREE_RATE = float(os.getenv("RISK_FREE_RATE", "0.065"))
IV_MIN = float(os.getenv("IV_MIN", "0.03"))              # 3%
IV_MAX = float(os.getenv("IV_MAX", "1.20"))              # 120%
DELTA_MIN = float(os.getenv("DELTA_MIN", "0.10"))        # |delta| isse kam ho to trade nahi
DELTA_MAX = float(os.getenv("DELTA_MAX", "0.80"))        # |delta| isse zyada ho to trade nahi
THETA_PCT_MAX = float(os.getenv("THETA_PCT_MAX", "0.25"))  # roz premium ka 25% se zyada decay = block


def _load_locks() -> dict:
    if not _LOCK_FILE.exists():
        return {}
    try:
        data = json.loads(_LOCK_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_locks(locks: dict) -> None:
    try:
        _LOCK_FILE.parent.mkdir(parents=True, exist_ok=True)
        _LOCK_FILE.write_text(json.dumps(locks), encoding="utf-8")
    except Exception as e:
        log.warning("Signal lock save fail: %s", e)


def _lock_preview(
    market: str, tf: str, spot: float, s: dict, opt_preview: dict | None, now: datetime | None = None
) -> dict:
    """Signal ek candle ke liye lock karta hai.

    - Jis candle par BUY/SELL pehli baar bana, wahin lock ho jata hai (signal, SL, target, entry).
    - Wo candle khatam hone tak signal badalta nahi, chahe live price se HOLD dikhe.
    - created_at = jab signal pehli baar bana (IST).
    """
    now = now or datetime.now(IST)
    candle = s.get("signal_candle")
    if not candle:
        return s

    key = f"{market}:{tf}:{candle}"
    day_prefix = str(candle)[:10]
    locks = _load_locks()
    locks = {k: v for k, v in locks.items() if str(v.get("day", "")) == day_prefix}

    if key in locks:
        locked = locks[key]
        s = dict(s)
        s["signal"] = locked.get("signal", s.get("signal"))
        s["trend"] = locked.get("trend", s.get("trend"))
        s["sl"] = locked.get("sl", s.get("sl"))
        s["target"] = locked.get("target", s.get("target"))
        s["entry_ref"] = locked.get("entry_ref", spot)
        s["created_at"] = locked.get("created_at")
        s["reason"] = "OK"

        if opt_preview and not opt_preview.get("error"):
            if locked.get("option") is None:
                opt_entry = opt_preview.get("entry") if opt_preview.get("entry") is not None else opt_preview.get("ltp")
                locked["option"] = {
                    "symbol": opt_preview.get("symbol"),
                    "strike": opt_preview.get("strike"),
                    "entry": opt_entry,
                    "ltp": opt_preview.get("ltp"),
                    "sl": opt_preview.get("sl"),
                    "target": opt_preview.get("target"),
                    "risk": opt_preview.get("risk"),
                }
                locks[key] = locked
                _save_locks(locks)
            for fld in ("entry", "ltp", "sl", "target", "risk", "symbol", "strike"):
                if locked["option"].get(fld) is not None:
                    opt_preview[fld] = locked["option"][fld]
            if opt_preview.get("entry") is None and opt_preview.get("ltp") is not None:
                opt_preview["entry"] = opt_preview["ltp"]
        return s

    sig = s.get("signal")
    if sig not in ("BUY", "SELL"):
        return s

    entry_ref = float(spot)
    opt_entry = None
    if opt_preview and not opt_preview.get("error"):
        opt_entry = opt_preview.get("entry") if opt_preview.get("entry") is not None else opt_preview.get("ltp")

    locks[key] = {
        "day": day_prefix,
        "signal": sig,
        "trend": s.get("trend"),
        "entry_ref": entry_ref,
        "sl": s.get("sl"),
        "target": s.get("target"),
        "created_at": now.isoformat(),
        "option": (
            {
                "symbol": opt_preview.get("symbol"),
                "strike": opt_preview.get("strike"),
                "entry": opt_entry,
                "ltp": opt_preview.get("ltp"),
                "sl": opt_preview.get("sl"),
                "target": opt_preview.get("target"),
                "risk": opt_preview.get("risk"),
            }
            if opt_preview and not opt_preview.get("error")
            else None
        ),
    }
    _save_locks(locks)

    s = dict(s)
    s["entry_ref"] = entry_ref
    s["created_at"] = now.isoformat()
    return s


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

    if m.get("source") == "fyers":
        return fyers.fetch_crude_candles(m["symbol"], days=days, resolution=tf)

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
            "entry": ltp,
            "ltp": ltp,
            "sl": lv["sl"] if lv else None,
            "target": lv["target"] if lv else None,
            "risk": lv["risk"] if lv else None,
        }
        return preview, oi_summary
    except Exception as e:
        log.warning("NIFTY option preview error: %s", e)
        return {"error": str(e)}, oi_summary


def _option_candles(symbol: str, timeframe: str):
    """Option premium ki closed candles. Fail hone par None (fallback logic chalegi)."""
    tf = str(timeframe).replace("min", "").strip()
    try:
        return fyers.fetch_crude_candles(symbol, days=TIMEFRAME_DAYS.get(tf, 5), resolution=tf)
    except Exception as e:
        log.warning("Option candles fail for %s: %s", symbol, e)
        return None


def _premium_plan(market: str, timeframe: str, s: dict, spot: float, now: datetime) -> dict | None:
    """Signal candle ke liye premium entry plan. Pehli baar banne par lock hota hai.

    Returns dict: plan + symbol + ltp_now + option_candles. Signal HOLD ya leg na mile to None.
    """
    if s.get("signal") not in ("BUY", "SELL"):
        return None
    try:
        leg = options.pick_leg(
            spot,
            "CE" if s["signal"] == "BUY" else "PE",
            choice=secret("NIFTY_STRIKE", "ATM"),
            today=now.date(),
            expiry_override=secret("NIFTY_EXPIRY"),
        )
        symbol = leg["symbol"]
        ltp_now = fyers.ltp(symbol)
    except Exception as e:
        log.error("Premium plan: leg/LTP fail: %s", e)
        return None

    candles = _option_candles(symbol, timeframe)
    key = f"premium:{market}:{timeframe}:{s['signal']}:{s['signal_candle']}"
    day = str(s["signal_candle"])[:10]
    locks = {k: v for k, v in _load_locks().items() if str(v.get("day", "")) == day}
    if key in locks:
        plan = locks[key]["plan"]
    else:
        plan = entry_gate.build_plan(ltp_now, candles)
        locks[key] = {"day": day, "plan": plan}
        _save_locks(locks)

    return {"plan": plan, "symbol": symbol, "ltp_now": ltp_now, "candles": candles, "key": key}


def _maybe_open_premium(market: str, timeframe: str, s: dict, spot: float, now: datetime) -> None:
    if state.candle_used(market, timeframe, s["signal_candle"]):
        return
    pp = _premium_plan(market, timeframe, s, spot, now)
    if pp is None:
        return
    ok, why = entry_gate.check_cross(pp["plan"], pp["ltp_now"], pp["candles"])
    if not ok:
        log.info("%s %smin premium entry wait: %s", market, timeframe, why)
        return
    log.info("%s %smin premium entry: %s", market, timeframe, why)
    _maybe_open(market, timeframe, s, spot, now, target_pct=entry_gate.T2_PCT)



def _crude_key(market: str, tf: str, sig: str, candle: str) -> str:
    return f"crudeplan:{market}:{tf}:{sig}:{candle}"


def _crude_plan_for(market: str, tf: str, s: dict) -> dict | None:
    if market == "NIFTY" or not entry_gate.CRUDE_PLAN_GATE:
        return None
    sig, candle = s.get("signal"), s.get("signal_candle")
    if sig not in ("BUY", "SELL") or not candle:
        return None
    rec = _load_locks().get(_crude_key(market, tf, sig, candle))
    return rec.get("plan") if rec else None


def _crude_make_plan(market: str, tf: str, s: dict, df, now: datetime) -> None:
    if market == "NIFTY" or not entry_gate.CRUDE_PLAN_GATE:
        return
    sig, candle = s.get("signal"), s.get("signal_candle")
    if sig not in ("BUY", "SELL") or not candle:
        return
    key = _crude_key(market, tf, sig, candle)
    locks = _load_locks()
    if key in locks:
        return
    plan = entry_gate.build_spot_plan(sig, float(s.get("entry_ref") or df["close"].iloc[-1]), s.get("sl"), df)
    locks[key] = {"day": str(candle)[:10], "candle": candle, "plan": plan}
    _save_locks(locks)


def _crude_check_pending(market: str, tf: str, df, spot: float, now: datetime) -> None:
    """Pending crude plans: jab plan wali candle closed ho jaye, tab close ko trigger se check karo."""
    if market == "NIFTY" or not entry_gate.CRUDE_PLAN_GATE:
        return
    prefix = f"crudeplan:{market}:{tf}:"
    locks = _load_locks()
    changed = False
    for key, rec in locks.items():
        if not key.startswith(prefix):
            continue
        plan = rec.get("plan") or {}
        if plan.get("status") != "pending":
            continue
        candle = rec.get("candle")
        if state.candle_used(market, tf, candle):
            plan["status"] = "entered"
            changed = True
            continue
        mask = df["datetime"] == pd.Timestamp(candle)
        if not mask.any():
            continue
        i = int(mask.values.argmax())
        if i >= len(df) - 1:
            continue  # plan wali candle abhi khuli hai
        ok, why = entry_gate.check_spot_cross(plan, float(df["close"].iloc[i]), spot)
        if not ok:
            plan["status"] = "rejected"
            plan["why"] = why
            changed = True
            log.info("%s %smin crude plan rejected: %s", market, tf, why)
            continue
        s2 = {"signal": plan["signal"], "signal_candle": candle, "sl": plan["sl"], "entry_ref": plan["trigger"]}
        _maybe_open(market, tf, s2, spot, now)
        plan["status"] = "entered" if state.candle_used(market, tf, candle) else "rejected"
        plan["why"] = why if plan["status"] == "entered" else "trade nahi khula (MAX_OPEN ya levels)"
        changed = True
    if changed:
        _save_locks(locks)


def peek(market: str, timeframe: str = "5") -> dict:
    """UI ke liye: sirf signal dekho, koi trade mat kholo."""
    now = datetime.now(IST)
    tf = str(timeframe).replace("min", "").strip()
    df = _candles(market, timeframe=tf)
    if df is None or df.empty:
        raise RuntimeError(f"{market} {tf}min: koi candle data nahi mila")
    spot = float(df["close"].iloc[-1])
    s = trade_setup.setup(df)
    s = _lock_preview(market, tf, spot, s, None, now)

    out = {
        "market": market,
        "spot": spot,
        "setup": s,
        "timeframe": f"{tf} min",
    }
    opt_preview = None
    if market == "NIFTY":
        opt_preview, oi_summary = _nifty_option_preview(spot, s["signal"], now)
        out["option"] = opt_preview
        out["oi"] = oi_summary
    out["setup"] = _lock_preview(market, tf, spot, s, opt_preview, now)
    out["why"] = trade_setup.explain(df)
    if market != "NIFTY":
        cp = _crude_plan_for(market, tf, s)
        if cp:
            out["spot_plan"] = cp
    if market == "NIFTY" and entry_gate.PREMIUM_GATE:
        pp = _premium_plan(market, tf, s, spot, now)
        if pp:
            ok, why = entry_gate.check_cross(pp["plan"], pp["ltp_now"], pp["candles"])
            out["premium_plan"] = {**pp["plan"], "symbol": pp["symbol"], "ltp_now": pp["ltp_now"],
                                   "entry_ok": ok, "entry_why": why, "signal": s["signal"]}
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


def _greeks_check(market: str, spot: float, signal: str, now: datetime, inst: dict) -> tuple[bool, str]:
    """True to trade khulega. Sirf NIFTY options par lagta hai. Data na mile to trade khulne deta hai."""
    if market != "NIFTY" or not GREEKS_GATE:
        return True, "greeks gate off"
    try:
        opt = "CE" if signal == "BUY" else "PE"
        leg = options.pick_leg(
            spot,
            opt,
            choice=secret("NIFTY_STRIKE", "ATM"),
            today=now.date(),
            expiry_override=secret("NIFTY_EXPIRY"),
        )
        strike = float(leg["strike"])
        expiry = date.fromisoformat(leg["expiry"])
        T = greeks.years_to_expiry(expiry, now)
        price = float(inst["entry"])

        iv = greeks.implied_vol(price, spot, strike, T, RISK_FREE_RATE, opt)
        if iv is None:
            return True, "IV nikal nahi paayi, gate skip"
        g = greeks.greeks(spot, strike, T, RISK_FREE_RATE, iv, opt)
        if g is None:
            return True, "greeks nahi nikle, gate skip"
    except Exception as e:
        log.warning("Greeks check error (trade khulne diya): %s", e)
        return True, f"greeks error, gate skip: {e}"

    reasons = []
    if not (IV_MIN <= iv <= IV_MAX):
        reasons.append(f"IV {iv:.1%} range ({IV_MIN:.0%} to {IV_MAX:.0%}) ke bahar")
    delta_abs = abs(g["delta"])
    if not (DELTA_MIN <= delta_abs <= DELTA_MAX):
        reasons.append(f"|delta| {delta_abs:.2f} range ({DELTA_MIN} to {DELTA_MAX}) ke bahar")
    theta_pct = abs(g["theta_per_day"]) / price if price > 0 else 0.0
    if theta_pct > THETA_PCT_MAX:
        reasons.append(f"theta decay {theta_pct:.0%}/din premium ka (max {THETA_PCT_MAX:.0%})")

    if reasons:
        return False, "; ".join(reasons)
    return True, f"IV {iv:.1%}, delta {g['delta']:.2f}, theta/din {g['theta_per_day']:.2f}"


def _maybe_open(market: str, timeframe: str, s: dict, spot: float, now: datetime,
                target_pct: float | None = None) -> None:
    if state.candle_used(market, timeframe, s["signal_candle"]):
        log.info("%s %smin skipped: candle %s already used", market, timeframe, s["signal_candle"])
        return

    try:
        inst = _instrument(market, s["signal"], spot, now)
    except Exception as e:
        log.error("%s %smin entry skipped: %s", market, timeframe, e)
        return

    ok, why = _greeks_check(market, spot, s["signal"], now, inst)
    if not ok:
        log.info("%s %smin skipped by greeks: %s", market, timeframe, why)
        return
    log.info("%s %smin greeks ok: %s", market, timeframe, why)

    if FLIP_CLOSES:
        for t in state.open_trades(market, timeframe):
            if t["signal"] != s["signal"]:
                price = _current_price(market, t, spot) or t.get("last_price") or t["entry_price"]
                _close(t, price, "Signal flip", now)

    if len(state.open_trades(market, timeframe)) >= MAX_OPEN_TRADES:
        log.info("%s %smin skipped: MAX_OPEN_TRADES (%s) reached", market, timeframe, MAX_OPEN_TRADES)
        return

    if market == "NIFTY":
        lv = levels.option_levels(inst["entry"])
        if lv and target_pct:
            lv["target"] = round(inst["entry"] * (1 + target_pct), 2)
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

    if market != "NIFTY" and s.get("entry_ref") is not None:
        # Crude (spot): entry candle ki locked price par trade khule, live price par nahi,
        # taaki entry, SL aur target refresh par na badlen.
        inst["entry"] = float(s["entry_ref"])
        lv = levels.spot_levels(inst["position"], inst["entry"], s["sl"])
        if not lv:
            log.warning("%s %smin skipped: locked entry par levels invalid", market, timeframe)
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
        "t1": round(inst["entry"] * (1 + entry_gate.T1_PCT), 2) if market == "NIFTY" else None,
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
    s = _lock_preview(market, timeframe, spot, s, None, now)

    for t in state.open_trades(market, timeframe):
        price = _current_price(market, t, spot)
        if price is None:
            continue
        state.touch(t["id"], price, now.isoformat())
        reason = levels.hit(t["position"], t["sl"], t["target"], price)
        if reason:
            _close(t, price, reason, now)
        elif t.get("t1") and price >= t["t1"]:
            log.info("%s %smin T1 %.2f touched (trade chal raha hai, target T2 %.2f)",
                     market, timeframe, t["t1"], t["target"])

    if market != "NIFTY":
        if s["signal"] != "HOLD":
            _crude_make_plan(market, timeframe, s, df, now)
        _crude_check_pending(market, timeframe, df, spot, now)
    elif s["signal"] != "HOLD":
        if entry_gate.PREMIUM_GATE:
            _maybe_open_premium(market, timeframe, s, spot, now)
        else:
            _maybe_open(market, timeframe, s, spot, now)

    return {
        "market": market,
        "timeframe": timeframe,
        "status": "active",
        "signal": s["signal"],
        "spot": spot,
        "open": len(state.open_trades(market, timeframe)),
    }
