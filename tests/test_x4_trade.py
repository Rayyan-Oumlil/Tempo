from dataclasses import asdict
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from tempo import x4_trade as t
from tempo.x4_signal import X4Signal

NOW = datetime(2026, 11, 24, 1, 30, tzinfo=timezone.utc)


def sig(weight=0.5, close=60_000.0, as_of="2026-11-23"):
    return X4Signal(as_of, close, 55_000.0, 0.5, weight > 0, weight, False)


def test_off_signal_with_position_sells_everything():
    p = t.plan_trade(sig(0.0), held_qty=0.05, sleeve_usd=10_000)
    assert (p.action, p.qty) == ("SELL", 0.05)


def test_off_signal_flat_does_nothing():
    assert t.plan_trade(sig(0.0), 0.0, 10_000).action == "HOLD"


def test_on_signal_buys_the_gap_to_target():
    p = t.plan_trade(sig(0.5), 0.0, 12_000)  # target 6,000 USD / 60,000 = 0.1 BTC
    assert (p.action, p.qty, p.target_qty) == ("BUY", 0.1, 0.1)


def test_small_difference_is_skipped():
    assert t.plan_trade(sig(0.5), 0.0999, 12_000).action == "HOLD"


def test_resize_down_sells_only_the_excess():
    p = t.plan_trade(sig(0.25), 0.1, 12_000)  # target 0.05
    assert (p.action, p.qty) == ("SELL", 0.05)


def test_limit_is_marketable_and_on_the_tick():
    assert t.limit_price("BUY", 60_000.0) == 60_300.0
    assert t.limit_price("SELL", 60_000.0) == 59_700.0
    assert (t.limit_price("BUY", 61_161.91) * 4) % 1 == 0


def test_stale_data_refuses():
    with pytest.raises(RuntimeError, match="stale"):
        t.require_fresh(sig(as_of="2026-11-20"), NOW)
    t.require_fresh(sig(as_of="2026-11-23"), NOW)


def test_live_without_sleeve_refuses_and_default_is_dry():
    with pytest.raises(RuntimeError, match="X4_SLEEVE_USD"):
        t.parse_env({"X4_LIVE": "1"})
    assert t.parse_env({"X4_SLEEVE_USD": "5000"}) == (False, 5000.0)
    assert t.parse_env({"X4_LIVE": "true", "X4_SLEEVE_USD": "5000"})[0] is False  # only the exact string "1" arms it


class FakeIB:
    def __init__(self, held):
        self._held = held

    def positions(self):
        return [SimpleNamespace(position=self._held, contract=SimpleNamespace(conId=7))]


def test_dry_run_never_calls_the_sender():
    calls = []
    rec = t.run_once(FakeIB(0.0), SimpleNamespace(conId=7), sig(0.5), 12_000, False, lambda *a, **k: calls.append(1), NOW)
    assert rec["plan"]["action"] == "BUY" and not rec["sent"] and not calls


def test_live_sends_one_ioc_limit_order_with_the_x4_ref():
    sent = []

    def sender(ib, contract, order, *, reason, close):
        sent.append(order)
        return SimpleNamespace(order=SimpleNamespace(orderId=99))

    rec = t.run_once(FakeIB(0.0), SimpleNamespace(conId=7), sig(0.5), 12_000, True, sender, NOW)
    assert rec["sent"] and rec["order_id"] == 99 and len(sent) == 1
    o = sent[0]
    assert (o.action, o.orderType, o.tif, o.orderRef, o.totalQuantity) == ("BUY", "LMT", "IOC", "tempo-x4", 0.1)


def test_live_hold_sends_nothing():
    sent = []
    rec = t.run_once(FakeIB(0.1), SimpleNamespace(conId=7), sig(0.5), 12_000, True, lambda *a, **k: sent.append(1), NOW)
    assert rec["plan"]["action"] == "HOLD" and not sent


# --- fills, retries and health ---------------------------------------------------------------------------------

def book(*results, quotes=(61_000.0, 61_000.0)):
    """A fake broker side: each result is (status, filled) for one sent order."""
    sent, pending, prices = [], list(results), list(quotes)

    def sender(ib, contract, order, *, reason, close):
        sent.append((order, close))
        return SimpleNamespace(order=SimpleNamespace(orderId=len(sent)))

    def settle(trade):
        status, filled = pending.pop(0)
        return {"status": status, "filled": filled}

    def quote():
        return prices.pop(0) if prices else None

    return sent, sender, settle, quote


def run(sender, settle, quote, held=0.0, weight=0.5):
    return t.run_once(FakeIB(held), SimpleNamespace(conId=7), sig(weight), 12_000, True, sender, NOW, settle=settle, quote=quote)


def test_a_full_fill_sends_once_and_leaves_nothing():
    sent, sender, settle, quote = book(("Filled", 0.1))
    rec = run(sender, settle, quote)
    assert len(sent) == 1 and rec["unfilled_qty"] == 0 and t.exit_code(rec) == 0


def test_an_unfilled_order_is_retried_at_the_latest_price_for_what_is_left():
    sent, sender, settle, quote = book(("Cancelled", 0.04), ("Filled", 0.06))
    rec = run(sender, settle, quote)
    (first, first_ref), (second, second_ref) = sent
    assert (first.totalQuantity, first.lmtPrice, first_ref) == (0.1, 60_300.0, 60_000.0)
    assert (second.totalQuantity, second.lmtPrice, second_ref) == (0.06, 61_305.0, 61_000.0)
    assert rec["unfilled_qty"] == 0 and t.exit_code(rec) == 0 and len(rec["attempts"]) == 2


def test_it_gives_up_after_three_orders_and_exits_non_zero():
    sent, sender, settle, quote = book(("Cancelled", 0.0), ("Cancelled", 0.0), ("Cancelled", 0.0), quotes=(61_000.0,) * 5)
    rec = run(sender, settle, quote)
    assert len(sent) == 3 and rec["unfilled_qty"] == 0.1 and t.exit_code(rec) == 1


def test_no_retry_while_the_order_may_still_be_working():
    sent, sender, settle, quote = book(("Submitted", 0.0))
    rec = run(sender, settle, quote)
    assert len(sent) == 1 and t.exit_code(rec) == 1 and "still working" in rec["stopped"]


def test_no_retry_after_a_rejection():
    sent, sender, _, quote = book()
    rec = run(sender, lambda trade: {"status": "Inactive", "filled": 0.0, "reason_kind": "rejected", "reason_text": "no"}, quote)
    assert len(sent) == 1 and t.exit_code(rec) == 1 and "rejected" in rec["stopped"]


def test_no_price_means_no_retry_never_a_guess():
    sent, sender, settle, quote = book(("Cancelled", 0.0), quotes=())
    rec = run(sender, settle, quote)
    assert len(sent) == 1 and t.exit_code(rec) == 1 and "no latest price" in rec["stopped"]


def test_a_refused_retry_keeps_the_record_of_the_first_order():
    sent, sender, settle, quote = book(("Cancelled", 0.04))

    def refusing(ib, contract, order, *, reason, close):
        if sent:
            raise RuntimeError("daily loss limit hit")
        return sender(ib, contract, order, reason=reason, close=close)

    rec = run(refusing, settle, quote)
    assert len(rec["attempts"]) == 1 and rec["unfilled_qty"] == 0.06 and "daily loss" in rec["stopped"]


def test_a_remainder_under_the_floor_is_not_chased():
    sent, sender, settle, quote = book(("Cancelled", 0.0999))
    rec = run(sender, settle, quote)
    assert len(sent) == 1 and rec["unfilled_qty"] == 0 and t.exit_code(rec) == 0


def test_a_sell_retries_below_the_latest_price():
    sent, sender, settle, quote = book(("Cancelled", 0.0), ("Filled", 0.1), quotes=(50_000.0,))
    run(sender, settle, quote, held=0.1, weight=0.0)
    assert (sent[1][0].action, sent[1][0].lmtPrice) == ("SELL", 49_750.0)


def logged(**over):
    return asdict(sig(**over))  # the real fields, so a made-up key cannot pass here and crash on the server


def line(**over):
    base = {"ts": "2026-11-24T01:20:00+00:00", "live": True, "signal": logged(),
            "plan": {"action": "HOLD", "qty": 0.0, "target_qty": 0.1, "held_qty": 0.1}, "sent": False}
    return {**base, **over}


def health(*records, now=NOW):
    import json
    return t.health("\n".join(json.dumps(r) for r in records) if records else None, now)


def test_a_fresh_healthy_run_has_no_problem_and_states_the_position():
    problems, status = health(line())
    assert problems == () and status == "X4 (live): signal on, held 0.1 BTC, target 0.1 BTC"


def test_after_a_filled_order_the_status_shows_the_new_position():
    _, status = health(line(plan={"action": "SELL", "qty": 0.1, "target_qty": 0.0, "held_qty": 0.1}, sent=True, filled_qty=0.1,
                            unfilled_qty=0.0, signal=logged(weight=0.0)))
    assert status == "X4 (live): signal off, held 0.0 BTC, target 0.0 BTC"


@pytest.mark.parametrize("records, word", [
    ((), "never logged"),
    ((line(), {"ts": "2026-11-24T01:25:00+00:00", "error": "boom"}), "boom"),
    ((line(ts="2026-11-22T01:20:00+00:00"),), "not run for 48 h"),
    ((line(sent=True, filled_qty=0.0, unfilled_qty=0.1, stopped="no latest price"),), "0.1 BTC not filled"),
])
def test_each_x4_failure_is_named(records, word):
    problems, _ = health(*records)
    assert len(problems) == 1 and word in problems[0]


def test_yesterdays_run_is_already_stale_when_the_report_reads_it():
    problems, _ = health(line(ts="2026-11-23T00:20:00+00:00"))  # 25 h before: today's run is missing
    assert len(problems) == 1 and "not run for 25 h" in problems[0]


def test_a_damaged_last_line_is_a_problem():
    problems, _ = t.health('{"ts": "2026-11-24T01:20', NOW)
    assert len(problems) == 1 and "unreadable" in problems[0]


# --- late prices: later runs the same day try again -------------------------------------------------------------

STALE = {"ts": "2026-11-24T01:25:00+00:00", "error": "RuntimeError('price data is stale: last completed day is x')"}


def evaluated(as_of, **over):
    return line(ts="2026-11-23T03:20:00+00:00", signal=logged(as_of=as_of), **over)


def test_waiting_for_tonights_price_is_not_a_problem_when_yesterday_was_evaluated():
    problems, status = health(evaluated("2026-11-22"), STALE)  # NOW is 11-24 UTC: 11-22 was yesterday evening's job
    assert problems == ()
    assert status == "X4 (live): signal on, held 0.1 BTC, target 0.1 BTC; waiting for a newer close (evaluated 2026-11-22)"


def test_a_whole_day_without_a_price_is_a_problem():
    problems, _ = health(evaluated("2026-11-21"), STALE)
    assert len(problems) == 1 and "stale" in problems[0] and "last day evaluated 2026-11-21" in problems[0]


def test_another_error_is_a_problem_even_after_a_good_day():
    problems, _ = health(evaluated("2026-11-22"), {"ts": STALE["ts"], "error": "ConnectionError('no gateway')"})
    assert len(problems) == 1 and "no gateway" in problems[0]


def test_yesterdays_unfilled_order_stays_visible_while_waiting():
    problems, _ = health(evaluated("2026-11-22", sent=True, filled_qty=0.0, unfilled_qty=0.1, stopped="no price"), STALE)
    assert len(problems) == 1 and "0.1 BTC not filled" in problems[0]


def test_never_evaluated_is_a_problem():
    problems, _ = health(STALE)
    assert len(problems) == 1 and "never" in problems[0]


def test_a_failure_between_the_good_run_and_the_late_price_is_not_hidden():
    refused = {"ts": "2026-11-23T08:20:00+00:00", "error": "OrderRefused('daily loss limit')"}
    problems, _ = health(evaluated("2026-11-22"), refused, STALE)
    assert len(problems) == 1 and "daily loss limit" in problems[0]


def test_a_later_good_run_clears_an_earlier_failure():
    refused = {"ts": "2026-11-23T01:20:00+00:00", "error": "OrderRefused('daily loss limit')"}
    assert health(refused, evaluated("2026-11-22"), STALE)[0] == ()


def test_waiting_does_not_excuse_a_cron_that_stopped():
    old = {**STALE, "ts": "2026-11-23T01:25:00+00:00"}
    problems, _ = health(evaluated("2026-11-22"), old)
    assert len(problems) == 1 and "not run for 24 h" in problems[0]
