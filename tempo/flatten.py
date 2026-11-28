"""Flatten: close open positions (longs are sold, shorts bought back) and report the fills.

Usage: IBKR_READONLY=0 python -m tempo.flatten [SYMBOL]      (default: all positions)

Stocks: market orders, regular trading hours only (the overnight venue rejects them, see docs/ibkr-gotchas.md).
Crypto (Paxos) trades around the clock: a limit order with tif IOC, 1% through the latest price, for the exact
fractional quantity. If it does not fill it is reported, not retried.
Resting orders for a symbol are cancelled first, so a leftover stop cannot fire after the position is closed and
open a new one. Paper accounts only (tempo.orders.place refuses anything else).
"""
from __future__ import annotations

import copy
import sys
from datetime import datetime
from decimal import ROUND_DOWN, Decimal
from pathlib import Path

from dotenv import load_dotenv
from ib_async import LimitOrder, MarketOrder

from tempo.config import load_config
from tempo.health import Check
from tempo.ibkr import connect
from tempo.ibutil import default_journal, default_limits, wait_until
from tempo.journal import Journal
from tempo.orders import Limits, OrderRefused, place, record_outcome
from tempo.state import STATE_FILE

WAIT_SECONDS = 30.0
SETTLE_SECONDS = 10.0
CRYPTO_LIMIT_THROUGH = 0.01  # how far past the latest price the emergency limit may fill


def is_crypto(contract) -> bool:
    return contract.secType == "CRYPTO"


def _open_positions(ib, symbol, crypto_only=False):
    return [p for p in ib.positions() if p.position and (symbol is None or p.contract.symbol == symbol)
            and (not crypto_only or is_crypto(p.contract))]


def cancel_symbol_orders(ib, symbol: str, timeout: float = SETTLE_SECONDS) -> tuple[int, int]:
    """Cancel every resting order for a symbol (all bracket legs together, never one).

    Returns (how many cancels were sent, how many orders are STILL resting afterwards). A non-zero second number
    means a cancel was not confirmed in time.
    """
    def resting():
        return [t for t in ib.reqAllOpenOrders() if t.contract.symbol == symbol]

    targets = resting()
    for t in targets:
        ib.cancelOrder(t.order)
    wait_until(ib, lambda: not resting(), timeout)
    return len(targets), len(resting())


def _crypto_order(ib, contract, action: str, qty: float):
    """An IOC limit priced from the latest trade. Refuses rather than guess a price."""
    bars = ib.reqHistoricalData(contract, "", "1 D", "1 min", "AGGTRADES", useRTH=False, formatDate=1)
    if not bars or not bars[-1].close > 0:
        raise OrderRefused(f"no price for {contract.symbol}: close it by hand in IBKR")
    tick = ib.reqContractDetails(contract)[0].minTick
    through = 1 - CRYPTO_LIMIT_THROUGH if action == "SELL" else 1 + CRYPTO_LIMIT_THROUGH
    price = round(round(bars[-1].close * through / tick) * tick, 8)
    return LimitOrder(action, qty, price, tif="IOC", outsideRth=True, orderRef="tempo-flatten")


def _close_one(ib, pos, *, journal, limits, state_path, now, wait_seconds) -> Check:
    contract = pos.contract
    symbol = contract.symbol
    cancelled, still_resting = cancel_symbol_orders(ib, symbol)
    action = "SELL" if pos.position > 0 else "BUY"
    if still_resting:
        # Selling now could double up with an exit that is still live and flip the account the other way.
        return Check(f"{action} {symbol}", False,
                     f"cancel not confirmed: {still_resting} order(s) still resting; NOT selling. "
                     "Check Gateway, then run flatten again")
    if is_crypto(contract):
        contract = copy.copy(contract)
        contract.exchange = "PAXOS"  # a position's contract arrives without an exchange
    ib.qualifyContracts(contract)
    try:
        if is_crypto(contract):  # fractional: round DOWN, never sell more than is held
            qty = float(Decimal(str(abs(pos.position))).quantize(Decimal("1e-8"), ROUND_DOWN))
            order = _crypto_order(ib, contract, action, qty)
        else:
            qty = abs(int(pos.position))
            order = MarketOrder(action, qty, orderRef="tempo-flatten")
        trade = place(ib, contract, order, reason="flatten", journal=journal, limits=limits,
                      state_path=state_path, now=now)
    except OrderRefused as exc:
        return Check(f"{action} {symbol}", False, f"refused: {exc}")
    done = wait_until(ib, trade.isDone, wait_seconds)
    if not done:
        ib.cancelOrder(trade.order)
        wait_until(ib, trade.isDone, SETTLE_SECONDS)
    record_outcome(journal, trade)
    status = trade.orderStatus
    filled = status.status == "Filled"
    note = f", cancelled {cancelled} resting order(s) first" if cancelled else ""
    return Check(f"{action} {symbol}", filled,
                 f"{qty} @ {status.avgFillPrice} (avg cost {pos.avgCost:.2f}) status={status.status}{note}")


def flatten_positions(ib, *, journal: Journal, limits: Limits, state_path: Path = STATE_FILE,
                      symbol: str | None = None, now: datetime | None = None,
                      wait_seconds: float = WAIT_SECONDS, crypto_only: bool = False) -> list[Check]:
    """Close positions once each, wait for the position feed to settle, then confirm flat.

    There is deliberately no retry: a lagging position feed plus a retry is how a flatten becomes a new short.
    If something is still open the result says so and you decide.
    """
    todo = _open_positions(ib, symbol, crypto_only)
    if not todo:
        return [Check("positions", True, "nothing to close")]
    checks = [_close_one(ib, pos, journal=journal, limits=limits, state_path=state_path, now=now,
                         wait_seconds=wait_seconds) for pos in todo]
    wait_until(ib, lambda: not _open_positions(ib, symbol, crypto_only), SETTLE_SECONDS)
    left = _open_positions(ib, symbol, crypto_only)
    nothing = "no crypto positions left" if crypto_only else "no positions left"
    checks.append(Check("flat", not left, nothing if not left else
                        "still open: " + ", ".join(f"{p.contract.symbol} {p.position:+g}" for p in left)))
    return checks


def main(symbol: str | None) -> int:
    load_dotenv()
    cfg = load_config()
    if cfg.readonly:
        raise RuntimeError("Flatten needs IBKR_READONLY=0 (and Read-Only API unticked in Gateway)")
    ib = connect(cfg)
    ib.RequestTimeout = 15
    try:
        checks = flatten_positions(ib, journal=default_journal(), limits=default_limits(), symbol=symbol)
    finally:
        ib.disconnect()
    for c in checks:
        print(f"[{'OK' if c.ok else 'FAIL'}] {c.name:<12} {c.detail}", flush=True)
    return 0 if all(c.ok for c in checks) else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main(sys.argv[1].upper() if len(sys.argv) > 1 else None))
    except (ConnectionError, RuntimeError, ValueError) as err:
        print(f"[FAIL] {err}", file=sys.stderr)
        raise SystemExit(1)
