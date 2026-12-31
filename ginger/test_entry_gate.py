import pandas as pd

from ginger import entry_gate as eg


def _ohlc(rows):
    return pd.DataFrame(rows, columns=["high", "low", "close"])


def test_fallback_move_when_no_candles():
    move, basis = eg.expected_move(None, 160)
    assert move == round(160 * eg.PREMIUM_MOVE_PCT, 2)
    assert "fallback" in basis


def test_atr_move_used_when_enough_candles(monkeypatch):
    monkeypatch.setattr(eg, "PREMIUM_MOVE_MULT", 1.0)
    rows = [(13, 9, 10) for _ in range(20)]  # TR 4 har candle
    move, basis = eg.expected_move(_ohlc(rows), 160)
    assert move == 4.0 and "ATR" in basis


def test_build_plan_trigger_is_ltp_plus_move():
    plan = eg.build_plan(160, None)
    assert plan["trigger"] == round(160 + plan["move_pts"], 2)
    assert plan["sl"] < plan["trigger"] < plan["target"]


def test_no_entry_when_live_touches_but_closed_below():
    plan = {"trigger": 170.0, "chase_max": 178.5}
    candles = pd.DataFrame({"close": [160, 165, 171]})  # iloc[-2]=165 closed
    ok, why = eg.check_cross(plan, 171.0, candles)
    assert not ok and "165" in why


def test_entry_when_closed_crosses_trigger():
    plan = {"trigger": 170.0, "chase_max": 178.5}
    candles = pd.DataFrame({"close": [160, 172, 171]})  # iloc[-2]=172 closed
    ok, _ = eg.check_cross(plan, 171.0, candles)
    assert ok


def test_chase_guard_blocks_far_above_trigger():
    plan = {"trigger": 170.0, "chase_max": 178.5}
    candles = pd.DataFrame({"close": [160, 175, 185]})
    ok, why = eg.check_cross(plan, 185.0, candles)
    assert not ok and "chase" in why


def test_live_fallback_when_no_candles():
    plan = {"trigger": 170.0, "chase_max": 178.5}
    ok, why = eg.check_cross(plan, 171.0, None)
    assert ok and "live LTP" in why
