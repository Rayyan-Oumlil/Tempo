import shutil, subprocess, sys, tempfile
from pathlib import Path

SRC = Path(__file__).resolve().parents[2]
WORK = Path(tempfile.mkdtemp(prefix="tempo-mutate-")) / "copy"
TESTS = ["tests/test_kill.py"]
F, K, O = "flatten.py", "kill.py", "orders.py"
MUTATIONS = {
    "crypto quantity truncated to a whole number": (F, 'qty = float(Decimal(str(abs(pos.position))).quantize(Decimal("1e-8"), ROUND_DOWN))', "qty = abs(int(pos.position))"),
    "crypto sent as a market order": (F, "order = _crypto_order(ib, contract, action, qty)", 'order = MarketOrder(action, qty, orderRef="tempo-flatten")'),
    "limit on the wrong side of the price": (F, 'through = 1 - CRYPTO_LIMIT_THROUGH if action == "SELL"', 'through = 1 + CRYPTO_LIMIT_THROUGH if action == "SELL"'),
    "crypto resting order instead of ioc": (F, 'tif="IOC", outsideRth=True', 'tif="DAY", outsideRth=True'),
    "no exchange set on the crypto contract": (F, 'contract.exchange = "PAXOS"', "pass"),
    "missing price guessed": (F, "if not bars or not bars[-1].close > 0:", "if False:"),
    "zero quantity sent": (O, "if not order.totalQuantity > 0:", "if False:"),
    "crypto waits for stock hours": (K, "        crypto_only = True\n", "        return checks\n"),
    "stocks sold while the market is closed": (K, "wait_seconds=wait_seconds, crypto_only=crypto_only)", "wait_seconds=wait_seconds)"),
}

def fresh():
    if WORK.exists():
        shutil.rmtree(WORK)
    WORK.mkdir(parents=True)
    shutil.copytree(SRC / "tempo", WORK / "tempo", ignore=shutil.ignore_patterns("__pycache__"))
    (WORK / "tests").mkdir()
    for t in [*TESTS, "tests/fakes.py", "tests/conftest.py"]:
        if (SRC / t).exists():
            shutil.copy(SRC / t, WORK / t)
    for extra in ("pytest.ini", "pyproject.toml", "conftest.py"):
        if (SRC / extra).exists():
            shutil.copy(SRC / extra, WORK / extra)

def run():
    r = subprocess.run([sys.executable, "-B", "-m", "pytest", *TESTS, "-q", "-p", "no:cacheprovider"],
                       cwd=WORK, capture_output=True, text=True)
    return r.stdout.strip().splitlines()[-1]

fresh(); print("unmutated copy:", run())
for name, (file, old, new) in MUTATIONS.items():
    fresh()
    f = WORK / "tempo" / file
    text = f.read_text(encoding="utf-8")
    if old not in text:
        print(f"{name:<42} -> NOT FOUND"); continue
    f.write_text(text.replace(old, new, 1), encoding="utf-8")
    print(f"{name:<42} -> {run()}")
