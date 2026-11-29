from datetime import date, datetime
from zoneinfo import ZoneInfo

from tempo.data import Bars
from tempo.exec_score import Intraday, why_unscored
from tempo.ledger import Ledger, report
from tempo.ledger_score import score_pending
from tempo.unscored import due_date, load_reasons, overdue, save_reasons

from tests.test_ledger_score import DAILY, INTRA, ledger_with

ET = ZoneInfo("America/New_York")


def signal(day, symbol="AAA", source="src_v1"):
    return {"signal_id": f"{source}:{symbol}:{day}", "source": source, "symbol": symbol, "date_et": day,
            "direction": 1, "features": {}}


def test_due_date_counts_trading_days_from_the_day_after_the_signal():
    assert due_date(signal("2026-11-03"), 1) == date(2026, 11, 4)
    assert due_date(signal("2026-11-03"), 5) == date(2026, 11, 10)
    assert due_date(signal("2026-11-25"), 1) == date(2026, 11, 27)          # Thanksgiving is skipped


def test_overdue_means_the_exit_day_is_past_and_there_is_no_score():
    sigs = [signal("2026-11-03", "AAA"), signal("2026-11-03", "BBB")]
    scored = {("src_v1:AAA:2026-11-03", 1)}
    assert overdue(sigs, scored, date(2026, 11, 4), horizons=(1,)) == []    # the exit day itself is not late yet
    late = overdue(sigs, scored, date(2026, 11, 5), horizons=(1,))
    assert [(s["symbol"], h) for s, h in late] == [("BBB", 1)]


def test_each_missing_input_has_its_own_reason():
    s = signal("2026-11-03")
    d, b, i, bi = DAILY["AAA"], DAILY["SPY"], INTRA["AAA"], INTRA["SPY"]
    short = Bars(d.dates[-5:], d.open[-5:], d.high[-5:], d.low[-5:], d.close[-5:])
    ended = Bars(d.dates[:-4], d.open[:-4], d.high[:-4], d.low[:-4], d.close[:-4])   # stops before the entry day
    no_exit = Intraday({("2026-11-04", "09:40"): 10.0})
    assert why_unscored(s, None, b, i, bi, 1) == "no daily bars"
    assert why_unscored(s, d, b, None, bi, 1) == "no 5-minute bars"
    assert why_unscored(s, d, None, i, bi, 1) == "no SPY data"
    assert why_unscored(s, d, b, i, None, 1) == "no SPY data"
    assert why_unscored(s, ended, b, i, bi, 1) == "daily bars end before the exit day"
    assert why_unscored(s, d, b, Intraday({}), bi, 1) == "no 09:40 bar on the entry day"
    assert why_unscored(s, d, b, no_exit, bi, 1) == "no exit bar on the exit day"
    assert why_unscored(s, d, b, i, Intraday({}), 1) == "no SPY 5-minute bar"
    assert why_unscored(s, short, b, i, bi, 1) == "too little history for a beta"


def test_score_pending_reports_why_each_signal_waits(tmp_path):
    ledger = ledger_with(tmp_path, symbols=("AAA", "ZZZ"))
    seen = []
    score_pending(ledger, DAILY.get, INTRA.get, horizons=(1,), on_waiting=lambda s, h, why: seen.append((s["symbol"], h, why)))
    assert seen == [("ZZZ", 1, "no daily bars")]


def test_reasons_survive_a_round_trip_and_a_missing_file_is_empty(tmp_path):
    path = tmp_path / "unscored.json"
    assert load_reasons(path) == {}
    save_reasons(path, {("a", 5): "no daily bars"})
    assert load_reasons(path) == {("a", 5): "no daily bars"}


def test_a_damaged_reasons_file_is_empty_not_a_crash(tmp_path):
    path = tmp_path / "unscored.json"
    path.write_text("{not json", encoding="utf-8")
    assert load_reasons(path) == {}


def test_the_report_prints_the_unscored_count_and_reason_next_to_each_result(tmp_path):
    now = [datetime(2026, 11, 3, 20, 0, tzinfo=ET)]
    ledger = Ledger(tmp_path / "l.jsonl", clock=lambda: now[0].timestamp())
    for s in ("AAA", "ZZZ"):
        ledger.record_signal(source="src_v1", symbol=s, direction=1, event_id="e1")
    score_pending(ledger, DAILY.get, INTRA.get, horizons=(1,))
    now[0] = datetime(2026, 11, 6, 20, 0, tzinfo=ET)
    save_reasons(tmp_path / "unscored.json", {("src_v1:ZZZ:e1", 1): "no daily bars"})
    lines = report(ledger).splitlines()
    one_day = next(line for line in lines if line.startswith("   1-day"))
    assert one_day.endswith("| due but unscored: 1 (no daily bars 1)")
    assert next(line for line in lines if line.startswith("   5-day")).endswith("| due but unscored: 0")


def test_a_late_signal_with_no_saved_reason_is_still_counted(tmp_path):
    now = [datetime(2026, 11, 3, 20, 0, tzinfo=ET)]
    ledger = Ledger(tmp_path / "l.jsonl", clock=lambda: now[0].timestamp())
    ledger.record_signal(source="src_v1", symbol="ZZZ", direction=1, event_id="e1")
    now[0] = datetime(2026, 11, 6, 20, 0, tzinfo=ET)
    one_day = next(line for line in report(ledger).splitlines() if line.startswith("   1-day"))
    assert one_day.endswith("| due but unscored: 1 (reason not recorded 1)")


def test_one_line_per_source_and_horizon_with_late_signals():
    from tempo.unscored import by_source
    sigs = [signal("2026-11-03", "AAA", "b_v1"), signal("2026-11-03", "BBB", "a_v1"), signal("2026-11-03", "CCC", "c_v1")]
    scores = [{"signal_id": sigs[2]["signal_id"], "horizon": 1}]
    reasons = {(sigs[1]["signal_id"], 1): "no daily bars"}
    assert by_source(sigs, scores, date(2026, 11, 6), reasons, horizons=(1,)) == [
        "a_v1 1-day: due but unscored: 1 (no daily bars 1)", "b_v1 1-day: due but unscored: 1 (reason not recorded 1)"]
