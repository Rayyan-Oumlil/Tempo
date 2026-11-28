"""No rule may read the future: what it says about day t must be the same when every later day is deleted.

Each case builds its output from the first n days only; that must equal the first n rows of the output built from all days.
This does NOT catch same-day execution (trading at the close that produced the signal): the timing tests of each backtest do that.
"""

import ast
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from tempo import backtest, earnings_reaction, history_earnings, history_insider, history_news, history_reversal, history_shortvol
from tempo import history_trend as g, history_w as w, history_xc as x, history_y as y, history_z as z, meanrev, ml_panel, pairs, x4_signal
from tempo.daybars import DayBars
from tempo.history_core import Series

N = 600
DAYS = pd.bdate_range("2018-01-01", periods=N)
TEXT_DAYS = pd.Index([d.strftime("%Y-%m-%d") for d in DAYS])
SYMBOLS = ["SPY", "AGG", "GLD", "TLT", "XLE"]
CUTS = list(range(260, N + 1))  # every day: a one-day leak only shows on the last row of a shortened run
MONTH_END_CUTS = [i + 1 for i in g.month_end_positions(DAYS) if i >= 259]


def walk(seed: int, columns: list[str], vol: float = 0.02) -> pd.DataFrame:
    steps = np.random.default_rng(seed).normal(0.0002, vol, (N, len(columns)))
    return pd.DataFrame(100 * np.cumprod(1 + steps, axis=0), index=DAYS, columns=columns)


CLOSES = walk(1, SYMBOLS)
ONE = CLOSES["SPY"]
A, B = list(CLOSES["SPY"]), list(CLOSES["AGG"])
HIGHS = [c * (1 + u) for c, u in zip(A, np.random.default_rng(12).uniform(0, 0.02, N))]
LOWS = [c * (1 - u) for c, u in zip(A, np.random.default_rng(13).uniform(0, 0.02, N))]
CASH = pd.Series(0.0001, index=DAYS)
VIX, VIX3M = (pd.Series(np.random.default_rng(s).uniform(15, 25, N), index=DAYS) for s in (2, 3))
YIELD = walk(4, ["y"])["y"].drop(DAYS[5::37])
COSTS = np.full(len(SYMBOLS), 0.0005)


def prefix(series: pd.Series, n: int) -> pd.Series:
    return series[series.index <= DAYS[n - 1]]


def as_series(values: list) -> pd.Series:
    return pd.Series(values, dtype="float64")


CASES = {
    "xc.signal X1": lambda n: x.signal("X1_gld_sma200", CLOSES.iloc[:n]),
    "xc.signal X2": lambda n: x.signal("X2_btc_sma100", CLOSES.iloc[:n]),
    "xc.signal X3": lambda n: x.signal("X3_btc_eth_mom90", CLOSES.iloc[:n]),
    "xc.run": lambda n: x.run(x.signal("X2_btc_sma100", CLOSES.iloc[:n]), CLOSES.iloc[:n], CASH.iloc[:n], 0.001),
    "y.x4_weights": lambda n: y.x4_weights(ONE.iloc[:n]),
    "y.sma_signal": lambda n: y.sma_signal(CLOSES.iloc[:n], 100),
    "y.mom_signal": lambda n: y.mom_signal(CLOSES.iloc[:n], 90),
    "y.monthly_backtest y1": lambda n: y.monthly_backtest(y.y1_weights, CLOSES.iloc[:n], COSTS, CASH.iloc[:n]),
    "y.monthly_backtest equal": lambda n: y.monthly_backtest(y.equal_weights, CLOSES.iloc[:n], COSTS, CASH.iloc[:n]),
    **{f"trend.backtest {k}": (lambda n, k=k: g.backtest(k, CLOSES.iloc[:n], cash_daily=CASH.iloc[:n])) for k in (*g.NAMES, "SPY", "60_40")},
    "w.vix_weights": lambda n: w.vix_weights(prefix(VIX, n), prefix(VIX3M, n), DAYS[:n]),
    "w.gold_weights": lambda n: w.gold_weights(prefix(YIELD, n), DAYS[:n]),
    "meanrev.rsi2_signals": lambda n: as_series(meanrev.rsi2_signals(A[:n], trend=20, entry=30.0)),
    "meanrev.ibs_signals": lambda n: as_series(meanrev.ibs_signals(HIGHS[:n], LOWS[:n], A[:n])),
    "pairs.zscores": lambda n: as_series(pairs.zscores(A[:n], 20)),
    "pairs.pair_signals": lambda n: as_series(pairs.pair_signals(A[:n], B[:n], pairs.PairParams())),
    "backtest.sma_trend": lambda n: as_series(backtest.sma_trend(50)(A[:n])),
}


def first_leak(build, cuts: list[int] = CUTS, skip_last: int = 0) -> int | None:
    """The first cut at which deleting the later days changes an earlier output, or None."""
    full = build(N)
    for n in cuts:
        short, long = build(n), full.iloc[:n]
        if not short.iloc[: n - skip_last].equals(long.iloc[: n - skip_last]):
            return n
    return None


@pytest.mark.parametrize("name", CASES)
def test_the_case_is_not_empty(name):
    """A rule that never fires on the test data would pass the check whatever it read."""
    assert np.nan_to_num(np.asarray(CASES[name](N), dtype=float)[260:]).std() > 0


@pytest.mark.parametrize("name", CASES)
def test_deleting_later_days_changes_nothing_earlier(name):
    assert first_leak(CASES[name]) is None


@pytest.mark.parametrize("leaky", [
    lambda c: (c.shift(-1) > c).astype(float),                       # tomorrow's close
    lambda c: (c > c.mean()).astype(float),                          # mean of the whole history
    lambda c: (c > c.rolling(5, center=True).mean()).astype(float),  # window centred on the day
], ids=["next day", "full sample", "centred window"])
def test_the_check_catches_a_rule_that_reads_the_future(leaky):
    assert first_leak(lambda n: leaky(CLOSES.iloc[:n])) is not None


def test_weights_at_a_row_ignore_every_later_row():
    for n in CUTS:
        for kind in (*g.NAMES, "SPY", "60_40"):
            assert g.weights_at(kind, CLOSES.iloc[:n], n - 1).equals(g.weights_at(kind, CLOSES, n - 1)), (kind, n)
        for rule in (y.y1_weights, y.equal_weights):
            assert rule(CLOSES.iloc[:n], n - 1).equals(rule(CLOSES, n - 1)), (rule.__name__, n)


def test_the_live_x4_signal_equals_the_backtest_weight_of_that_day():
    full = y.x4_weights(ONE).iloc[:, 0]
    for n in CUTS:
        assert x4_signal.compute_signal(ONE.iloc[:n]).target_weight == full.iloc[n - 1], n


MONTH_END_CASES = {
    "w.sector_weights": lambda n: w.sector_weights(CLOSES.iloc[:n]),
    "z.turn_of_month_days": lambda n: z.turn_of_month_days(DAYS[:n]),
    "z.turn_of_month_run": lambda n: z.turn_of_month_run(ONE.iloc[:n], CASH.iloc[:n], 0.0005),
}


@pytest.mark.parametrize("name", MONTH_END_CASES)
def test_month_end_rules_are_clean_when_the_data_ends_on_a_month_end(name):
    assert first_leak(MONTH_END_CASES[name], MONTH_END_CUTS) is None
    assert first_leak(MONTH_END_CASES[name], skip_last=1) is None


@pytest.mark.parametrize("name", MONTH_END_CASES)
def test_known_limit_month_end_rules_misread_the_last_row_of_an_unfinished_month(name):
    """They take the last row of the data for a month end. History results end on a real month end; live use would need a calendar."""
    assert first_leak(MONTH_END_CASES[name]) is not None


def test_insider_features_ignore_later_days_and_later_filings():
    rng = np.random.default_rng(5)
    buys = pd.DataFrame({"filed": [TEXT_DAYS[i] for i in rng.integers(0, N, 200)], "symbol": "ACME",
                         "value": rng.uniform(1e4, 1e6, 200), "od": rng.integers(0, 2, 200)})
    cal = pd.DataFrame({"open": walk(6, ["o"])["o"].to_numpy(), "close": ONE.to_numpy()}, index=TEXT_DAYS)
    bars = pd.DataFrame({"open": walk(7, ["o"])["o"].to_numpy(), "close": CLOSES["GLD"].to_numpy(),
                         "volume": walk(8, ["v"])["v"].to_numpy() * 1e4}, index=TEXT_DAYS)
    known = [*ml_panel.FEATURES, "close", "adv", "nhist"]  # the other columns are labels and look forward on purpose

    def build(n):
        filed = buys[buys["filed"] <= TEXT_DAYS[n - 1]]
        return ml_panel.symbol_frame(bars.iloc[:n], cal.iloc[:n], filed, "ACME")[known]

    assert first_leak(build) is None


def test_insider_history_signals_use_only_filings_already_public():
    rng = np.random.default_rng(9)
    calendar = list(TEXT_DAYS)
    buys = []
    for i in range(1500):
        filed = date.fromisoformat(calendar[0]) + timedelta(days=int(rng.integers(0, 800)))
        owner = str(int(rng.integers(0, 40)))
        buys.append({"accession": str(i), "filing_date": filed.isoformat(), "trade_date": (filed - timedelta(days=int(rng.integers(0, 4)))).isoformat(),
                     "issuer_cik": "1", "symbol": f"S{int(rng.integers(0, 25))}", "owners": [owner], "officer_director": [owner],
                     "shares": 10000.0, "price": 10.0, "value": 100000.0})
    index = {"years": list(range(2014, 2021)), "owners": {}}
    full = history_insider.signals(buys, index, calendar, calendar[0])
    assert all(len(v) > 50 for v in full.values())
    for n in CUTS:
        public = [b for b in buys if b["filing_date"] <= calendar[n - 2]]  # the last entry day is decided the session before
        short = history_insider.signals(public, index, calendar[:n], calendar[0])
        assert short == {k: [s for s in v if s[0] <= calendar[n - 1]] for k, v in full.items()}, n


# ---- stock-picking rules: bars held as lists ----------------------------------------------------------------------------------

STOCK_DAYS = 200
SESSIONS = list(TEXT_DAYS[:STOCK_DAYS])
EVENT_CUTS = list(range(80, STOCK_DAYS + 1))


def stock_columns(seed: int) -> tuple[list[float], list[float], list[float]]:
    rng = np.random.default_rng(seed)
    close = list(100 * np.cumprod(1 + rng.normal(0, 0.04, STOCK_DAYS)))
    return [c * 1.001 for c in close], close, list(rng.uniform(1e6, 3e6, STOCK_DAYS))


STOCKS = {f"S{i:02d}": stock_columns(100 + i) for i in range(50)}
MARKET = stock_columns(99)


def series(columns, n: int) -> Series:
    return Series(SESSIONS[:n], *(c[:n] for c in columns))


def ohlc(columns, n: int) -> history_shortvol.Ohlc:
    return history_shortvol.Ohlc(SESSIONS[:n], *(c[:n] for c in columns))


def test_weekly_reversal_trades_are_unchanged_by_later_days(monkeypatch):
    monkeypatch.setattr(history_reversal, "trade_excess", lambda *_: 0.0)  # the outcome looks forward and would hide the latest picks

    def build(n):
        return history_reversal.reversal_trades({s: series(c, n) for s, c in STOCKS.items()}, series(MARKET, n), SESSIONS[0], SESSIONS[-1])[0]

    full = build(STOCK_DAYS)
    for n in EVENT_CUTS:
        short = build(n)
        assert short and short == full[: len(short)], n


def test_short_volume_picks_are_unchanged_by_later_days():
    rng = np.random.default_rng(11)
    stocks = {f"T{i:03d}": stock_columns(200 + i) for i in range(130)}  # the rule needs 100 scorable names
    finra = {d: {s: (float(rng.uniform(1e5, 9e5)), 1e6) for s in stocks} for d in SESSIONS}
    membership = [(SESSIONS[0], frozenset(list(stocks)[:115])), (SESSIONS[120], frozenset(stocks))]

    def build(n):
        bars = {s: ohlc(c, n) for s, c in stocks.items()}
        rows, _ = history_shortvol.simulate(SESSIONS[:n], lambda d: finra[d] if d <= SESSIONS[n - 1] else None,
                                            [m for m in membership if m[0] <= SESSIONS[n - 1]], bars.get, ohlc(MARKET, n),
                                            SESSIONS[0], SESSIONS[-1])
        return [(r["day"], r["symbol"], r["direction"], r["z"]) for r in rows]  # "drift" is the outcome and looks forward on purpose

    full = build(STOCK_DAYS)
    for n in EVENT_CUTS[::9]:  # ten fresh picks a day, so any cut shows a leak; every day would take a minute
        short = build(n)
        assert short and short == full[: len(short)], n


def test_news_move_days_and_earnings_reactions_are_unchanged_by_later_days():
    columns = STOCKS["S00"]
    full = history_news.moves(series(columns, STOCK_DAYS), series(MARKET, STOCK_DAYS))
    assert len(full) > 20
    for n in EVENT_CUTS:
        assert history_news.moves(series(columns, n), series(MARKET, n)) == [m for m in full if m[0] <= SESSIONS[n - 1]], n
        day = SESSIONS[n - 1]
        now = earnings_reaction.measure(*(DayBars(SESSIONS[:n], c[1][:n], c[2][:n]) for c in (columns, MARKET)), day)
        later = earnings_reaction.measure(*(DayBars(SESSIONS, c[1], c[2]) for c in (columns, MARKET)), day)
        assert now["status"] == "ok" and now == later, n


def test_an_event_is_assigned_to_the_same_session_whatever_the_calendar_holds_after_it():
    stamps = [datetime(2018, 3, 1, tzinfo=timezone.utc) + timedelta(hours=7 * i) for i in range(400)]
    for assign in (history_earnings.signal_day, history_news.session_of):
        for stamp in stamps:
            full = assign(stamp, SESSIONS)
            for n in (45, 90, 135):
                assert assign(stamp, SESSIONS[:n]) in (full, None), (assign.__name__, stamp, n)
                assert assign(stamp, SESSIONS[:n]) == full or full is None or full >= SESSIONS[n - 1], (assign.__name__, stamp, n)


COVERED = {
    "history_earnings.signal_day", "history_insider.signals", "history_trend.weights_at", "history_w.gold_weights", "history_w.sector_weights", "history_w.vix_weights",
    "history_xc.signal", "history_y.equal_weights", "history_y.mom_signal", "history_y.sma_signal", "history_y.x4_weights",
    "history_y.y1_weights", "meanrev.ibs_signals", "meanrev.rsi2_signals", "ml_panel.insider_features", "pairs.pair_signals",
}


def test_every_research_rule_is_in_this_file():
    """A new function named like a rule in a research module fails here until it gets a case above and is listed."""
    root = Path(x.__file__).parent
    modules = [*root.glob("history_*.py"), root / "meanrev.py", root / "pairs.py", root / "ml_panel.py"]
    found = {f"{p.stem}.{node.name}" for p in modules for node in ast.parse(p.read_text(encoding="utf-8")).body
             if isinstance(node, ast.FunctionDef) and re.search(r"signals?($|_)|weights($|_)|features($|_)", node.name)}
    assert found == COVERED
