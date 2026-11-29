import shutil, subprocess, sys, tempfile
from pathlib import Path

SRC = Path(__file__).resolve().parents[2]
WORK = Path(tempfile.mkdtemp(prefix="tempo-mutate-")) / "copy"
M = [
    # total order limits
    ("symbol cap ignores what is held", "orders", "resulting = abs(held + sign * (resting + order.totalQuantity)) * price", "resulting = abs(sign * (resting + order.totalQuantity)) * price"),
    ("symbol cap ignores resting orders", "orders", "resulting = abs(held + sign * (resting + order.totalQuantity)) * price", "resulting = abs(held + sign * order.totalQuantity) * price"),
    ("symbol cap dropped", "orders", "if resulting > cap:", "if False:"),
    ("gross cap dropped", "orders", "if gross > gross_cap:", "if False:"),
    ("gross nets longs against shorts", "orders", "sum(abs(p.position) * p.avgCost for p in others)", "sum(p.position * p.avgCost for p in others)"),
    ("foreign currency summed as USD", "orders", "if foreign:", "if False:"),
    ("unreadable book allowed", "orders", 'raise OrderRefused(f"positions or open orders unreadable ({exc}): refusing a new entry") from exc', "positions, resting = [], 0.0"),
    ("daily entry limit dropped", "orders", "if sent >= limits.max_entries_per_day:", "if False:"),
    ("exits counted as entries", "orders", 'r.get("kind") == "intent" and not r.get("exit")', 'r.get("kind") == "intent"'),
    ("old days counted today", "orders", "and datetime.fromtimestamp(r[\"ts\"], NEW_YORK).date() == today)", ")"),
    ("default limits skip the gross cap", "ibutil", "max_gross_pct=rules.max_gross_pct, ", ""),
    ("rules without total limits accepted", "risk", '"max_daily_loss_pct", "max_gross_pct", "max_entries_per_day")', '"max_daily_loss_pct")'),
    ("stale intent blocks every symbol", "orders", 'and r.get("symbol") in (None, contract.symbol)]', "]"),
    ("stale intent with no symbol ignored", "orders", 'r.get("symbol") in (None, contract.symbol)', 'r.get("symbol") == contract.symbol'),
    # unscored signals
    ("exit day itself counted late", "unscored", "due_date(s, h) < today", "due_date(s, h) <= today"),
    ("scored signals counted late", "unscored", '(s["signal_id"], h) not in scored and ', ""),
    ("entry day not skipped", "unscored", 'next_trading_day(date.fromisoformat(signal["date_et"]))', 'date.fromisoformat(signal["date_et"])'),
    ("late count hidden", "ledger", ' + " | " + summary(overdue(sigs, done, today, (h,)), reasons))', ")"),
    # X4 retries and health
    ("retry ignores a working order", "x4_trade", 'if outcome.get("status") not in FINISHED:', "if False:"),
    ("retry after a rejection", "x4_trade", 'elif outcome.get("reason_kind") or outcome.get("status") == "Inactive":', "elif False:"),
    ("unlimited retries", "x4_trade", "elif len(attempts) >= MAX_ATTEMPTS:", "elif False:"),
    ("retry sends the full size again", "x4_trade", "replace(plan, qty=remaining)", "plan"),
    ("unfilled run exits zero", "x4_trade", 'return 1 if record.get("unfilled_qty") else 0', "return 0"),
    ("stale X4 run passes", "x4_trade", "if age_h > STALE_AFTER_H else []", "if False else []"),
    # X4 late price
    ("late price always forgiven", "x4_trade", "if as_of is None or as_of < (now.date() - timedelta(days=2)).isoformat():", "if as_of is None:"),
    ("error before a late price passes", "x4_trade", 'if "error" in earlier:', "if False:"),
    ("whole missed day forgiven", "x4_trade", "timedelta(days=2)).isoformat()", "timedelta(days=3)).isoformat()"),
    ("failure before a late price hidden", "x4_trade", 'if STALE_PRICE not in record.get("error", ""):', 'if "error" not in record:'),
    # reconcile
    ("shorts compared as longs", "reconcile", 'e["direction"] * e["qty"]', 'e["qty"]'),
    ("position mismatch passes", "reconcile", "    if off:\n", "    if False:\n"),
    ("crypto compared with the stock journal", "reconcile", 'if p.contract.secType == "STK":', "if True:"),
    ("stale reconcile passes", "reconcile", 'if age_h > STALE_AFTER_H else []', "if False else []"),
    # daily report
    ("X4 problems dropped", "daily_report", "problems += list(f.x4_problems)", "pass"),
    ("reconcile problems dropped", "daily_report", "problems += list(f.reconcile_problems)", "pass"),
]
TESTS = ["tests/test_orders.py", "tests/test_unscored.py", "tests/test_x4_trade.py", "tests/test_reconcile.py",
         "tests/test_daily_report.py", "tests/test_risk.py"]


def fresh():
    if WORK.exists():
        shutil.rmtree(WORK)
    WORK.mkdir(parents=True)
    for d in ("tempo", "tests", "deploy", "tools"):
        shutil.copytree(SRC / d, WORK / d, ignore=shutil.ignore_patterns("__pycache__", "live"))
    for f in ("rules.json", "pytest.ini"):
        shutil.copy(SRC / f, WORK / f)


def run():
    r = subprocess.run([sys.executable, "-B", "-m", "pytest", *TESTS, "-q", "-p", "no:cacheprovider"], cwd=WORK,
                       capture_output=True, text=True)
    return r.stdout.strip().splitlines()[-1]


fresh()
print("unmutated copy:", run())
for name, module, old, new in M:
    fresh()
    target = WORK / "tempo" / f"{module}.py"
    text = target.read_text(encoding="utf-8")
    if old not in text:
        print(f"{name:<44} -> PATTERN NOT FOUND")
        continue
    target.write_text(text.replace(old, new, 1), encoding="utf-8")
    print(f"{name:<44} -> {run()}")
