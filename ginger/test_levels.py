from ginger import levels


def test_option_levels():
    lv = levels.option_levels(100, sl_pct=0.25, rr=2)
    assert lv == {"sl": 75.0, "target": 150.0, "risk": 25.0}


def test_hit_long_and_short():
    assert levels.hit("LONG", 75, 150, 74) == "SL"
    assert levels.hit("LONG", 75, 150, 150) == "Target"
    assert levels.hit("LONG", 75, 150, 100) is None
    assert levels.hit("SHORT", 80, 60, 81) == "SL"
    assert levels.hit("SHORT", 80, 60, 59) == "Target"


def test_pnl_net_with_costs():
    p = levels.trade_pnl("LONG", 100, 150, lot_size=75, lots=1, cost_per_order=40)
    assert p == {"gross": 3750.0, "costs": 80.0, "net": 3670.0}


def test_short_pnl_and_r_multiple():
    assert levels.trade_pnl("SHORT", 100, 90, 10, 1, 0)["gross"] == 100.0
    assert levels.r_multiple("LONG", 100, 150, 25) == 2.0
