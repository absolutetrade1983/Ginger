from datetime import date, datetime

import pytest

from ginger import state
from ginger.config import IST, crude_front_month
from ginger import options


@pytest.fixture(autouse=True)
def tmp_state(tmp_path, monkeypatch):
    monkeypatch.setattr(state, "PATH", tmp_path / "state.json")


def test_multiple_trades_per_day_are_saved_with_time():
    t1 = datetime(2026, 12, 28, 10, 0, tzinfo=IST)
    t2 = datetime(2026, 12, 28, 11, 30, tzinfo=IST)
    state.open_trade("NIFTY", "BUY", 150.0, t1)
    state.close_trade("NIFTY", t2, 170.0)
    state.open_trade("NIFTY", "SELL", 160.0, t2)
    trades = state.get_trades("NIFTY", t2)
    assert len(trades) == 2
    assert trades[0]["status"] == "closed" and trades[0]["exit_price"] == 170.0
    assert trades[1]["side"] == "SELL" and trades[1]["entry_time"] == t2.isoformat()


def test_open_trade_is_latest_open_one():
    now = datetime(2026, 12, 28, 10, 0, tzinfo=IST)
    state.open_trade("NIFTY", "BUY", 150.0, now)
    assert state.get_open_trade("NIFTY", now)["side"] == "BUY"
    state.close_trade("NIFTY", now, 151.0)
    assert state.get_open_trade("NIFTY", now) is None


def test_trades_are_per_market():
    now = datetime(2026, 12, 28, 10, 0, tzinfo=IST)
    state.open_trade("NIFTY", "BUY", 150.0, now)
    assert state.get_trades("CRUDEOIL", now) == []


def test_old_single_trade_format_still_reads():
    now = datetime(2026, 12, 28, 10, 0, tzinfo=IST)
    state.PATH.write_text('{"NIFTY:2026-12-28": {"side": "BUY", "entry_price": 1.0, "entry_time": "x", "status": "open"}}')
    assert len(state.get_trades("NIFTY", now)) == 1


def test_crude_front_month_rolls_over():
    assert crude_front_month(datetime(2026, 12, 10, tzinfo=IST)) == "MCX:CRUDEOILM26DECFUT"
    assert crude_front_month(datetime(2026, 12, 20, tzinfo=IST)) == "MCX:CRUDEOILM27JANFUT"


def test_atm_rounds_to_nearest_50():
    assert options.atm_strike(24026) == 24000
    assert options.atm_strike(24040) == 24050


def test_itm_otm_direction():
    assert options.pick_strike(24000, "CE", "ITM") == 23950
    assert options.pick_strike(24000, "CE", "OTM") == 24050
    assert options.pick_strike(24000, "PE", "ITM") == 24050
    assert options.pick_strike(24000, "PE", "OTM") == 23950


def test_weekly_expiry_is_next_tuesday():
    assert options.weekly_expiry(date(2026, 12, 28)) == date(2026, 12, 29)
    assert options.weekly_expiry(date(2026, 12, 29)) == date(2026, 12, 29)


def test_fyers_symbol_format():
    assert options.fyers_symbol(date(2026, 12, 29), 24000, "CE") == "NSE:NIFTY26D2924000CE"
    assert options.fyers_symbol(date(2026, 1, 6), 24000, "PE") == "NSE:NIFTY2610624000PE"


import pandas as pd  # noqa: E402

from ginger import setup as trade_setup  # noqa: E402


def _df(rows):
    base = datetime(2026, 12, 28, 9, 15, tzinfo=IST)
    recs = []
    for i, (o, h, l, c) in enumerate(rows):
        recs.append({"datetime": base + pd.Timedelta(minutes=5 * i), "open": o, "high": h, "low": l, "close": c})
    return pd.DataFrame(recs)


def _uptrend_rows(n=80):
    rows, price = [], 24000.0
    for i in range(n):
        o = price
        price += 3
        rows.append((o, price + 2, o - 1, price))
    return rows


def test_bullish_engulfing_in_uptrend_gives_buy():
    rows = _uptrend_rows()
    o = rows[-1][3]
    rows += [(o + 2, o + 3, o - 4, o - 3),   # bearish candle (prev)
             (o - 4, o + 8, o - 5, o + 6)]   # bullish engulfing (signal candle, closed)
    rows += [(o + 6, o + 7, o + 5, o + 6.5)]  # live candle
    res = trade_setup.setup(_df(rows))
    assert res["trend"] == 1
    assert res["signal"] == "BUY"
    assert res["sl"] < res["target"]


def test_no_signal_when_adx_is_low():
    rows = [(24000, 24001, 23999, 24000)] * 80
    res = trade_setup.setup(_df(rows))
    assert res["signal"] == "HOLD"
