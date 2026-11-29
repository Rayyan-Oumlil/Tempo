"""Daily X4 BTC trader for the PAPER account. Dry run unless X4_LIVE=1 is set in the environment.

Usage: python -m tempo.x4_trade        (cron, once a day, after the 00:00 UTC daily close)

Safety, in order:
  * X4_LIVE must be exactly "1" to send an order. Anything else logs what it WOULD do and sends nothing.
  * X4_SLEEVE_USD (the size of the BTC sleeve) must be set explicitly; there is no default.
  * every order goes through tempo.orders.place: paper-only account check, kill-switch mode, position cap, daily-loss
    limit, duplicate guard and the order journal all apply. A refusal is logged and the job exits non-zero.
  * stale or missing price data stops the job (no silent fallback).
Execution rules that are NOT part of the frozen X4 backtest (and so are stated here): a marketable limit order 0.5% through
the last close with tif IOC, trades smaller than max(2% of the sleeve, 10 USD) are skipped, and the order is sent right
after the daily close instead of one day later. What an IOC order did not fill is sent again, 0.5% through the latest
1-minute price, at most MAX_ATTEMPTS orders in total, and only after the broker says the previous one is finished and
was not rejected. A run that leaves more than the floor unfilled exits non-zero.
Cron tries four times a day because the price source can be hours late. Each run plans from the position the broker
holds, so a day already acted on is a HOLD and a partial fill is topped up.
"""

from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

from tempo.x4_signal import X4Signal, compute_signal, describe, fetch_closes

LIVE_ENV, SLEEVE_ENV = "X4_LIVE", "X4_SLEEVE_USD"
CLIENT_ID_OFFSET = 40  # never share a client id with the other Tempo jobs
LIMIT_THROUGH = 0.005
MIN_TRADE_FRAC, MIN_TRADE_USD = 0.02, 10.0
QTY_DECIMALS = 8
MAX_ATTEMPTS = 3
FINISHED = frozenset({"Filled", "Cancelled", "ApiCancelled", "Inactive"})
STALE_PRICE = "price data is stale"
STALE_AFTER_H = 12.0  # read by the daily report about an hour after the run; yesterday's run must not pass as today's
LOG_FILE = Path(__file__).resolve().parent.parent / "logs" / "x4.jsonl"


@dataclass(frozen=True)
class Plan:
    action: str  # BUY, SELL or HOLD
    qty: float
    target_qty: float
    held_qty: float
    note: str


def plan_trade(sig: X4Signal, held_qty: float, sleeve_usd: float) -> Plan:
    if sleeve_usd <= 0:
        raise ValueError("sleeve must be positive")
    target = round(sig.target_weight * sleeve_usd / sig.close, QTY_DECIMALS)
    diff = round(target - held_qty, QTY_DECIMALS)
    floor = floor_usd(sleeve_usd)
    if target == 0 and held_qty > 0:
        if held_qty * sig.close >= MIN_TRADE_USD:
            return Plan("SELL", round(held_qty, QTY_DECIMALS), target, held_qty, "signal off: exit")
        return Plan("HOLD", 0.0, target, held_qty, "signal off, holding only dust")
    if abs(diff) * sig.close < floor:
        return Plan("HOLD", 0.0, target, held_qty, f"difference {abs(diff) * sig.close:,.0f} USD is under the {floor:,.0f} USD floor")
    return Plan("BUY" if diff > 0 else "SELL", abs(diff), target, held_qty, "resize to target")


def limit_price(action: str, close: float, tick: float = 0.25) -> float:
    raw = close * (1 + LIMIT_THROUGH) if action == "BUY" else close * (1 - LIMIT_THROUGH)
    return round(round(raw / tick) * tick, 2)


def build_order(plan: Plan, close: float, tick: float = 0.25):  # type: ignore[no-untyped-def]
    from ib_async import Order

    return Order(action=plan.action, orderType="LMT", totalQuantity=plan.qty, lmtPrice=limit_price(plan.action, close, tick),
                 tif="IOC", outsideRth=True, orderRef="tempo-x4")


def require_fresh(sig: X4Signal, now: datetime) -> None:
    expected = (now.astimezone(timezone.utc).date() - timedelta(days=1)).isoformat()
    if sig.as_of != expected:
        raise RuntimeError(f"{STALE_PRICE}: last completed day is {sig.as_of}, expected {expected}. Refusing to trade.")


def parse_env(env: dict[str, str]) -> tuple[bool, float | None]:
    live = env.get(LIVE_ENV, "") == "1"
    raw = env.get(SLEEVE_ENV, "").strip()
    sleeve = float(raw) if raw else None
    if live and sleeve is None:
        raise RuntimeError(f"{LIVE_ENV}=1 but {SLEEVE_ENV} is not set: refusing to guess the size of the BTC sleeve.")
    return live, sleeve


def log_line(record: dict, path: Path = LOG_FILE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, default=str) + "\n")


def floor_usd(sleeve_usd: float) -> float:
    return max(MIN_TRADE_FRAC * sleeve_usd, MIN_TRADE_USD)


def _fill(ib, contract, plan: Plan, close: float, tick: float, floor_qty: float, sender, settle, quote) -> dict:  # type: ignore[no-untyped-def]
    """Send the plan's order, then send again what did not fill. Returns the fields to add to the run's record."""
    attempts: list[dict] = []
    remaining, price, stopped, order_id = plan.qty, close, "", None
    while True:
        order = build_order(replace(plan, qty=remaining), price, tick)
        try:
            trade = sender(ib, contract, order, reason="x4 daily", close=price)
        except Exception as exc:  # noqa: BLE001 - a refused retry must not lose the record of what already traded
            if not attempts:
                raise
            stopped = f"retry not sent: {exc}"
            break
        order_id = order_id if attempts else getattr(getattr(trade, "order", None), "orderId", None)
        outcome = settle(trade) if settle else None
        attempts.append({"limit": order.lmtPrice, "ref_price": price, "qty": remaining, "outcome": outcome})
        if outcome is None:
            stopped = "outcome not checked"
            break
        remaining = round(remaining - float(outcome.get("filled") or 0.0), QTY_DECIMALS)
        if remaining < floor_qty:
            break
        if outcome.get("status") not in FINISHED:
            stopped = f"order still working ({outcome.get('status')}): not sending another on top of it"
        elif outcome.get("reason_kind") or outcome.get("status") == "Inactive":
            stopped = f"order rejected: {outcome.get('reason_text') or outcome.get('status')}"
        elif len(attempts) >= MAX_ATTEMPTS:
            stopped = f"not filled after {MAX_ATTEMPTS} orders"
        else:
            latest = quote() if quote else None
            if latest and latest > 0:
                price = latest
                continue
            stopped = "no latest price: not retrying on a guess"
        break
    unfilled = remaining if remaining >= floor_qty else 0.0
    return {"sent": True, "order_id": order_id, "attempts": attempts, "filled_qty": round(plan.qty - remaining, QTY_DECIMALS),
            "unfilled_qty": unfilled, **({"stopped": stopped} if stopped else {})}


def exit_code(record: dict) -> int:
    return 1 if record.get("unfilled_qty") else 0


def _before_late_price(lines: list[str]) -> dict:
    """The newest record that is not a stale-price refusal: the last evaluation, or a different error after it."""
    for line in reversed(lines):
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if STALE_PRICE not in record.get("error", ""):
            return record
    return {}


def health(log_text: str | None, now: datetime) -> tuple[tuple[str, ...], str]:
    """(problems, one status line) from the text of logs/x4.jsonl. The position is what the broker held when X4 last
    evaluated, plus what that run filled. Yahoo can publish a close hours late and the later cron runs try again, so a
    stale-price refusal is no problem while the day before has been evaluated."""
    lines = [ln for ln in (log_text or "").splitlines() if ln.strip()]
    if not lines:
        return ("X4 has never logged a run (logs/x4.jsonl)",), ""
    try:
        last = json.loads(lines[-1])
        age_h = (now - datetime.fromisoformat(last["ts"])).total_seconds() / 3600
    except (ValueError, KeyError, TypeError):
        return ("X4: the last line of logs/x4.jsonl is unreadable",), ""
    problems = [f"X4 has not run for {age_h:.0f} h"] if age_h > STALE_AFTER_H else []
    waiting = ""
    if "error" in last:
        earlier = _before_late_price(lines)  # a different error is its own "earlier" record
        if "error" in earlier:
            return (f"X4 failed: {earlier['error'][:160]}",), ""
        as_of = earlier.get("signal", {}).get("as_of")
        if as_of is None or as_of < (now.date() - timedelta(days=2)).isoformat():
            return (f"X4 last run failed: {last['error'][:160]} (last day evaluated {as_of or 'never'})",), ""
        last, waiting = earlier, f"; waiting for a newer close (evaluated {as_of})"
    if "plan" not in last:
        return tuple(problems), "X4: signal only (no sleeve configured)" + waiting
    plan = last["plan"]
    if last.get("unfilled_qty"):
        problems.append(f"X4 order incomplete: {last['unfilled_qty']} BTC not filled ({last.get('stopped', 'no reason logged')})")
    sign = 1 if plan["action"] == "BUY" else -1
    held = round(plan["held_qty"] + sign * last.get("filled_qty", 0.0), QTY_DECIMALS)
    status = (f"X4 ({'live' if last['live'] else 'dry run'}): signal {'on' if last['signal']['signal_on'] else 'off'}, "
              f"held {held} BTC, target {plan['target_qty']} BTC{waiting}")
    return tuple(problems), status


def run_once(ib, contract, sig: X4Signal, sleeve_usd: float, live: bool, sender, now: datetime, tick: float = 0.25,  # type: ignore[no-untyped-def]
             *, settle=None, quote=None) -> dict:
    held = sum(p.position for p in ib.positions() if p.contract.conId == contract.conId)
    plan = plan_trade(sig, held, sleeve_usd)
    record: dict = {"ts": now.isoformat(), "live": live, "signal": asdict(sig), "plan": asdict(plan), "sleeve_usd": sleeve_usd, "sent": False}
    if plan.action != "HOLD" and live:
        record.update(_fill(ib, contract, plan, sig.close, tick, floor_usd(sleeve_usd) / sig.close, sender, settle, quote))
    return record


def main() -> int:  # pragma: no cover - needs the Gateway
    from dotenv import load_dotenv
    from ib_async import Crypto

    from tempo.account import equity_usd
    from tempo.config import load_config
    from tempo.ibkr import connect
    from tempo.ibutil import default_journal, default_limits
    from tempo.orders import place, record_outcome

    load_dotenv()
    now = datetime.now(timezone.utc)
    live, sleeve = parse_env(dict(os.environ))
    sig = compute_signal(fetch_closes())
    require_fresh(sig, now)
    print(describe(sig, sleeve))
    if sleeve is None:
        print("X4_SLEEVE_USD not set: signal only, no connection to the broker.")
        log_line({"ts": now.isoformat(), "live": False, "signal": asdict(sig), "note": "no sleeve configured"})
        return 0
    cfg = load_config()
    cfg = replace(cfg, client_id=cfg.client_id + CLIENT_ID_OFFSET, readonly=not live)
    ib = connect(cfg)
    try:
        contract = ib.qualifyContracts(Crypto("BTC", "PAXOS", "USD"))[0]
        tick = ib.reqContractDetails(contract)[0].minTick
        journal, limits = default_journal(), default_limits()

        def sender(ib_, contract_, order, *, reason, close):  # type: ignore[no-untyped-def]
            return place(ib_, contract_, order, reason=reason, journal=journal, limits=limits, equity_usd=equity_usd(ib_), ref_price=close, now=now)

        def settle(trade):  # type: ignore[no-untyped-def]
            ib.sleep(limits.duplicate_window_s + 1)  # an IOC is done by then, and a retry is not taken for a duplicate
            outcome = record_outcome(journal, trade)
            print(f"outcome: {outcome}")
            return outcome

        record = run_once(ib, contract, sig, sleeve, live, sender, now, tick, settle=settle,
                          quote=lambda: latest_price(ib, contract))
        print(f"{'LIVE' if live else 'DRY RUN'}: {record['plan']['action']} {record['plan']['qty']} BTC ({record['plan']['note']})")
        log_line(record)
    finally:
        ib.disconnect()
    if exit_code(record):
        print(f"[FAIL] {record['unfilled_qty']} BTC not filled: {record.get('stopped', '')}", file=sys.stderr)
    return exit_code(record)


def latest_price(ib, contract) -> float | None:  # type: ignore[no-untyped-def]
    """Close of the latest 1-minute Paxos bar, or None."""
    bars = ib.reqHistoricalData(contract, "", "1 D", "1 min", "AGGTRADES", useRTH=False, formatDate=1)
    return bars[-1].close if bars and bars[-1].close > 0 else None


if __name__ == "__main__":  # pragma: no cover
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    try:
        raise SystemExit(main())
    except Exception as exc:  # noqa: BLE001 - a failed run must be loud and logged
        log_line({"ts": datetime.now(timezone.utc).isoformat(), "error": repr(exc)})
        print(f"[FAIL] {exc}", file=sys.stderr)
        raise SystemExit(1)
