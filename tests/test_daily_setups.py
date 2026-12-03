from datetime import date

import pytest

from tempo.daily_setups import CAP_PER_SOURCE, SOURCES, find_setups, pick, record_signals, rsi
from tests.test_ledger import make_ledger

DAY = date(2026, 11, 3)


def test_the_five_sources_are_the_registered_names():
    assert SOURCES == {"breakout_20d": "setup_breakout_20d_v1", "bull_flag": "setup_bull_flag_v1",
                       "reclaim_ma20": "setup_reclaim_ma20_v1", "oversold": "setup_oversold_v1",
                       "oversold_bounce": "setup_oversold_bounce_v1"}


def test_rsi_is_zero_when_it_only_falls_and_100_when_it_only_rises_and_none_when_short():
    assert rsi([float(100 - i) for i in range(20)]) == 0.0
    assert rsi([float(100 + i) for i in range(20)]) == 100.0
    assert rsi([1.0] * 14) is None


def test_rsi_uses_wilders_smoothing_after_the_first_fourteen_changes():
    closes = [100.0 + (i % 3) * 1.5 - (i % 2) for i in range(20)]
    changes = [closes[i] - closes[i - 1] for i in range(1, len(closes))]
    gains, losses = [max(c, 0.0) for c in changes], [max(-c, 0.0) for c in changes]
    ag, al = sum(gains[:14]) / 14, sum(losses[:14]) / 14
    for g, lo in zip(gains[14:], losses[14:]):
        ag, al = (ag * 13 + g) / 14, (al * 13 + lo) / 14
    assert rsi(closes) == pytest.approx(100 - 100 / (1 + ag / al))


def test_too_few_closes_find_nothing():
    assert find_setups([100.0] * 29) == []


def test_a_flat_series_has_no_setup():
    assert find_setups([100.0] * 30) == []


def test_breakout_needs_a_close_above_every_one_of_the_prior_twenty():
    assert "breakout_20d" in find_setups([100.0] * 29 + [101.0])
    assert "breakout_20d" not in find_setups([100.0] * 29 + [100.0])
    rising_then_equal = [100.0] * 20 + [105.0] + [100.0] * 8 + [105.0]
    assert "breakout_20d" not in find_setups(rising_then_equal)     # equal to a prior close is not above it


def test_bull_flag_is_a_ten_percent_run_then_five_tight_closes():
    closes = [100.0] * 15 + [100 + 1.5 * i for i in range(1, 11)] + [115.0, 115.5, 114.8, 115.2, 115.0]
    assert "bull_flag" in find_setups(closes)
    loose = closes[:-5] + [115.0, 120.5, 114.0, 115.2, 115.0]        # range over 5% of the last close
    assert "bull_flag" not in find_setups(loose)
    slow = [100.0] * 15 + [100 + 0.5 * i for i in range(1, 11)] + [105.0] * 5
    assert "bull_flag" not in find_setups(slow)                       # run of 5%, not 10%


def test_reclaim_is_below_the_prior_average_then_above_the_new_one():
    closes = [100.0] * 28 + [98.0, 101.0]
    assert "reclaim_ma20" in find_setups(closes)
    assert "reclaim_ma20" not in find_setups([100.0] * 28 + [101.0, 102.0])      # never closed under the average


def test_oversold_is_rsi_under_30_and_the_bounce_is_the_first_up_close_after_it():
    falling = [float(130 - i) for i in range(30)]
    assert "oversold" in find_setups(falling)
    assert "oversold_bounce" not in find_setups(falling)
    bounced = falling + [falling[-1] + 1.0]
    tags = find_setups(bounced)
    assert "oversold_bounce" in tags
    assert "oversold_bounce" not in find_setups(falling + [falling[-1] - 1.0])    # fell again: no bounce


def hit(symbol, close, volume):
    return {"symbol": symbol, "close": close, "volume": volume, "setup": "breakout_20d"}


def test_pick_keeps_the_highest_dollar_volume_and_caps_the_day():
    hits = [hit(f"S{i:02d}", 10.0, 1_000_000 + i) for i in range(CAP_PER_SOURCE + 5)]
    chosen = pick(hits)
    assert len(chosen) == CAP_PER_SOURCE
    assert chosen[0]["symbol"] == f"S{CAP_PER_SOURCE + 4:02d}"
    assert pick([hit("B", 10.0, 100), hit("A", 10.0, 100)])[0]["symbol"] == "A"      # ties by symbol


def test_record_signals_writes_long_signals_once_and_ignores_a_repeat(tmp_path):
    ledger = make_ledger(tmp_path)
    hits = [{"symbol": "AAA", "close": 50.0, "volume": 2_000_000, "setup": "breakout_20d", "rsi": 62.5}]
    first = record_signals("breakout_20d", hits, DAY, ledger)
    assert [(r["source"], r["symbol"], r["direction"], r["event_id"], r["price"]) for r in first] == [
        ("setup_breakout_20d_v1", "AAA", 1, "20261103", 50.0)]
    assert first[0]["features"]["round_trip_cost"] == 0.002
    assert record_signals("breakout_20d", hits, DAY, ledger) == []
