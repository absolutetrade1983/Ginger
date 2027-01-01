from datetime import datetime, timedelta

from ginger.config import IST
from ginger.fyers import _cache_fresh, _bucket_start


def dt(h, m, s=0):
    return datetime(2027, 1, 4, h, m, s, tzinfo=IST)


def test_bucket_start_aligns_to_timeframe():
    assert _bucket_start(dt(9, 47, 12), 5) == dt(9, 45)
    assert _bucket_start(dt(9, 47, 12), 15) == dt(9, 45)
    assert _bucket_start(dt(9, 47, 12), 30) == dt(9, 30)


def test_fetch_after_grace_is_fresh_for_rest_of_candle():
    fetched = dt(9, 45, 30)  # 30s after 9:45 bucket opened, past the grace window
    assert _cache_fresh(fetched, dt(9, 49, 59), 5)


def test_fetch_inside_grace_is_not_trusted():
    fetched = dt(9, 50, 5)  # new 5-min bucket just opened, candle may not be published yet
    assert not _cache_fresh(fetched, dt(9, 50, 10), 5)


def test_old_bucket_is_stale():
    fetched = dt(9, 45, 30)
    assert not _cache_fresh(fetched, dt(9, 50, 1), 5)


def test_fifteen_min_cache_survives_five_min_boundaries():
    fetched = dt(9, 45, 30)
    assert _cache_fresh(fetched, dt(9, 59, 0), 15)  # same 15m bucket (9:45-10:00)
    assert not _cache_fresh(fetched, dt(10, 0, 5), 15)
    assert _cache_fresh(dt(9, 45, 30), dt(9, 47, 0), 15)
