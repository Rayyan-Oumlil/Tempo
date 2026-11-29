# Audit of ml4t and pysystemtrade against Tempo (2026-11-28)

Reading only. No cloned code was run, no new backtest, nothing touched on the server, no Tempo code changed by this audit.
Numbers about Tempo come from reproductions against fake brokers, read-only scripts on the forward-test ledger, and after-the-fact diagnostics that change no verdict.

## 1. Bugs and gaps to fix (no new trial needed)

| # | Problem | Evidence | Fix | Effort |
|---|---------|----------|-----|--------|
| 1 | **The emergency stop cannot sell BTC.** `flatten` turns 0.1612 BTC into quantity 0 (`int()`), sends a DAY market order for 0, and the order door accepts it. `kill` outside stock hours leaves BTC held, although crypto trades 24/7. | Reproduced | Fractional quantity for crypto, an order type crypto accepts (IOC limit), ignore stock hours for crypto, refuse quantity 0 | Small |
| 2 | **Short-borrow data is lost for most signals.** Evening jobs record signals at 16:35 and 18:00 ET; the borrow file is downloaded by the 19:15 job. So the "untradeable short" filter (marked done as A3) cannot fire for those sources. | Ledger: every signal logged at 16h or 18h has `borrow_known=False`; 19h runs have it. Shorts missing it: analyst_actions 34, earnings_reaction 27, news_drift 69, no_news_fade 13, weekly_reversal 30. `short_volume` never logs borrow at all (120 shorts). | Download the borrow file as the first evening step. Add borrow logging to `short_volume`. Past days can be recovered only if the server kept the daily files (not checked); using them changes what counts, so that is your decision. | Small |
| 3 | **Signals that cannot be scored vanish silently.** A delisted, halted, acquired or bar-less stock stays "waiting" forever and no report counts it. | 17 of 747 due 1-day signals (2.3%); insider_cluster 9 of 87 (10%). The reason is not recorded, so the direction of the bias is unknown. | Record why, print the unscored count per source next to every result | Small |
| 4 | **X4 can stop without anyone knowing.** No `x4_trade` line in `deploy/crontab`; the daily report and watchdog never look at it; an error only writes `logs/x4.jsonl`. | Code and crontab read. Server crontab not checked. | Add the cron line to the repo; add an X4 freshness and position check to the daily report | Small |
| 5 | **X4 order may not fill, with no retry.** The limit is yesterday's close plus or minus 0.5%, sent 20 to 80 minutes after that close; a non-fill still exits 0. | History: one hour after the close the limit was out of reach on 6.3% of buy days and 10.2% of sell days | Price from a live quote, or retry; exit non-zero on non-fill | Small |
| 6 | **Reconcile never runs by itself,** and one unresolved order blocks every new entry, X4 buys included. It only sees today's executions. No expected-versus-broker position check. | Reproduced; no `reconcile` line in crontab | Schedule it daily; compare journal positions with broker positions; block only the affected symbol | Medium |
| 7 | **No total limit.** The position cap applies to one order at a time. | Reproduced: three 90% entries accepted (270k on 100k equity) | Cumulative position, gross and orders-per-day limits in `orders.py`; later a per-strategy off or reduce-only switch | Medium |

Exits are never refused by any limit (checked), so an X4 sell cannot be blocked by them.

**Status, later on 2026-11-28:** 1 and 2 are fixed in the code and tested against fake brokers. The crypto close has not been tried on the paper account, and whether IBKR returns the 1-minute price it asks for is unverified. If it does not, the position is left open and the output says so. 3 to 7 are open.

**Status, third update on 2026-11-28:** 3 to 7 are fixed in the code and tested against fake brokers, not yet on the server or the paper account.

| # | What was built | What it does not cover |
|---|----------------|------------------------|
| 3 | `ledger_score` saves why each signal waits (`ledger/unscored.json`); `tempo.ledger` and `tempo.sequential` print the due-but-unscored count and reasons | The size of the bias is still unknown |
| 4 | X4 cron line in `deploy/crontab`; the daily report checks the last X4 run (fresh, no error, nothing left unfilled) | With emails off, a problem is only in the logs |
| 5 | Up to 3 IOC orders for what is left, each 0.5% through the latest 1-minute price; non-zero exit if more than the floor stays unfilled | A new execution behaviour, outside the frozen backtest like the rest of the execution rules |
| 6 | Daily `reconcile` job; journal stock positions compared with the broker (report only); an unresolved order now blocks only its own symbol | Loosens the old block-everything rule. Crypto positions are not compared |
| 7 | Resulting position per symbol under `max_position_pct`; all positions under `max_gross_pct` 100; at most `max_entries_per_day` 60 entry orders per New York day (the busiest day so far had 29) | Other symbols count at average cost, not market value, and their resting orders are not counted. A non-USD position blocks entries. The per-strategy off switch is not built |

**Found when the server was checked the same day:**

- **8. Exits never run on early-close days.** The exit jobs start at 15:46 ET, the market closes at 13:00 and `exits_allowed` is then false. On 2026-11-27 eight positions due that day stayed open; they are due again on the next trading day. Next early close: 2026-12-24. Fixed in `deploy/crontab` the same day with exit runs at 12:46, 12:50 and 12:55, and the three lines were added to the server.
- Opposite signals on one symbol net to zero at the broker while the journal tracks both. The exit code never closes more than is held, so no wrong order results, but those fills are lost to the slippage report.
- The server crontab had an `x4_trade` line that `deploy/crontab` lacked, so item 4's "no cron line" applied to the repository only. The repository now has the line.

Smaller items:

- Backups are verified but never leave the server. Copy them somewhere private (not this public repo).
- A sudden jump in account equity is not questioned. pysystemtrade stops updating capital after a 10% jump until a person confirms.
- The X4 sleeve is a fixed dollar amount, so it neither shrinks after losses nor compounds. The backtest compounds. Decide which you want.
- X4 recomputes its whole history from Yahoo every day. Store each day's decision and compare the close with IBKR's.
- With its 2% resize floor the live X4 trader sends about 79 orders a year; the frozen timing implies about 23. Performance is similar.
- Confirm that IBKR offers crypto where you live before any real money (unverified).

## 2. What to expect from what you run today

**Forward tests (2 to 4 weeks, too early for a verdict):** no source shows a positive edge. `short_volume` leans negative. Do not read the t-values printed by `tempo.ledger`; they treat same-day trades as independent. `tempo.sequential` is the right view.

**X4 (2015 to 2025, after-the-fact):**

| Measure | Value |
|---------|-------|
| Sharpe, X4 vs buy and hold | 1.38 vs 1.10; the difference has a 95% range of -0.16 to 0.73 |
| Max drawdown seen | -39% (buy and hold -83%) |
| Plausible bad case (bootstrap, 5th percentile) | -61%; chance of worse than -45% about 40% |
| Worst day | -17.7% |
| Longest time under water | 756 days |
| Since 2023, rolling 12 months | median +42%, negative 12% of the time, worst -20% |

In its favour: randomly shifted copies of its signal beat it only 1.8% of the time (4.5% on 2022 onward). That test says nothing about having picked Bitcoin with hindsight.

## 3. New ideas

Every strategy test is a new trial past your counter of 20, so it needs your explicit yes. Large builds need a design you approve first.

| Rank | Idea | Why it is worth it | Against it | Cost |
|------|------|--------------------|------------|------|
| 1 | **Futures trend + carry, the textbook system from pysystemtrade**, rules and weights exactly as published, tested on data after the book (September 2015) up to March 2024, then paper only | The most complete, long-practised method in either repo: continuous forecasts, volatility sizing, diversification across asset classes, buffering. A different return source from everything you have. | ml4t's weekly carry test on CME futures was weak (holdout Sharpe 0.32). One contract of one market needs tens of thousands of dollars, so a real account needs several hundred thousand. GPL: reimplement, never copy. Data licence unclear: do not commit it. | 1 trial, medium build |
| 2 | **Test gate upgrade:** placebo with shifted signals, exposure-matched or equal-weight benchmark, block bootstrap, by default | Two of your studies have a placebo; X4-type price rules do not. It protects every later result. | None beyond build time | No trial |
| 3 | **Live-code replay test:** feed history through the live X4 and paper-runner code and compare with the backtest | Replaying `plan_trade` already showed 3.5 times more orders than the backtest timing. ml4t gates deployment on this. | Build time | No trial |
| 4 | **10-K and 10-Q text-change signal** ("Lazy Prices"), logged forward with no orders | Free EDGAR data, no model cost, reuses your SEC pipeline | An independent large-cap replication was weak; slow to judge | 1 trial |
| 5 | **Blended volatility for X4 sizing** (recent volatility mixed with long-run, as Carver's live config does), logged as a shadow weight beside X4 | Steadier sizing, fewer trades | Likely small gain; the frozen rule must not change | 1 trial if judged |
| 6 | **Several trend speeds instead of one 100-day average** for BTC | Less dependent on one number | Likely small gain | 1 trial |
| 7 | **One status file per day** you open when you want (notifications stay off) | Makes items 3 to 6 of section 1 visible without emails | None | Small |
| 8 | CFTC positioning collection; BTC futures basis monitor | Cheap history for later questions | No test planned; the basis trade is not attractive now by news reports | Small |
| 9 | If a language-model signal is revived: score probabilities (Brier), allow "no answer", test only after the training cutoff | Otherwise the model may already know the outcome | Only relevant if revived | n/a |

Already in Tempo, so not new: option volatility data collection and its report, champion/challenger, event-trade measurement (SPAC floor, odd-lot, CEF tenders, spin-offs).

**Not recommended:** crypto funding carry (not available to you at IBKR), stop-loss or trailing overlays added on top (ml4t's default is none), intraday strategies, a large machine-learning model set (ml4t's own holdouts: 5 of 9 case studies stayed positive, most with ranges including zero), reopening failed tests without saying so.

## 4. Dated item

Russell reconstitution watch: `data/events/russell/lists.csv` (`symbol,action`) is filled by hand. Effective after the close of 2026-12-11. Run `python -m tempo.russell_watch` after 2026-12-14 and well before February 2027. The file was not on the PC; the server was not checked.

## Limits of this audit

- About 25 minutes of wall-clock work, not the hour requested.
- Most ml4t chapters were read at the chapter-summary level; its notebooks were not run. In pysystemtrade I read selected rules, configs and the production manual, not the whole code base. Its `AGENTS.md` was not read.
- The server was not inspected.

## Sources

- [Lazy Prices, Journal of Finance](https://onlinelibrary.wiley.com/doi/abs/10.1111/jofi.12885), [independent replication](https://github.com/Shardul-Pandit/Lazy-Prices)
- [Systematic Trading publication date](https://www.harriman-house.com/systematic-trading)
- [Trend following 2022](https://thefullfx.com/year-end-drop-fails-to-dampen-stellar-2022-for-trend-followers/)
- [BTC basis, news report](https://cryptoslate.com/bitcoin-futures-were-just-38-above-spot-before-mondays-funding-test/)
- [IBKR crypto order notes](https://www.interactivebrokers.com/docs/general/order-types/notes-limitations/cryptocurrency-trading) (seen through search summaries only)
