import pytest

from tempo import orb
from tempo.orb import Bar, Skip, Trade

SLOTS = [f"{m // 60:02d}:{m % 60:02d}" for m in range(9 * 60 + 30, 16 * 60, 5)]


def day(overrides=None, last="15:55", base=(101.5, 101.6, 101.4, 101.5)):
    """A full session of flat bars at 101.5, a 99-101 opening range, then `overrides` {hhmm: (o, h, l, c)}."""
    bars = {s: Bar(s, *base) for s in SLOTS if s <= last}
    for s in ("09:30", "09:35", "09:40"):
        bars[s] = Bar(s, 100.0, 101.0, 99.0, 100.5)
    for s, ohlc in (overrides or {}).items():
        bars[s] = Bar(s, *ohlc)
    return bars


def quiet_after_range(extra=None):
    """Nothing after the range ever closes above 101."""
    quiet = {s: (100.5, 100.9, 100.1, 100.5) for s in SLOTS if s >= "09:45"}
    quiet.update(extra or {})
    return quiet


def test_target_hit_exits_at_one_r_and_pays_the_cost():
    t = orb.find_trade(day({"09:55": (101.8, 103.2, 101.7, 103.0)}), "16:00")
    assert isinstance(t, Trade)
    assert (t.trigger_hhmm, t.entry_hhmm, t.exit_hhmm, t.reason) == ("09:45", "09:50", "09:55", "target")
    assert (t.entry, t.stop, t.target, t.exit) == (101.5, 100.0, 103.0, 103.0)
    assert t.r_multiple == pytest.approx(1.0)
    assert t.net_return == pytest.approx(103.0 / 101.5 - 1 - orb.ROUND_TRIP_COST)


def test_stop_hit_exits_at_the_range_midpoint():
    t = orb.find_trade(day({"09:55": (101.4, 101.5, 99.8, 100.2)}), "16:00")
    assert t.reason == "stop" and t.exit == 100.0 and t.exit_hhmm == "09:55"
    assert t.r_multiple == pytest.approx(-1.0)


def test_stop_wins_when_one_bar_touches_both():
    t = orb.find_trade(day({"09:50": (101.5, 103.5, 99.9, 101.0)}), "16:00")
    assert t.reason == "stop" and t.exit == 100.0


def test_no_hit_exits_flat_at_the_open_of_the_last_five_minutes():
    t = orb.find_trade(day(), "16:00")
    assert (t.reason, t.exit_hhmm, t.exit) == ("close", "15:55", 101.5)
    assert t.net_return == pytest.approx(-orb.ROUND_TRIP_COST)


def test_early_close_day_exits_at_12_55():
    t = orb.find_trade(day(last="12:55"), "13:00")
    assert (t.reason, t.exit_hhmm) == ("close", "12:55")


def test_no_close_above_the_range_high_is_no_trade():
    s = orb.find_trade(day(quiet_after_range()), "16:00")
    assert s == Skip("no_breakout")


def test_a_trigger_bar_starting_at_10_55_is_taken_but_11_00_is_not():
    late = quiet_after_range({"10:55": (100.9, 101.7, 100.8, 101.6), "11:00": (101.6, 101.8, 101.5, 101.7)})
    t = orb.find_trade(day(late), "16:00")
    assert isinstance(t, Trade) and t.trigger_hhmm == "10:55" and t.entry_hhmm == "11:00"
    too_late = quiet_after_range({"11:00": (100.9, 101.7, 100.8, 101.6)})
    assert orb.find_trade(day(too_late), "16:00") == Skip("no_breakout")


def test_close_exactly_at_the_range_high_is_not_a_breakout():
    flat = quiet_after_range({"09:45": (100.9, 101.2, 100.8, 101.0)})
    assert orb.find_trade(day(flat), "16:00") == Skip("no_breakout")


def test_entry_that_gaps_through_the_stop_is_skipped():
    assert orb.find_trade(day({"09:50": (99.9, 101.0, 99.5, 100.5)}), "16:00") == Skip("entry_beyond_stop")


def test_a_missing_bar_never_trades_on_a_guess():
    bars = day()
    del bars["09:40"]
    assert orb.find_trade(bars, "16:00") == Skip("range_incomplete")
    bars = day()
    del bars["12:00"]
    assert orb.find_trade(bars, "16:00") == Skip("missing_bar")


def test_the_day_must_be_complete_through_the_exit_bar():
    assert orb.find_trade(day(last="15:50"), "16:00") == Skip("missing_bar")


def test_spy_return_uses_the_same_entry_and_exit_bars():
    t = orb.find_trade(day({"09:55": (101.8, 103.2, 101.7, 103.0)}), "16:00")
    assert orb.spy_return(t, {"09:50": 500.0, "09:55": 505.0}) == pytest.approx(0.01)
    assert orb.spy_return(t, {"09:50": 500.0}) is None


def test_summary_waits_for_enough_days_before_any_verdict():
    rows = [{"date": f"2026-12-{d:02d}", "net_excess": 0.01, "r_multiple": 1.0, "reason": "target"} for d in (1, 2, 3)]
    s = orb.summarize(rows)
    assert s["days"] == 3 and s["trades"] == 3 and s["verdict"] == "NOT ENOUGH DAYS"


def test_summary_uses_one_number_per_day_not_one_per_trade():
    rows = ([{"date": "2026-12-01", "net_excess": 0.01, "r_multiple": 1.0, "reason": "target"}] * 50
            + [{"date": "2026-12-02", "net_excess": -0.01, "r_multiple": -1.0, "reason": "stop"}])
    s = orb.summarize(rows)
    assert s["days"] == 2
    assert s["mean_daily_net_excess"] == pytest.approx(0.0)


def test_exit_hhmm_is_five_minutes_before_the_close():
    assert orb.exit_hhmm("16:00") == "15:55" and orb.exit_hhmm("13:00") == "12:55"
