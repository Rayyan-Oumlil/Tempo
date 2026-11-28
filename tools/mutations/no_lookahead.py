"""Plants a future read in the real research code; tests/test_no_lookahead.py must fail for every one."""
import shutil, subprocess, sys, tempfile
from pathlib import Path

SRC = Path(__file__).resolve().parents[2]
WORK = Path(tempfile.mkdtemp(prefix="tempo-mutate-")) / "copy"
MUTATIONS = {
    "xc: sma of the full history": ("history_xc", "closes.rolling(200).mean()", "closes.mean()"),
    "xc: momentum looks forward": ("history_xc", "closes.shift(90)", "closes.shift(-90)"),
    "x4: centred average": ("history_y", "close.rolling(X4_SMA).mean()", "close.rolling(X4_SMA, center=True).mean()"),
    "x4: vol known early": ("history_y", ".std() * math.sqrt(365)).to_numpy()", ".std().shift(-5) * math.sqrt(365)).to_numpy()"),
    "y: momentum looks forward": ("history_y", "closes.shift(n) - 1", "closes.shift(-n) - 1"),
    "y1: whole history used": ("history_y", "c = closes.iloc[: i + 1]\n    avail", "c = closes\n    avail"),
    "trend: whole history used": ("history_trend", "c = closes.iloc[: i + 1]", "c = closes"),
    "trend: vol window runs past day": ("history_trend", "closes.iloc[i - VOL_WINDOW : i + 1]", "closes.iloc[i - VOL_WINDOW : i + 40]"),
    "w: tomorrow's VIX3M": ("history_w", "vix3m.reindex(index))", "vix3m.reindex(index).shift(-1))"),
    "w: next month's sector return": ("history_w", "month_end.shift(1) / month_end.shift(12)", "month_end.shift(-1) / month_end.shift(12)"),
    "w: gold looks forward": ("history_w", "y.shift(GOLD_LOOKBACK)", "y.shift(-GOLD_LOOKBACK)"),
    "z: month turn seen early": ("history_z", "| (pos_from_end == 0)", "| (pos_from_end == 0) | (s.shift(-5).dt.month != s.dt.month)"),
    "rsi2: tomorrow's close": ("meanrev", "close > slow[t] and", "closes[min(t + 1, len(closes) - 1)] > slow[t] and"),
    "ibs: tomorrow's bar": ("meanrev", "for value in ibs(highs, lows, closes):", "for value in ibs(highs, lows, closes)[1:] + [None]:"),
    "pairs: window runs past day": ("pairs", "spread[t + 1 - window:t + 1]", "spread[t + 1 - window:t + 2]"),
    "sma_trend: window runs past day": ("backtest", "closes[t + 1 - window:t + 1]", "closes[t + 1 - window:t + 2]"),
    "insider features: filing seen early": ("ml_panel", 'pos = index.searchsorted(sub["filed"].to_numpy())', 'pos = index.searchsorted(sub["filed"].to_numpy()) - 3'),
    "panel: forward return as feature": ("ml_panel", "c / c.shift(n) - 1", "c.shift(-n) / c - 1"),
    "insider signals: next day's filings": ("history_insider", "asof, entry = calendar[k], calendar[k + 1]", "asof, entry = calendar[k + 1], calendar[k + 1]"),
    "reversal: ranked on next week": ("history_reversal", "r5(bars, spy, t)", "r5(bars, spy, calendar[min(spy.pos[t] + 5, len(calendar) - 1)])"),
    "short volume: next day's file": ("history_shortvol", "today = finra(day)\n", "today = finra(calendar[min(calendar.index(day) + 1, len(calendar) - 1)])\n"),
    "news: window reaches ahead": ("history_news", "abs(excess) >= threshold and", "abs(excess) >= threshold and stock.close[min(i + 5, len(stock.close) - 1)] > stock.close[i] and"),
    "reaction: tomorrow's close": ("earnings_reaction", '"reaction": raw - bench,', '"reaction": raw - bench + stock.close[min(i + 1, len(stock.close) - 1)] / stock.close[i] - 1,'),
}


def fresh():
    if WORK.exists():
        shutil.rmtree(WORK)
    WORK.mkdir(parents=True)
    shutil.copytree(SRC / "tempo", WORK / "tempo", ignore=shutil.ignore_patterns("__pycache__"))
    (WORK / "tests").mkdir()
    shutil.copy(SRC / "tests" / "test_no_lookahead.py", WORK / "tests" / "test_no_lookahead.py")


def run():
    r = subprocess.run([sys.executable, "-B", "-m", "pytest", "tests/test_no_lookahead.py", "-q", "-p", "no:cacheprovider"],
                       cwd=WORK, capture_output=True, text=True)
    return r.stdout.strip().splitlines()[-1]


fresh(); print("unmutated copy:", run())
for name, (module, old, new) in MUTATIONS.items():
    fresh()
    f = WORK / "tempo" / f"{module}.py"
    text = f.read_text(encoding="utf-8")
    if old not in text:
        print(f"{name:<42} -> NOT FOUND"); continue
    f.write_text(text.replace(old, new, 1), encoding="utf-8")
    print(f"{name:<42} -> {run()}")
