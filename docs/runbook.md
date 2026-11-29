# Runbook: operating Tempo

Paper account only. Commands run from the repo root with the virtual environment active. PowerShell sets orders-enabled with `$env:IBKR_READONLY=0`; Git Bash with `IBKR_READONLY=0 python ...`.

## What runs where
| Part | Needs IB Gateway? | Needs internet? |
|---|---|---|
| `tempo.insider` (SEC insider collection), `tempo.edgar` (earnings releases) | no | yes (SEC) |
| `tempo.ledger`, `tempo.forward`, all `*_report` runners, `tempo.paper_run plan\|status` | no | no (saved data) |
| `tempo.ledger_score`, `tempo.data`, `tempo.health` | yes (read-only is enough) | no |
| `tempo.paper_run preflight\|entries\|exits`, `lifecycle`, `bracket`, `kill`, `flatten` | yes; orders need Read-Only API unticked and `IBKR_READONLY=0` | no |

## Automatic routine (since 2026-11-10)
The steps below now run by themselves: `tempo.sched` (Windows Task Scheduler via `tools/sched/register.ps1`, or cron on the
VPS via `deploy/crontab`, same ET times). Your only daily job: keep IB Gateway logged into the paper account `IBKR_ACCOUNT`
(on the VPS, IBC does it; see docs/vps.md). Read `logs/sched.log`; failures arrive by email (`TEMPO_SMTP_*`) and popup.

| ET | Job | Does |
|---|---|---|
| 06:30 | morning | `tempo.insider` for the last 3 trading days: insider_cluster_v1 and insider_opportunistic_v1 |
| 09:40 to 13:30, final 15:00 | entries | paper entries if any are due (fails closed if the P&L is unreadable; reruns are safe) |
| 15:46, 15:50, final 15:55 | exits | paper exits if any are due |
| 12:46, 12:50, final 12:55 | exits | the same, for early-close days (13:00); on normal days they find nothing to do |
| 16:35, 18:00 | evening | `tempo.snapshots shortstock` (borrow file, before any signal), then `tempo.earnings_reaction` (only on the reaction day, after 16:20), `analyst_actions`, `weekly_reversal`, `news_split` (B4, both legs), `ledger_score`, `ledger`, commit and push the ledger |
| 19:15, 20:30 | late | after FINRA publishes: `snapshots`, `option_snapshot`, `short_volume`, `earnings_reaction_small`, `event_risk` (D5 log), `ledger_score`, `autopsy`, `champion`, commit and push |
| every 10 min | watchdog | `tempo.watchdog`: a full API round trip (positions, orders, executions), not just the socket; restarts the Gateway container after 3 bad checks |
| 20:20, then 22:20, 03:20, 08:20 (every day) | X4 | `tempo.x4_trade`: the BTC signal after the daily close; a dry run unless `X4_LIVE=1`; retries what did not fill, up to 3 orders per run. The later runs cover a late price source; the report only flags a late price once a whole day was missed |
| 20:45 (every day) | reconcile | `tempo.reconcile` (read-only): unconfirmed orders, new fills, journal stock positions against the broker's |
| 21:30 | daily report | `tempo.daily_report` emails one line "all good" or "N PROBLEM(S)": watchdog, failed jobs, backup, disk, data collectors, paper fills vs ledger, Gateway login errors, the last X4 run and the last reconcile |

Ledger-only sources (not paper-traded): insider_opportunistic_v1, earnings_reaction_v1, claude_earnings_v1. The routine
index for insider_opportunistic_v1 is `data/insider_routine.json`; rebuild it each January with
`python -m tempo.insider_history build` (default: the four previous years, so a purchase from last year still has its own three; the morning job fails loudly if the index is missing a year; rebuild it in the first days of January).

## Reading the research (all read-only, run on the VPS or locally)
| Command | Answers |
|---|---|
| `python -m tempo.sequential` | per source and horizon: mean net excess, Newey-West interval, always-valid p, days still needed, deflated Sharpe; `[clean]` rows drop SPAC and IPO-allocation insider signals; known-unavailable shorts are left out and counted |
| `python -m tempo.slippage` | paper fill vs ledger price in bps; entries more than 30 min after 09:40 are shown apart as `late` and never alarm |
| `python -m tempo.portfolio_view` | equal-risk blend, correlations between sources, effective number of independent bets |
| `python -m tempo.dry_run [date]` | the book sizing and exposure rules WOULD have built for that day's signals, plus the SPY hedge (needs Gateway; sends no orders; needs signals with vol20, i.e. from 2026-11-16) |
| `python -m tempo.beta_compare` | would a winsorised beta have changed the scores (needs Gateway; report only) |
| `python -m tempo.autopsy` | cells where a source does unusually well or badly; nominates challengers at 10% false discovery rate |
| `python -m tempo.events_scan`, `tempo.russell_watch` | passive EDGAR event counts; the December 2026 Russell reconstitution (needs `data/events/russell/lists.csv` by hand) |
| `python -m tempo.history_earnings report`, `tempo.history_shortvol report` | C2 and C1 history kill filters (after `fetch`; both can only kill an idea, never confirm it) |

Pure functions built but NOT in the order path (need a broker dry run first): `tempo.sizing` (equal-risk size), `tempo.exposure` (net cap, SPY hedge, sector cap).

## A normal trading day
1. **Morning, any time after about 06:00 ET:** `python -m tempo.insider <previous trading day>`. The SEC builds a day's index overnight. After any gap, give the missed days in order, oldest first: `python -m tempo.insider 2026-11-03 2026-11-04 2026-11-05` (signals are computed as of the last date).
2. **Before the open:** start IB Gateway on the paper account; untick Read-Only API (one-time setting). `python -m tempo.paper_run preflight` must show no `[FAIL]`.
3. **09:35 ET or later:** first re-run `preflight` and require `[OK] daily P&L readable`. IBKR often cannot give the daily P&L overnight, around its nightly reset (about 00:15 to 01:45 ET) and at weekends (seen 2026-11-08: OK at one point, FAIL at 01:13 ET). With the P&L unreadable the order door refuses every entry (fail closed, by design) and the runner records each signal as skipped, which cannot be undone. So do not run `entries` until that line is OK; if it stays red after 09:30, wait and retry rather than running. `entries` and `preflight` also wait up to 60s once for the first P&L answer (IBKR's first answer on a fresh connection took 25s or never came in 45s on 2026-11-09); if it never comes, `entries` aborts having recorded nothing, so just rerun it, and restart the Gateway with a fresh paper login if it keeps failing. Then `python -m tempo.paper_run entries`. Entries are only possible on a signal's entry day; if the day passes, the signal is recorded as missed and never traded late.
4. **15:45 ET or later on exit days:** `python -m tempo.paper_run exits`. `python -m tempo.paper_run plan` shows what is due.
5. **After the close:** `python -m tempo.ledger_score` then `python -m tempo.ledger`. Scores need days to pass (1, 5 and 21 trading days after entry).
6. **Occasionally:** `python -m tempo.forward` (the frozen mean-reversion rules; prints NOT ENOUGH TRIPS for a long time).
7. **Earnings readings (optional, in a Claude session, evening after the close):** read releases with `python -m tempo.edgar TICKER DATE brief`, record each call at once with `python -m tempo.ledger add claude_earnings_v1 TICKER long|short 2026Q3 --confidence N --reason "..."`, following `evidence/llm_earnings_forward.json`. No prices or market reaction may be looked at first.

## First live run of the paper runner (never done yet)
1. Gateway up, Read-Only API unticked, `IBKR_READONLY=0`.
2. `python -m tempo.paper_run preflight`: fix any `[FAIL]`.
3. `python -m tempo.paper_run entries --dry-run` (add `--as-of "YYYY-MM-DD HH:MM"` to rehearse an entry day): it uses the real broker and the order door's real checks, asks the broker what each order would cost, and sends and records nothing. Read every line.
4. Only then `python -m tempo.paper_run entries` with a small set due, watching the output. Each earlier module showed a surprise at its first live run; expect one.
5. After any change to order code: `TEMPO_LIVE=1 pytest tests/live -v` (regular hours).

## When something goes wrong
| Symptom | What it means / what to do |
|---|---|
| `Gateway not reachable` / timeout | Gateway is closed or logged out (IBKR logs out daily and asks for a fresh login about weekly). Log in again; a missed entry day stays missed. |
| Socket connects but positions/orders requests time out | The Gateway is stuck on a login error dialog (seen 2026-11-13: "Unrecognized Username or Password" at the 00:15 re-login, no credential change). `sudo docker restart tempo-ib-gateway-1`, wait 2 minutes, check `docker logs`. The watchdog now detects this and restarts after 3 checks; the daily email names the error. A 15:00 catch-up entry is tagged `late` in the slippage report. Cause found 2026-11-16: IBC's 23:59 autorestart resumes a stored session token and the 2nd resume in a row after one full login is refused (11-13 and 11-14); `deploy/crontab` now restarts the container at 00:55 every night (full login, `logs/gateway_restart.log`). |
| `paper_run needs IBKR_READONLY=0` | Orders are disabled on purpose. Set the variable and untick Read-Only API. |
| `not allowed now` | Entries need 09:35 ET or later, exits 15 minutes before the close, regular hours only. |
| `[FAIL] journal ... unresolved` | A previous order has no recorded outcome. `python -m tempo.reconcile` (add `--accept-missing` for cancelled ones). New entries on that symbol are blocked until this is clear. |
| BTC still held after `kill` or `flatten` | Crypto is closed with an IOC limit 1% through the latest price, once, at any hour. If it did not fill or no price came back, the output says so: run `IBKR_READONLY=0 python -m tempo.flatten BTC` again or close it by hand. This path has only been tested against a fake broker, not yet on the paper account. |
| `exceeds position cap`, `gross exposure would be`, `entries already sent today` | A total limit in `rules.json` stopped a new entry. Exits still work. Change the number only on purpose. |
| `gross exposure in USD is unknown` | The account holds something not in USD, so Tempo cannot add the book up and refuses new entries. Close that position or extend the check. |
| `reconcile positions:` in the daily report | The journal and the broker disagree on a stock quantity. Nothing is changed automatically: read `logs/reconcile.log` and check the account. |
| `mode reduce_only` | Entries are blocked (kill switch or manual). `python -m tempo.state normal "why"` to resume once understood. |
| SEC `HTTP 403` or `429` | Too many requests or a missing/invalid `SEC_USER_AGENT` in `.env`. The client waits 0.25 s between requests; wait and re-run the same days. The collector retries any failed filing next time. |
| SEC `HTTP 404` on an index | That day's index does not exist yet (or the day was not a trading day). |
| Skipped signal ("cannot qualify", "no price", "too small") | Expected for a few: tickers like `NONE`, SPAC units, brand-new listings. Skips are counted in `python -m tempo.paper_run status`. |

## Rules that must not be bent
* `evidence/*.json` are pre-registered. A change needs a dated entry in `docs/research/log.md` saying why. Results are never used to edit them.
* The ledger (`ledger/ledger.jsonl`) is append-only. Never edit or delete a signal; commit it so git is a second witness of the timestamps.
* Paper P&L never feeds a strategy verdict. Only the ledger's criteria do.
* Every order goes through `tempo/orders.py`. Nothing else calls `ib.placeOrder`.
* Secrets (`.env`, including the SEC contact string) are never committed.

## Where things live
| Path | What | In git? |
|---|---|---|
| `ledger/ledger.jsonl` | every forward signal and score | yes |
| `journal/` | every order Tempo sent, and the paper runner's state | no (account details) |
| `data/` | downloaded prices and the SEC insider cache | no (market data) |
| `evidence/` | pre-registered tests and the gate | yes |
| `goldens/` | the exact saved outputs of the report runners (`goldens/data` is a frozen price snapshot, not in git) | outputs yes |
| `docs/research/log.md` | dated findings, append-only | yes |

## Developing
* `pytest` (offline suite; GitHub Actions also runs `ruff check .` and the mutation check on every push).
* `python tools/mutate.py [module...]` breaks the code on purpose and shows whether the tests notice.
* `python tools/golden.py check` proves a change to a report runner altered none of its saved numbers. Refresh the frozen snapshot with `python tools/golden.py snapshot` only deliberately, and re-record with `record`.
* Dev tools: `pip install -r requirements-dev.txt`.
