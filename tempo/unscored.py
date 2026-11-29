"""Signals that should have a score by now and do not, and why.

A delisted, halted or bar-less stock stays unscored forever. Dropped silently, it biases every result, so the count is
printed next to each result and the reason ledger_score met (exec_score.why_unscored) is kept beside the ledger.
Nothing here changes a score.
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from tempo.hours import add_trading_days, next_trading_day

REASONS_NAME = "unscored.json"
NOT_RECORDED = "reason not recorded"


def due_date(signal: dict, horizon: int) -> date:
    """The exit day of this signal at this horizon: day 1 is the first trading day after the signal's date."""
    return add_trading_days(next_trading_day(date.fromisoformat(signal["date_et"])), horizon - 1)


def overdue(signals: list[dict], scored: set[tuple[str, int]], today: date,
            horizons: tuple[int, ...]) -> list[tuple[dict, int]]:
    """(signal, horizon) pairs whose exit day is strictly past and that have no score."""
    return [(s, h) for s in signals for h in horizons
            if (s["signal_id"], h) not in scored and due_date(s, h) < today]


def save_reasons(path: Path, reasons: dict[tuple[str, int], str]) -> None:
    rows = [{"signal_id": s, "horizon": h, "reason": why} for (s, h), why in sorted(reasons.items())]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(rows, indent=1) + "\n", encoding="utf-8")


def load_reasons(path: Path) -> dict[tuple[str, int], str]:
    try:
        return {(r["signal_id"], r["horizon"]): r["reason"] for r in json.loads(path.read_text(encoding="utf-8"))}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def summary(late: list[tuple[dict, int]], reasons: dict[tuple[str, int], str]) -> str:
    """'due but unscored: 3 (no daily bars 2, reason not recorded 1)', or ': 0'."""
    counts: dict[str, int] = {}
    for s, h in late:
        why = reasons.get((s["signal_id"], h), NOT_RECORDED)
        counts[why] = counts.get(why, 0) + 1
    detail = ", ".join(f"{why} {n}" for why, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])))
    return f"due but unscored: {len(late)}" + (f" ({detail})" if late else "")


def by_source(signals: list[dict], scores: list[dict], today: date, reasons: dict[tuple[str, int], str],
              horizons: tuple[int, ...]) -> list[str]:
    """One line for each source and horizon that has late signals."""
    done = {(r["signal_id"], r["horizon"]) for r in scores}
    out = []
    for source in sorted({s["source"] for s in signals}):
        mine = [s for s in signals if s["source"] == source]
        for h in horizons:
            late = overdue(mine, done, today, (h,))
            if late:
                out.append(f"{source} {h}-day: {summary(late, reasons)}")
    return out
