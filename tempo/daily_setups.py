"""Five daily-chart setups of the day-trader-skill repo, recorded as forward signals (evidence/daily_setups_forward.json).

Usage: python -m tempo.daily_setups      after the close (the late job runs it from 19:15 ET); needs Gateway, read-only.

For each S&P 500 stock that passes the liquidity filter: breakout_20d, bull_flag, reclaim_ma20, oversold and
oversold_bounce, from daily closes only. Each setup is its own ledger source, long only, at most CAP_PER_SOURCE a day
(highest dollar volume). Entry is scored by the ledger (next session 09:40 ET). Rebuilt from the repo's description; no
code from the repo runs here.
"""
from __future__ import annotations

import sys
from datetime import date, datetime
from typing import Mapping, Sequence
from zoneinfo import ZoneInfo

from tempo.daybars import day_bars, liquid, load_universe
from tempo.hours import is_trading_day
from tempo.ledger import Ledger, SignalRefused

SOURCES = {"breakout_20d": "setup_breakout_20d_v1", "bull_flag": "setup_bull_flag_v1",
           "reclaim_ma20": "setup_reclaim_ma20_v1", "oversold": "setup_oversold_v1",
           "oversold_bounce": "setup_oversold_bounce_v1"}
UNIVERSE = "evidence/universe_sp500_20261111.txt"
MIN_BARS = 30
RSI_N = 14
OVERSOLD = 30.0
CAP_PER_SOURCE = 10
ROUND_TRIP_COST = 0.002
ET = ZoneInfo("America/New_York")


def rsi(closes: Sequence[float], n: int = RSI_N) -> float | None:
    """Wilder's RSI: first averages are simple means of the first n changes, then (avg * (n - 1) + x) / n."""
    if len(closes) < n + 1:
        return None
    gains = [max(0.0, closes[i] - closes[i - 1]) for i in range(1, len(closes))]
    losses = [max(0.0, closes[i - 1] - closes[i]) for i in range(1, len(closes))]
    avg_gain, avg_loss = sum(gains[:n]) / n, sum(losses[:n]) / n
    for i in range(n, len(gains)):
        avg_gain = (avg_gain * (n - 1) + gains[i]) / n
        avg_loss = (avg_loss * (n - 1) + losses[i]) / n
    return 100 - 100 / (1 + avg_gain / avg_loss) if avg_loss else 100.0


def find_setups(closes: Sequence[float]) -> list[str]:
    """Daily closes, oldest first -> the setups the LAST close completes. Needs MIN_BARS closes."""
    if len(closes) < MIN_BARS:
        return []
    c = list(closes)
    last = c[-1]
    ma20 = sum(c[-20:]) / 20
    ma20_prev = sum(c[-21:-1]) / 20
    run = c[-6] / c[-16] - 1
    range5 = (max(c[-5:]) - min(c[-5:])) / last
    now, before = rsi(c), rsi(c[:-1])
    tags = []
    if last > max(c[-21:-1]):
        tags.append("breakout_20d")
    if run > 0.10 and range5 < 0.05:
        tags.append("bull_flag")
    if c[-2] < ma20_prev and last > ma20:
        tags.append("reclaim_ma20")
    if now is not None and now < OVERSOLD:
        tags.append("oversold")
    if before is not None and before < OVERSOLD and last > c[-2]:
        tags.append("oversold_bounce")
    return tags


def pick(hits: Sequence[Mapping]) -> list[dict]:
    """The day's CAP_PER_SOURCE highest dollar-volume matches of one setup; ties by symbol."""
    ranked = sorted(hits, key=lambda h: (-(h["close"] * h["volume"]), h["symbol"]))
    return [dict(h) for h in ranked[:CAP_PER_SOURCE]]


def record_signals(setup: str, hits: Sequence[Mapping], day: date, ledger: Ledger) -> list[dict]:
    recorded = []
    for h in hits:
        features = {"round_trip_cost": ROUND_TRIP_COST, "setup": setup}
        if h.get("rsi") is not None:
            features["rsi"] = round(h["rsi"], 1)
        try:
            recorded.append(ledger.record_signal(source=SOURCES[setup], symbol=h["symbol"], direction=1,
                                                 event_id=day.strftime("%Y%m%d"), price=h["close"], features=features))
        except SignalRefused:
            continue
    return recorded


def run(now: datetime, ib, ledger: Ledger, say=print) -> int:  # pragma: no cover - glue, exercised live
    from tempo.earnings_reaction import ready_to_record
    day = now.astimezone(ET).date()
    if not is_trading_day(day):
        say(f"daily setups: {day} is not a trading day; nothing to do")
        return 0
    if not ready_to_record(now, day):
        say("not recording: setup signals are only recorded on the signal day, after the close")
        return 0
    found: dict[str, list[dict]] = {setup: [] for setup in SOURCES}
    counts = {"symbols": 0, "no_bar": 0, "short_history": 0, "filtered": 0, "too_few_bars": 0}
    for symbol in load_universe(UNIVERSE):
        counts["symbols"] += 1
        bars = day_bars(ib, symbol, "3 M")
        if bars is None:
            counts["no_bar"] += 1
            continue
        m = liquid(bars, day.isoformat())
        if m["status"] != "ok":
            counts[m["status"]] += 1
            continue
        i = bars.dates.index(day.isoformat())
        closes = bars.close[:i + 1]
        if len(closes) < MIN_BARS:
            counts["too_few_bars"] += 1
            continue
        for setup in find_setups(closes):
            found[setup].append({"symbol": symbol, "close": closes[-1], "volume": bars.volume[i], "rsi": rsi(closes)})
    say(f"daily setups {day}: {counts}")
    for setup, hits in found.items():
        recorded = record_signals(setup, pick(hits), day, ledger)
        say(f"  {SOURCES[setup]}: {len(hits)} matches, {len(recorded)} recorded")
    return 0


def main() -> int:  # pragma: no cover - entry point
    from dotenv import load_dotenv

    from tempo.config import load_config
    from tempo.ibkr import connect

    load_dotenv()
    ib = connect(load_config())
    ib.RequestTimeout = 30
    try:
        return run(datetime.now(ET), ib, Ledger())
    finally:
        ib.disconnect()


if __name__ == "__main__":  # pragma: no cover
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    try:
        raise SystemExit(main())
    except Exception as err:  # noqa: BLE001 - fail loudly with a clear line, non-zero exit
        print(f"[FAIL] {type(err).__name__}: {err}", file=sys.stderr)
        raise SystemExit(1)
