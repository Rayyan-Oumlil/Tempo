"""Reconcile the journal with the broker: find out what happened to orders whose outcome was never recorded.

Usage: python -m tempo.reconcile [--accept-missing]      (read-only; cron, every day 20:45 ET)

For every unresolved intent (matched by its unique orderRef):
  * seen in today's executions  -> resolved as Filled (a partial fill counts as filled: money moved)
  * seen among open orders      -> resolved as "working" (it is alive; cancel it yourself if unwanted)
  * not found anywhere          -> stays unresolved and blocks new entries on that symbol. It may have been cancelled, rejected,
                                   or filled on an earlier day (executions only cover today). Check by hand, then
                                   run with --accept-missing to clear it.
If the broker cannot be read, nothing is resolved.

It then compares the stock positions the paper journal says are open (net per symbol: opposite signals cancel out)
with the broker's, and saves the outcome in logs/reconcile.json for the daily report. A mismatch is reported only;
nothing is traded or edited. Crypto is left to the X4 check.

It also journals each execution of our orders once (kind `fill`, keyed by execId), including fills of orders
that were already resolved, such as a bracket stop or take-profit that fires later. Commission is not recorded:
IBKR reports it as 0.0 at first and fills it in later.

Verified live 2026-11-02 from a fresh client id: a working order, a filled order and a cancelled order, all
matched (or flagged) by orderRef. reqCompletedOrders returns an EMPTY orderRef, so cancelled orders cannot be
matched automatically and need --accept-missing.
"""
from __future__ import annotations

import json
import sys
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv

from tempo.config import load_config
from tempo.health import Check
from tempo.ibkr import connect
from tempo.ibutil import default_journal
from tempo.journal import Journal

RESULT_FILE = Path(__file__).resolve().parents[1] / "logs" / "reconcile.json"
CLIENT_ID_OFFSET = 50  # never share a client id with the other Tempo jobs
STALE_AFTER_H = 12.0   # the daily report reads this about an hour after the run
QTY_TOLERANCE = 1e-6


def check_positions(ib, state: dict[str, dict]) -> Check:
    """Stock positions according to the paper journal (tempo.paper_run.load_state) against the broker's."""
    expected: dict[str, float] = {}
    for e in state.values():
        if e.get("status") == "entered":
            expected[e["symbol"]] = expected.get(e["symbol"], 0.0) + e["direction"] * e["qty"]
    try:
        positions = list(ib.positions())
    except Exception as exc:  # noqa: BLE001 - unreadable is a failure, not a match
        return Check("positions", False, f"could not read the broker ({exc!r})")
    held: dict[str, float] = {}
    for p in positions:
        if p.contract.secType == "STK":
            held[p.contract.symbol] = held.get(p.contract.symbol, 0.0) + p.position
    off = [f"{s} journal {expected.get(s, 0.0):g} broker {held.get(s, 0.0):g}"
           for s in sorted(expected.keys() | held.keys()) if abs(expected.get(s, 0.0) - held.get(s, 0.0)) > QTY_TOLERANCE]
    if off:
        return Check("positions", False, "; ".join(off))
    matched = sum(1 for q in held.values() if q)
    return Check("positions", True, f"{matched} symbol{'' if matched == 1 else 's'} match the journal")


def save_result(path: Path, checks: list[Check], now: datetime) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    failed = [{"name": c.name, "detail": c.detail} for c in checks if not c.ok]
    path.write_text(json.dumps({"ts": now.isoformat(), "failed": failed}) + "\n", encoding="utf-8")


def health(text: str | None, now: datetime) -> tuple[str, ...]:
    """Problems for the daily report, from the text of logs/reconcile.json."""
    if text is None:
        return ("reconcile has never saved a result (logs/reconcile.json)",)
    try:
        result = json.loads(text)
        age_h = (now - datetime.fromisoformat(result["ts"])).total_seconds() / 3600
        failed = [f"reconcile {c['name']}: {c['detail'][:200]}" for c in result["failed"]]
    except (ValueError, KeyError, TypeError):
        return ("reconcile: logs/reconcile.json is unreadable",)
    stale = [f"reconcile has not run for {age_h:.0f} h"] if age_h > STALE_AFTER_H else []
    return tuple(stale + failed)


def reconcile(ib, journal: Journal, *, resolve_missing: bool = False) -> list[Check]:
    refs = {r["ref"] for r in journal.records() if r.get("kind") == "intent"}
    if not refs:
        return [Check("journal", True, "no unresolved orders")]
    pending = journal.unresolved()
    try:
        working = {t.order.orderRef for t in ib.reqAllOpenOrders()}
        executions = list(ib.reqExecutions())
    except Exception as exc:  # noqa: BLE001 - any failure to read the broker means we cannot decide
        return [Check("journal", False, f"{len(pending)} unresolved; could not read the broker ({exc!r})")]
    shares: dict[str, float] = {}
    for f in executions:
        shares[f.execution.orderRef] = shares.get(f.execution.orderRef, 0.0) + f.execution.shares

    checks = []
    for intent in pending:
        ref = intent["ref"]
        label = f"{intent.get('action')} {intent.get('qty')} {intent.get('symbol')} ({ref})"
        if shares.get(ref, 0) > 0:
            journal.append("resolution", ref=ref, status="Filled", filled=shares[ref])
            checks.append(Check("resolved", True, f"{label}: filled {shares[ref]:g}"))
        elif ref in working:
            journal.append("resolution", ref=ref, status="working")
            checks.append(Check("resolved", True, f"{label}: still working at the broker"))
        elif resolve_missing:
            journal.append("resolution", ref=ref, status="accepted_missing")
            checks.append(Check("resolved", True, f"{label}: not found, accepted as not filled"))
        else:
            checks.append(Check("unresolved", False, f"{label}: not found at the broker; verify, then --accept-missing"))
    new_fills = _record_new_fills(journal, executions, refs)
    if new_fills:
        checks.append(Check("fills", True, f"{new_fills} new fill(s) recorded in the journal"))
    return checks or [Check("journal", True, "no unresolved orders")]


def _record_new_fills(journal: Journal, executions, refs: set[str]) -> int:
    """Journal every broker execution of one of our orders exactly once (keyed by exec_id)."""
    seen = {r["exec_id"] for r in journal.records() if r.get("kind") == "fill"}
    added = 0
    for f in executions:
        e = f.execution
        if e.orderRef in refs and e.execId not in seen:
            journal.append("fill", ref=e.orderRef, exec_id=e.execId, shares=e.shares, price=e.price, side=e.side)
            seen.add(e.execId)
            added += 1
    return added


def main(accept_missing: bool) -> int:
    from tempo.paper_run import PAPER_FILE, load_state

    load_dotenv()
    cfg = load_config()
    ib = connect(replace(cfg, client_id=cfg.client_id + CLIENT_ID_OFFSET, readonly=True))
    ib.RequestTimeout = 15
    try:
        checks = reconcile(ib, default_journal(), resolve_missing=accept_missing)
        checks = [*checks, check_positions(ib, load_state(Journal(PAPER_FILE)))]
    finally:
        ib.disconnect()
    save_result(RESULT_FILE, checks, datetime.now(timezone.utc))
    for c in checks:
        print(f"[{'OK' if c.ok else 'FAIL'}] {c.name:<11} {c.detail}")
    return 0 if all(c.ok for c in checks) else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main("--accept-missing" in sys.argv[1:]))
    except Exception as err:  # noqa: BLE001 - a failed run must reach the daily report
        save_result(RESULT_FILE, [Check("run", False, repr(err))], datetime.now(timezone.utc))
        print(f"[FAIL] {err}", file=sys.stderr)
        raise SystemExit(1)
