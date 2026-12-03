"""Opening-range breakout, scored the same day (evidence/orb_forward.json).

Usage: python -m tempo.orb [YYYY-MM-DD]   after the close (needs Gateway, read-only): replays the day's 5-minute bars
       python -m tempo.orb report         the running result, one number per day
       python -m tempo.orb universe       freezes the 100 most liquid S&P 500 names (run once, then commit the file)

The rule is the published one from the day-trader-skill repo, rebuilt here (no third-party code runs): the range is
the first 15 minutes, the trigger is the first 5-minute bar to CLOSE above the range high, the stop is the range
midpoint and the target is one R. Entry is the OPEN of the bar after the trigger (a price a person could get), flat at
the open of the last five minutes. Every decision uses only bars that had already closed, so replaying after the close
cannot look ahead. Recorded in ledger/orb.jsonl; it never sends an order.
"""
from __future__ import annotations

import statistics
import sys
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any, Mapping
from zoneinfo import ZoneInfo

from tempo.hours import is_trading_day, session_close
from tempo.overnight import t_statistic

SOURCE = "orb_v1"
ORB_FILE = Path(__file__).resolve().parents[1] / "ledger" / "orb.jsonl"
SP500 = "evidence/universe_sp500_20261111.txt"
UNIVERSE = "evidence/orb_universe_20261202.txt"
UNIVERSE_SIZE = 100
RANGE_SLOTS = ("09:30", "09:35", "09:40")
FIRST_TRIGGER = "09:45"
LAST_TRIGGER = "10:55"          # a bar starting at 10:55 closes at 11:00: the last trigger accepted
ROUND_TRIP_COST = 0.001         # 10 bps, registered
MIN_DAYS = 30
MIN_DAYS_PASS = 60
PASS_MEAN = 0.001
PASS_T = 2.8
ET = ZoneInfo("America/New_York")


@dataclass(frozen=True)
class Bar:
    hhmm: str
    o: float
    h: float
    l: float
    c: float


@dataclass(frozen=True)
class Skip:
    reason: str


@dataclass(frozen=True)
class Trade:
    trigger_hhmm: str
    entry_hhmm: str
    exit_hhmm: str
    entry: float
    stop: float
    target: float
    exit: float
    reason: str          # target | stop | close
    range_high: float
    range_low: float

    @property
    def gross_return(self) -> float:
        return self.exit / self.entry - 1

    @property
    def net_return(self) -> float:
        return self.gross_return - ROUND_TRIP_COST

    @property
    def r_multiple(self) -> float:
        return (self.exit - self.entry) / (self.entry - self.stop)


def _minutes(hhmm: str) -> int:
    return int(hhmm[:2]) * 60 + int(hhmm[3:])


def _hhmm(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def slots(first: str, last: str) -> list[str]:
    """Every 5-minute bar start from `first` to `last` inclusive."""
    return [_hhmm(m) for m in range(_minutes(first), _minutes(last) + 1, 5)]


def exit_hhmm(close_hhmm: str) -> str:
    """Start of the last 5-minute bar of the session: the flat-by-the-close exit."""
    return _hhmm(_minutes(close_hhmm) - 5)


def find_trade(bars: Mapping[str, Bar], close_hhmm: str) -> Trade | Skip:
    """One day of 5-minute bars (keyed by start time, New York) -> the breakout trade, or why there is none."""
    if any(s not in bars for s in RANGE_SLOTS):
        return Skip("range_incomplete")
    high = max(bars[s].h for s in RANGE_SLOTS)
    low = min(bars[s].l for s in RANGE_SLOTS)
    stop = (high + low) / 2
    last = exit_hhmm(close_hhmm)
    trigger = None
    for s in slots(FIRST_TRIGGER, min(LAST_TRIGGER, last)):
        if s not in bars:
            return Skip("missing_bar")
        if bars[s].c > high:
            trigger = s
            break
    if trigger is None:
        return Skip("no_breakout")
    entry_slot = _hhmm(_minutes(trigger) + 5)
    if entry_slot not in bars:
        return Skip("missing_bar")
    entry = bars[entry_slot].o
    if entry <= stop:
        return Skip("entry_beyond_stop")
    target = entry + (entry - stop)
    for s in slots(entry_slot, last):
        if s not in bars:
            return Skip("missing_bar")
    for s in slots(entry_slot, _hhmm(_minutes(last) - 5)):
        b = bars[s]
        if b.l <= stop:   # stop first when one bar touches both: the cautious reading
            return Trade(trigger, entry_slot, s, entry, stop, target, stop, "stop", high, low)
        if b.h >= target:
            return Trade(trigger, entry_slot, s, entry, stop, target, target, "target", high, low)
    return Trade(trigger, entry_slot, last, entry, stop, target, bars[last].o, "close", high, low)


def spy_return(trade: Trade, spy_opens: Mapping[str, float]) -> float | None:
    """SPY's move between the open of the trade's entry bar and the open of its exit bar."""
    a, b = spy_opens.get(trade.entry_hhmm), spy_opens.get(trade.exit_hhmm)
    return None if a is None or b is None else b / a - 1


def summarize(rows: list[dict]) -> dict:
    """One number per day (the mean net excess of that day's trades), because a day's breakouts move together."""
    by_day: dict[str, list[float]] = {}
    for r in rows:
        by_day.setdefault(r["date"], []).append(r["net_excess"])
    daily = {d: statistics.fmean(v) for d, v in sorted(by_day.items())}
    values = list(daily.values())
    out: dict[str, Any] = {"days": len(values), "trades": len(rows),
           "mean_daily_net_excess": statistics.fmean(values) if values else 0.0,
           "mean_r": statistics.fmean(r["r_multiple"] for r in rows) if rows else 0.0,
           "hit_rate": sum(r["net_excess"] > 0 for r in rows) / len(rows) if rows else 0.0,
           "t": None, "verdict": "NOT ENOUGH DAYS"}
    if len(values) >= MIN_DAYS:
        out["t"] = t_statistic(values)
        half = len(values) // 2
        both = statistics.fmean(values[:half]) > 0 and statistics.fmean(values[half:]) > 0
        out["verdict"] = ("PASS" if len(values) >= MIN_DAYS_PASS and out["mean_daily_net_excess"] > PASS_MEAN
                          and out["t"] > PASS_T and out["hit_rate"] > 0.5 and both else "NO PASS YET")
    return out


# ---------------------------------------------------------------- glue: IBKR and the journal (exercised live)

def _day_bars(ib, symbol: str, day: date) -> dict[str, Bar]:  # pragma: no cover - IBKR
    from ib_async import Stock
    contract = Stock(symbol, "SMART", "USD")
    if not ib.qualifyContracts(contract):
        return {}
    raw = ib.reqHistoricalData(contract, "", "2 D", "5 mins", "TRADES", useRTH=True, formatDate=1)
    out: dict[str, Bar] = {}
    for b in raw or []:
        stamp = b.date if isinstance(b.date, datetime) else datetime.strptime(str(b.date)[:19], "%Y-%m-%d %H:%M:%S")
        stamp = stamp.astimezone(ET) if stamp.tzinfo else stamp
        if stamp.date() == day:
            out[stamp.strftime("%H:%M")] = Bar(stamp.strftime("%H:%M"), float(b.open), float(b.high), float(b.low), float(b.close))
    return out


def run(day: date, ib, journal, say=print) -> int:  # pragma: no cover - glue, exercised live
    from tempo.daybars import load_universe
    if not is_trading_day(day):
        say(f"orb: {day} is not a trading day; nothing to do")
        return 0
    close = session_close(day).strftime("%H:%M")
    now = datetime.now(ET)
    if day == now.date() and now.strftime("%H:%M") < _hhmm(_minutes(close) + 10):
        say("orb: the session is not over yet; replay only after the close, never mid-day")
        return 0
    done = {r["symbol"] for r in journal.records() if r["kind"] == "orb_trade" and r["date"] == day.isoformat()}
    spy = {k: b.o for k, b in _day_bars(ib, "SPY", day).items()}
    if not spy:
        say("[FAIL] no SPY bars for the day")
        return 1
    counts: dict[str, int] = {}
    recorded = 0
    for symbol in load_universe(UNIVERSE):
        if symbol in done:
            continue
        bars = _day_bars(ib, symbol, day)
        result = find_trade(bars, close) if bars else Skip("no_bars")
        if isinstance(result, Skip):
            counts[result.reason] = counts.get(result.reason, 0) + 1
            continue
        market = spy_return(result, spy)
        if market is None:
            counts["no_spy_bar"] = counts.get("no_spy_bar", 0) + 1
            continue
        journal.append("orb_trade", source=SOURCE, symbol=symbol, date=day.isoformat(), trigger=result.trigger_hhmm,
                       entry_hhmm=result.entry_hhmm, exit_hhmm=result.exit_hhmm, entry=result.entry, stop=result.stop,
                       target=result.target, exit=result.exit, reason=result.reason, range_high=result.range_high,
                       range_low=result.range_low, net_return=result.net_return, r_multiple=result.r_multiple,
                       net_excess=result.net_return - market)
        recorded += 1
    say(f"orb {day}: {recorded} trades recorded; skipped {counts}")
    return 0


def report(journal, say=print) -> int:  # pragma: no cover - printing
    rows = [r for r in journal.records() if r["kind"] == "orb_trade"]
    s = summarize(rows)
    t = "n/a" if s["t"] is None else f"{s['t']:+.2f}"
    say(f"{SOURCE}: {s['trades']} trades on {s['days']} days (need {MIN_DAYS} before any reading, {MIN_DAYS_PASS} to pass)")
    say(f"  mean daily net excess {s['mean_daily_net_excess']:+.3%}, mean R {s['mean_r']:+.2f}, hit rate {s['hit_rate']:.0%}, t {t}")
    say(f"  verdict: {s['verdict']}")
    by_reason: dict[str, int] = {}
    for r in rows:
        by_reason[r["reason"]] = by_reason.get(r["reason"], 0) + 1
    say(f"  exits: {by_reason}")
    return 0


def build_universe(ib, say=print) -> int:  # pragma: no cover - IBKR, run once
    from tempo.daybars import day_bars, liquid, load_universe
    ranked = []
    for symbol in load_universe(SP500):
        bars = day_bars(ib, symbol, "2 M")
        m = liquid(bars, bars.dates[-1]) if bars and bars.dates else {"status": "no_bar"}
        if m["status"] == "ok":
            ranked.append((m["adv20"], symbol))
    top = [s for _, s in sorted(ranked, reverse=True)[:UNIVERSE_SIZE]]
    (Path(__file__).resolve().parents[1] / UNIVERSE).write_text("\n".join(sorted(top)) + "\n", encoding="utf-8")
    say(f"orb universe: {len(top)} symbols of {len(ranked)} liquid; written to {UNIVERSE}")
    return 0


def main(argv: list[str]) -> int:  # pragma: no cover - entry point
    from dotenv import load_dotenv

    from tempo.config import load_config
    from tempo.ibkr import connect
    from tempo.journal import Journal

    load_dotenv()
    journal = Journal(ORB_FILE)
    if argv and argv[0] == "report":
        return report(journal)
    ib = connect(load_config())
    ib.RequestTimeout = 60
    try:
        if argv and argv[0] == "universe":
            return build_universe(ib)
        day = date.fromisoformat(argv[0]) if argv else datetime.now(ET).date()
        return run(day, ib, journal)
    finally:
        ib.disconnect()


if __name__ == "__main__":  # pragma: no cover
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    try:
        raise SystemExit(main(sys.argv[1:]))
    except Exception as err:  # noqa: BLE001 - fail loudly with a clear line, non-zero exit
        print(f"[FAIL] {type(err).__name__}: {err}", file=sys.stderr)
        raise SystemExit(1)
