# Research log

Append-only. Add new dated entries at the bottom. If an earlier entry turns out wrong, write the correction **underneath it** and leave the original: the reasoning that produced a wrong answer is usually the more useful record.

## 2026-11-02: costs, fees and the first probe

- **Commission is real, in USD, and depends on size.** BUY is 0.005 USD per share with a 1.00 minimum; SELL adds about 0.0157 USD per share at a price near 760 (about 20.6 USD per million sold; likely the SEC fee, inferred). Measured with 1, 10, 100 and 300 share orders. A 300-share round trip cost 7.70 USD.
- **No visible CAD-to-USD markup.** A 300-share round trip's CAD cash change was -18.09 against a net of -12.95 USD at USD.CAD 1.3967 (implied 1.3970). Paper account only; a real account may charge for conversion or interest on a USD debit.
- **Correction (same day):** I first reported market-order latency of about 50 ms. That was wrong. Without an explicit `tif`, ib_async briefly marks the order `Cancelled` (error 10349 notice), so `isDone()` was true before the fill. All Tempo orders now set `tif`.
- **Correction (same day):** I first told the user the day's loss was "a few dollars". After the probes it was 74.70 CAD (about 53 USD), all commissions and spread across about 40 one-to-300 share round trips.
- **Bracket probe:** cancelling the take-profit leg of an OCA pair cancelled the stop too and left the position unprotected. Tempo's bracket tool therefore never cancels one leg.

## 2026-11-02: evidence harness, first run (SPY, 2006-11-07 to 2026-11-02, 19.9 years)

Setup: signal at close t, fill at close t+1; costs 0.005 USD per share (min 1.00), sell fee 20.6 per million, slippage 1 bp (assumed). ADJUSTED_LAST daily bars. One variant tried (SMA window 200, fixed up front by convention, not tuned): **variants tried = 1**.

| Strategy | Total | CAGR | Sharpe | Max drawdown | Orders | Costs (USD) |
|---|---|---|---|---|---|---|
| Flat | 0% | 0% | 0.00 | 0% | 0 | 0 |
| Buy and hold | 679.8% | 10.8% | 0.63 | -55.4% | 1 | 15 |
| SMA 200 trend | 359.6% | 7.9% | 0.72 | -23.6% | 107 | 2,666 |

Negative control (200 shuffled-order versions of the same daily returns): real SMA Sharpe 0.72, shuffled mean 0.47, shuffled best 0.76; the real run beats 99% of shuffles.

**What this does and does not say**
- The trend rule earned **less** than buy and hold (7.9% against 10.8% a year) with a **smaller** drawdown (-23.6% against -55.4%) and a slightly higher Sharpe. It does not beat the market; it trades return for lower risk, a well-known property of trend rules.
- Costs were 2,666 USD on 107 orders against 15 USD for one order, so costs matter for anything that trades often.
- Beating 99% of shuffles is **not** evidence of an edge. Shuffling also removes volatility clustering, and a trend rule benefits from avoiding the big crashes without predicting anything. The gate asks for 95+ as a necessary check, not a sufficient one.
- This is one instrument over one history. Nothing here is a reason to trade money. The harness exists so the next idea is judged by the same rules before it is believed.

## 2026-11-02: hardening pass (no new features)

Decision: stop adding features until what exists is solid. Method borrowed from `reference/mmr/tests/invariants` (a small, literal spec that is never weakened to make code pass) and from the reference audit.

**Proven live on the paper account**
- Reconcile, from a fresh client id after a simulated crash (three orders placed, no outcomes recorded, process killed): the working order was found among open orders, the filled order was found in executions, and the cancelled order was correctly left unresolved. All matched by `orderRef`.
- A stop order fires and fills at IBKR, and its execution carries our tag. Reconcile then journaled 8 fills once (a second run added none).
- The hardened order checks did not break the real tools: roundtrip (a far-below-market limit is still allowed), lifecycle, bracket, kill.

**Bug found and fixed:** the entry size cap used the caller's reference price, not the order's own price. A limit buy priced far above the reference would have been checked at a fraction of its real size. The cap now uses the highest price the order could pay (limit or stop), and a limit more than 10% on the wrong side of the reference price is refused as a likely fat-finger (an idea from `ibkr-algo-trader`'s review).

**Other changes:** reconcile now journals every execution of our orders once, keyed by `execId`, including fills of orders already resolved (a bracket stop or take-profit that fires later). The market calendar fails closed: after 2026-12-31 entries are refused until `tempo/hours.py` is updated. The gate checker (`gate.py`) was removed: nothing produced the numbers it checked. The pre-registered criteria stay in `evidence/gate.json`. Connection and account code, previously 33% and 85% covered, now have tests, and `tests/invariants/` holds six literal invariants.

**Accepted limitations (written down, not fixed)**
- The journal assumes one writer at a time; there is no file lock.
- The reference price is the last daily close; after a big gap the 10% band can refuse a legitimate order.
- Two resting exit orders that are each no larger than the position can together exceed it. Bracket OCA pairs are the intended use, and `kill` and `flatten` cancel before they sell.
- Cancelled orders need a manual `--accept-missing`.
- The sell-side fee rate is inferred and slippage is assumed, so backtest costs are estimates.
- Bracket take-profit firing was not seen live (the stop firing was).

### Update, same day: hardening pass part 2 (corrections and resolutions to the entry above)
- **Resolved: "bracket take-profit firing was not seen live."** It was seen. A marketable take-profit filled at once after the entry, the stop was cancelled by OCA, and the account was flat. Live testing exposed a bug: `confirm_bracket` reported "UNPROTECTED" for that case. Fixed with two tests.
- **New finding:** re-placing a bracket's take-profit from a second connection cancelled it (the stop survived). Bracket legs are not to be modified.
- **Resolved: "the journal assumes one writer."** `place` and `place_bracket` now hold an OS file lock around the checks and the send. Verified across two real processes: while one held the lock, a trade attempt from another was refused cleanly and sent nothing; after release it traded normally.
- **Resolved: calendar ends 2026-12-31.** Extended through 2027-12-31 from the NYSE Group announcement (ICE press release of 2025-12-23), read directly rather than from search summaries.
- **Resolved: `smoke.py` and `size.py` untested.** Both are now covered (every smoke check, both `main` paths, and size's zero-share and bad-input cases).
- **Still accepted:** a stale reference price after gaps, two oversize exits together, manual `--accept-missing` for cancelled orders, estimated backtest costs.

### Update, same day: hardening pass part 3
- **Correction to my own earlier claim:** I wrote that the reference price "is the last daily close; after a big gap the 10% band can refuse a legitimate order". I had not checked. Checked against the broker: during regular hours the newest daily bar is today's, within 0.03% of the delayed quote (SPY 754.84 vs 755.07; NVDA 203.79 vs 204.01). So for regular-hours entries the reference is the latest delayed trade and the gap worry mostly does not apply. It is the previous close only before the open or for `outsideRth` entries. The limitation is struck from the accepted list; no code change was needed.
- **Added: a repeatable live test suite** (`tests/live`, runs only with `TEMPO_LIVE=1` during regular hours). Five checks on the paper account: a lifecycle round trip; a bracket whose stop rests at IBKR and is cleared by `kill`; a marketable take-profit that closes the position and cancels the stop; `kill` closing a long and a short with a resting order; and a simulated crash reconciled from a fresh client id. All passed, twice in a row, and each run leaves the account flat with no open orders.

### Update, same day: limitations review
- **Fixed: two exits that fit alone but not together.** `is_exit` now subtracts what other resting orders on the same side (any client id) have already claimed. Long 5 with a resting SELL 5: a further SELL 1 is no longer an exit, so `reduce_only` refuses it instead of letting two orders flip the account short. If open orders cannot be read the order is treated as an entry. Five tests plus a 100-case invariant; the live suite passed again afterwards.
- **Accepted, now with evidence: cancelled orders need `--accept-missing`.** I tried to find an automatic match. Completed orders from another session return `orderId` 0, `clientId` 0 and an empty `orderRef`; only `permId` remains. No safe key exists, so the manual step stays by design (the same choice agentic-trading-mcp makes).
- **Accepted:** backtest costs are estimates (sell-side fee rate inferred, slippage assumed).

## 2026-11-02: daily loss limit (first feature after the hardening pass)

Built on the owner's go-ahead once the hardening list was done. Design from the references: block NEW entries only, never exits (`ibkr-algo-trader` `risk.py`, `ECOSYSTEM_REVIEW.md`), and fail closed on new exposure when the input cannot be read (`mmr` `SAFETY_ROADMAP.md`). The figure is IBKR's own daily P&L (realized plus unrealized, base currency), with start-of-day equity = NetLiquidation minus daily P&L, so Tempo keeps no day-start state of its own. The limit is `max_daily_loss_pct` in `rules.json` (5.0 for now; required, no silent default), applied inside `orders._check_entry` after the cheap checks, so it covers `place`, `lifecycle`, `bracket` and anything else that goes through the order door.

**A live-only bug, caught by comparing against the broker:** the first version returned 0.00% while IBKR's daily P&L was -151.55 (0.0602%). The first `reqPnL` callback can carry a stale figure and the real one follows about a second later, so "first known value" under-reports a loss, which is the unsafe direction for a limit. Fix: always wait 2 s before reading. Two tests reproduce the bug (a stale zero, and "never returns before the settle time"). Without the live comparison this would have shipped passing every offline test.

**Verified live (market closed):** with a limit just below the account's real loss an entry is refused and nothing reaches the broker; with room to spare it is accepted. **Not yet verified live:** the six market-hours checks, including "exits still work when the limit is hit", because the session had closed. They run first thing next trading day.

**Known limits:** the percentage is of start-of-day equity as IBKR defines the day, and deposits would distort it (irrelevant on paper). It measures the whole account, not per strategy. Each new entry costs about 2 s.

## 2026-11-02 evening: second audit, and the first real strategy test is pre-registered

Audit of five more references (freqtrade, thetagang, vnpy, qlib, icli) is in `reference-audit.md`; four hardening gaps are saved in `roadmap.md` for after the live run.

**Research on 12-1 momentum** (web search summaries, not the papers; none of the figures below was checked against a primary text):
- Stocks: Jegadeesh-Titman 1993, about 1% a month before costs on US stocks 1965-89; edge fades after about 12 months. Monthly turnover of about 31-33% makes costs matter, though an AQR-based analysis says costs would need to be 5x live levels to erase it.
- ETFs: unclear. One working paper finds profits on 2-4 year lookbacks; a Copenhagen thesis finds none once bond ETFs are included. No clean 12-1 ETF study found.
- Risk: momentum crashes (Daniel and Moskowitz), worst in rebounds after bear markets. The time-series version (Moskowitz-Ooi-Pedersen) reports Sharpe about 1.0 on futures, but a replication says much of that is volatility scaling.
- Antonacci dual momentum: headline 17.4% a year vs 11.4% (1974-2013) is the author's own backtest on partly non-tradable data; no clean post-2013 out-of-sample study found.
- mmr's own pre-registered 12-1 momentum: Sharpe 0.26 after costs on a survivorship-free universe. That is the realistic expectation.

**Decision:** test it for real, because the goal is a strategy that could make money, not code that runs. Pre-registered in `evidence/momentum_rotation.json` before any ETF other than SPY was downloaded or any result existed. A multi-asset backtester is needed (the existing one is one symbol); it is built test-first. Variants tried: 5. Result will be appended below, pass or fail.

### 2026-11-03: universe amended before any result (data availability)
Downloading the pre-registered universe showed IBKR serves TLT history only from 2016-02 and IEF only from 2017-08 (NASDAQ-listed iShares ETFs lose their older history; confirmed also for BND and SHY, while ARCA-listed AGG, LQD and TIP return 20 years). The common sample would have been 9 years, under the 10-year gate. Changed TLT to AGG and IEF to TIP in `evidence/momentum_rotation.json`; no result existed when this was decided and the choice was made on history length only. Cost: no long-duration Treasury sleeve (it mattered in 2008 and 2022). Every other criterion is unchanged.

### 2026-11-03: result, 12-1 momentum rotation over ten ETFs: FAIL (3 of 5 criteria failed)
Run once, `python -m tempo.rotation_report`, 10 ETFs (SPY QQQ IWM EFA EEM VNQ AGG TIP GLD DBC), 2006-11-08 to 2026-11-02 (19.8 years), costs included, 5 variants tried.

| | CAGR | Sharpe | maxDD | 1st half | 2nd half | orders | costs USD |
|---|---|---|---|---|---|---|---|
| **12-1 top3 (primary)** | 8.4% | 0.62 | -31.8% | 0.45 | 0.77 | 759 | 3,953 |
| 6-1 top3 | 7.1% | 0.50 | -39.6% | 0.41 | 0.60 | 833 | 5,485 |
| 9-1 top3 | 7.3% | 0.54 | -37.0% | 0.27 | 0.81 | 771 | 3,621 |
| 12-1 top2 | 8.2% | 0.57 | -42.3% | 0.29 | 0.83 | 527 | 3,824 |
| 12-1 top4 | 8.7% | 0.67 | -27.0% | 0.54 | 0.79 | 953 | 3,548 |
| equal weight all (benchmark) | 7.5% | 0.58 | -41.9% | 0.38 | 0.85 | 2,223 | 2,374 |
| SPY buy and hold (benchmark) | 10.9% | 0.63 | -54.9% | 0.43 | 0.87 | 1 | 15 |

Negative control (200 same-permutation shuffles): real Sharpe 0.62, shuffled mean 0.48, best 0.87, real beats 84%.

Criteria: FAIL Sharpe above SPY and equal-weight (0.62 vs 0.63 and 0.58: above one, not the other); PASS drawdown shallower than SPY; PASS positive in both halves; FAIL beats 95% of shuffles (84%); FAIL 4 of 5 variants beat equal weight (only 12-1 top3 and top4 do).

**What it says.** Momentum rotation made less money than buying SPY (8.4% against 10.9% a year) at about the same risk-adjusted return (Sharpe 0.62 against 0.63) and with a much smaller worst drawdown (-32% against -55%). That is the same trade the SMA 200 test showed: less return for less pain, not an edge. It did not beat plain equal weight by a convincing margin, and it did not beat the shuffles. Consistent with mmr's pre-registered 12-1 momentum at Sharpe 0.26. No retuning was done and none is allowed: the registered verdict stands as FAIL.

**Limits of this test.** Survivorship bias flatters it (all ten ETFs still exist). AGG is missing about 30 days, so those days were dropped for all assets. No long-duration Treasury sleeve (see the amendment above). Cash earns 0.

## 2026-11-03: strategy scan after the momentum failure (reading, no code)
Read in `Trading/reference/`: mmr `STRATEGY_EVALUATION.md` and `RESEARCH_LOG.md`, pysystemtrade docs, Lean's `Algorithm.Python` examples. Searched the literature for two ideas (summaries only, not the papers).

**mmr's record (their own paper and backtest work, not independently checked):** every price-derived signal failed or had a low ceiling (opening-range breakout: Sharpe 3.46 in the sweep, +0.097% walk-forward, buy and hold +13.97%; "more price-derived signals will not raise the ceiling"). Their ONE construction that beat its benchmark was a long-only small-cap or high sales-to-price tilt, equal weight, monthly, on a point-in-time universe with SEC filings (Sharpe 1.15 to 1.26 against 1.04 for equal weight of the same names; gains held after pricing terminal-loss bias). It needs paid fundamentals data and a ~60-name monthly book, so it does not transfer to Tempo directly. Their own caveat: the claim is the spread over the benchmark in a strong decade, nothing else.

**Lean examples** are API demos, not evidence (`ETFGlobalRotationAlgorithm` is the strategy we just tested). **pysystemtrade** docs describe a framework for futures trend and carry; its performance claims live in a book, not in the repo.

**Literature, two ideas (search summaries):**
- Volatility-managed portfolios (scale exposure by inverse recent volatility): Cederburg et al. (JFE 2020) report real-time versions across 103 equity strategies do not systematically beat the unmanaged ones; a replication found 53 wins for managed against 50 for unmanaged (a coin flip); Barroso and Detzel say it does not survive transaction costs.
- Size premium: it averaged 30 bps a month 1926-1981 and 8 bps 1982-2017; Asness et al. say it is robust once junk is controlled for; a later paper says that depends on the short side and that a generic long-only small-cap tilt earns little.
- McLean and Pontiff (JF 2016): 97 published predictors earn 26% less out of sample and 58% less after publication. Any published edge we test starts from a discount.

## 2026-11-03: where Tempo's cost numbers come from, checked against published sources
Rayya asked whether the cost model rests only on what the paper Gateway reported. It did. What is measured, what was assumed, and what published sources say (IBKR's own pages returned 403 to our fetcher, so IBKR figures below come from search summaries of the IBKR Canada pages; SEC from the SEC advisory):

| Item | In `Costs()` | Evidence |
|---|---|---|
| Commission 0.005 USD/share, min 1.00 | measured on paper fills (1.00 USD on 1 share; 7.70 USD on a 300-share round trip) | Matches IBKR Canada **Pro Fixed**: 0.005/share, min 1.00, max 1% of trade value. IBKR Pro **Tiered** is 0.0035/share, min 0.35, plus pass-through fees. IBKR Lite ($0) is for eligible US and Singapore clients, not Canadians. |
| Sell-side fee 20.6 per million | inferred from paper fills | **Confirmed**: SEC Section 31 rate for fiscal 2026 is 20.60 per million, effective 2026-04-04 (it was 0 before that date), per the SEC fee rate advisory. |
| FINRA trading activity fee | **not in the model** | Reported (secondary sources) as 0.000195/share sold, capped at 9.79, from 2026-01-01; a FINRA filing (SR-FINRA-2026-021) proposes pausing it 2026-10-01 to 2026-12-31, status unconfirmed. About 0.0025 USD on a 13-share sale: negligible. |
| Slippage 1 bp each way | **assumed, never measured** | The largest cost line for larger positions, and the least known. |
| Market data | not in the model | Non-professional US streaming about 4.50 USD/month (secondary); a day-trading setup with depth data is quoted at 15 to 40 USD/month by one blog. Check IBKR's page. |

**Caveats.** Third-party pages claim IBKR paper accounts charge no commissions; our own account did charge 1.00 USD, so that claim does not match what we saw. Whether the paper plan equals the live plan is not established: the real account's pricing plan (Fixed or Tiered) must be read in Client Portal. Under Tiered the order minimum falls from 1.00 to 0.35 but exchange and clearing fees are added, which would cut small-position costs, not remove them.

### 2026-11-03 (later): what I stated that was sourced, inferred, or invented, after Rayya asked
**Sourced (primary or academic):** Barber and Odean (Taiwan: over 8 in 10 day traders lose in a typical six months); Chague et al. (Brazil: of those who persisted over 300 days, 97% lost); McLean and Pontiff 2016 (97 predictors: 26% lower out of sample, 58% lower after publication); Cederburg et al. 2020 (volatility management); SEC Section 31 advisory (20.60 per million from 2026-04-04); FINRA/SEC removal of the $25,000 day-trading minimum (effective 2026-06-04, brokers phasing in). Read directly from files: mmr's own results (its Sharpe 0.26 for 12-1 momentum, the opening-range breakout post-mortem).
**Sourced but weak (vendor blogs, forums, search summaries):** IBKR commission schedules (IBKR pages returned 403; figures from search summaries of IBKR pages), market-data prices (4.50 vs 15 to 40 USD per month, sources conflict), "80% of backtests fail live", "90% underperform in year one" (attributed to FINRA with no FINRA source found: NOT used), "8 to 15% realistic after costs", "10 to 15% of day traders profitable per year".
**My own arithmetic, resting on assumed inputs:** the round-trip and monthly cost tables (Fixed plan, 1 bp assumed slippage; "4.4% a month to break even on 10,000" is arithmetic, not a finding).
**My own judgment, unsourced:** the "honest odds" in the shortlist, the 4-row income outcome table, "simple rules rarely beat SPY" (consistent with the weak sources, not proven by them), the suggestion to treat Tempo as finished after one or two failed tests.
**Not researched at all:** Canadian tax treatment of frequent trading, employer rules, IBKR Canada account-specific plan and fees.
**Cannot be measured on paper:** real slippage and queue position. Practitioner sources agree paper fills are too clean. Only small live trades measure it.

## 2026-11-03, 09:55 ET: live suite after the exit-room fix and the daily loss limit
Run 1: 7 errors, `ConnectionError` (port open, API handshake timed out; `tempo.health` connected about a minute later, so Gateway was likely still syncing after login). Run 2: 6 passed, 1 error (`TimeoutError` in `test_a_crashed_process_is_reconciled_from_a_fresh_connection`; traceback not saved, cause unknown; the test passes alone in 9 s). Run 3 (output kept): **7 passed in 94 s**. Account flat, no open orders, journal 0 unresolved after every run. Result: the two changes that were only proven offline (OCA-aware exit room, daily loss limit including "exits still work when the limit is hit") are now proven against the real broker. Unexplained: the one intermittent timeout. If it recurs, capture the full traceback before anything else.

## 2026-11-03: broker rejection reasons in the journal (hardening gap 1 from the reference audit)
Idea from thetagang's order supervision. First version read the error from `trade.log` (ib_async 2.1.0 puts an error code there). **Compared against the real broker, it would have missed the main case:** a 201 rejection (20,000 SPY, far over the account's margin) arrives as status `Inactive` with no error code in `trade.log`; the code exists only on `ib.errorEvent`. 110 and 391 appear in both. 202 ("Order Canceled - reason:") has a blank reason and is also sent for our own cancels, so my planned "cancelled by broker" label was unprovable and was dropped. Final design: a per-connection `errorEvent` listener stores the last informative error on each trade; `record_outcome` journals `reason_code`, `reason_kind`, `reason_text` for orders that did not fully fill. Also learned: a module-level registry keyed by (clientId, orderId) collided across tests (the fake reuses ids), so the listener keeps its state per connection. One probe of mine crashed on the duplicate-order guard (identical order inside the window), which is that guard working. Live: 4 of 4 cases matched IBKR; new permanent live test; full live suite 8 of 8; 385 offline.

## 2026-11-03: what people actually build with Interactive Brokers and Claude (scan of the references plus a GitHub search)
Method and limits: read the READMEs and research files of the cloned repos (agentic-trading-mcp/Valet, quant-trader, ibkr-algo-trader, mmr, thetagang, icli), read the READMEs of six more repos found by `gh search` (13 IBKR/MCP/Claude projects in total, a small and search-biased sample, not the whole world), and counted strategy words in the code. Keyword counts are crude and only used as a hint.

**Finding 1: public IBKR plus Claude work is mostly plumbing, not strategies.** Most hits are MCP connectors for account monitoring, read-only portfolio tools, or order execution behind guards (code-rabi/interactive-brokers-mcp, the most starred at 228, says "Alpha state" and offers read-only mode). Several say outright that the decision stays with the human or the prompt (Valet: "the investment decision stays with you"). None of the 13 publishes verified live P&L.

**Finding 2: where a style is visible, it is not day trading.**
| Project | Style (from its own docs) |
|---|---|
| Valet plus Vizier skill | Research-driven, multi-horizon (`core` long-term and `tactical`), human in the loop, a deliberate ladder: shadow (journal only) to paper to live read-only to real-money autonomy last |
| mmr | LLM proposes, human reviews, then approves; ATR-based sizing; its own research found intraday strategies failed and its one survivor is a slow monthly tilt |
| quant-trader | Daily workflow (morning brief, intraday monitoring, end-of-day summary), classic indicator strategies, decision support, no results reported |
| thetagang | Options income (the wheel) and portfolio rebalancing; the most starred IBKR-specific bot we found (about 2.8k) |
| axiom-iq-labs ibkr-mcp-server | The only day-trading-flavoured one: 0DTE SPX options MCP, 7 stars, no results |
| icli | A manual command-line tool for fast discretionary trading (scalping and 0DTE keywords), human-operated |
| ibkr-algo-trader | Built a 5-minute intraday bot, then its own `RESEARCH.md` concluded: paper P&L is an upper bound with near-zero live predictive power (IBKR paper fills are top-of-book simulations, delayed data makes 5-minute signals stale), retail day-trader base rates are devastating, the only intraday template with positive claims is opening-range breakout with a relative-volume filter and that evidence is practitioner-grade; the best-evidenced item in its five research reports is inverse-volatility scaling (which Cederburg et al. dispute) |

**Finding 3 (my inference, not a source):** Claude-driven trading clusters at slow horizons (days and longer, human approval) because intraday needs real-time data, low latency and honest fill models that retail IBKR paper accounts do not provide. The builders who did try intraday documented why it is unreliable.

**For Tempo:** nobody in this sample combines a hard order door with pre-registered, honest strategy testing; that is Tempo's niche. Two ideas worth taking: Valet/Vizier's autonomy ladder (a shadow mode that journals decisions without orders), and ibkr-algo-trader's rule to count a resting limit as filled only if price trades through it by at least a tick.

## 2026-11-03: pairs trading pre-registered (before any data was downloaded)
Reordered from the earlier plan: the pairs test goes before shadow mode, because shadow mode has no strategy to feed yet and would be infrastructure ahead of need. Literature (search summaries, papers not read): Gatev et al. (1962-1997) found positive returns; Do and Faff extended to 2009 and found a downward trend, and with commissions, market impact and short fees pairs profits stay positive but much more modest; a review says after realistic costs the distance approach largely disappears in recent years outside turbulent periods. IBKR borrow: annualized, charged every calendar day, can change intraday and general-collateral names can turn hard to borrow; one academic study puts general-collateral fees around 17 bps on average (older sample), so 0.3% is a conservative assumption, 1.5% the stress case. Everything is fixed in `evidence/pairs_trading.json`: ten pairs chosen by industry rationale, one primary rule plus four fragility variants, eight pass criteria. Stated expectation: FAIL is the likely result. Result will be appended below, pass or fail.

### 2026-11-03: result, pairs trading on daily closes: FAIL (3 of 8 criteria failed)
Run once, `python -m tempo.pairs_report` (code committed first, 005d60e). Nine pairs (XOM/CVX, HD/LOW, JPM/BAC, V/MA, WMT/TGT, UPS/FDX, GLD/SLV, EWA/EWC, MS/GS); **KO/PEP dropped by the registered rule** (IBKR serves PEP only from 2017-12, the same NASDAQ-transfer limitation as TLT and IEF). 4,685 common days, 2008-03-19 to 2026-11-02 (18.6 years), 100,000 split equally, costs at `Costs()` defaults, borrow 0.3% a year, today's unfinished bar dropped.

| Variant | Sharpe | maxDD | 1st half | 2nd half | orders | costs USD | borrow USD |
|---|---|---|---|---|---|---|---|
| **W=60 E=2.0 (primary)** | 0.26 | -6.4% | 0.44 | 0.04 | 3,592 | 6,897 | 1,200 |
| W=40 E=2.0 | 0.06 | -9.5% | 0.40 | -0.32 | 4,554 | 8,598 | 1,279 |
| W=90 E=2.0 | 0.13 | -4.9% | 0.28 | -0.05 | 2,628 | 4,954 | 998 |
| W=60 E=1.5 | 0.14 | -9.0% | 0.31 | -0.06 | 5,138 | 9,958 | 1,581 |
| W=60 E=2.5 | -0.02 | -6.2% | 0.08 | -0.14 | 2,148 | 3,871 | 722 |

Primary per pair, net P&L: V/MA +10,733; MS/GS +4,179; HD/LOW +2,428; EWA/EWC +1,828; XOM/CVX +874; JPM/BAC -1,842; WMT/TGT -2,219; UPS/FDX -1,560; GLD/SLV -3,303. Sum +11,118, of which V/MA alone is +10,733, so without it the portfolio made about +385 over 18.6 years. Gross before costs and borrow was about 19,200 (11,118 + 6,897 + 1,200), roughly 1% a year on 100,000.

Negative control: real Sharpe 0.26, shuffled mean -0.15, best 0.61, real beats 98%. Sharpe at 1.5% borrow 0.16. Correlation with SPY 0.18. Pairs with positive P&L 56%.

Criteria: FAIL Sharpe >= 0.5 (0.26); FAIL Sharpe > 0.3 at 1.5% borrow (0.16); PASS beats 95% of shuffles (98%); PASS positive in both halves (0.44, 0.04); PASS 4 of 5 variants above 0 (4); PASS correlation with SPY below 0.3 (0.18); FAIL 60% of pairs positive (56%); PASS max drawdown shallower than 20% (-6.4%).

**What it says.** There is a small real mean-reversion effect (it beats 98% of shuffles, and the shuffled runs lose about 0.15 Sharpe, which is the cost of trading noise), but about 3,600 orders eat more than a third of an already small gross gain, and the second half is near zero (0.04), consistent with the literature that simple pairs profits have declined. The whole net result rests on one pair. Not a strategy. No retuning, no dropping pairs.

**Limits.** Survivorship (all pairs exist today), borrow fee assumed, fills at the close with 1 bp slippage, hedge ratio fixed at 1.
**Running tally of pre-registered daily-data tests: three, all failed** (SMA 200 trend on SPY, 12-1 momentum rotation, pairs).

## 2026-11-03: deep research on swing trading
Full write-up with every claim tagged by source quality: `docs/research/swing-trading-research.md` (about 30 searches across two sessions plus the reference repos' own results). Headline: no published swing rule for liquid US stocks and ETFs is a reliable cost-surviving edge today; the biggest open uncertainty is real slippage (a JoF 2025 draft puts IBKR small market orders near 0.44% round trip against our assumed 1 bp, unverified for liquid ETFs); no peer-reviewed evidence that retail swing traders profit. Ranked test queue: overnight drift on SPY/QQQ, low-exposure mean reversion on SPY/QQQ, large-cap reversal with a VIX filter, sector-ETF momentum, high-volume premium. Nothing built or run.

## 2026-11-03: overnight drift pre-registered (before any open-price data)
First of the ranked swing-test queue. Fixed in `evidence/overnight_drift.json`: SPY primary, QQQ confirmation, buy at the close and sell at the next open, costs plus slippage swept from 0 to 10 bps per side, seven pass criteria including the break-even slippage as a reported number. A shuffle control is deliberately not used (a mean drift is unchanged by shuffling). Expectation stated up front: gross effect positive, net uncertain; a pass needs survival at 3 bps per side and a t-statistic above 3.0.

### 2026-11-03: result, overnight drift on SPY and QQQ: FAIL (5 of 7 criteria failed)
Run once, `python -m tempo.overnight_report` (code committed first, 94d5eda). Buy the close, sell the next open, every day; 19.9 years (2006-11-08 to 2026-11-02), ADJUSTED_LAST bars (adjusted opens and closes checked consistent on eight SPY ex-dividend dates: the adjusted overnight return differs from the raw one by the dividend, 0.25 to 0.34%, and normal days match), today's unfinished bar dropped, `Costs()` defaults plus slippage swept, capital 100,000.

| | SPY | QQQ |
|---|---|---|
| Gross mean overnight return per day | +0.0309% | +0.0442% |
| Gross mean intraday (open to close) per day | +0.0171% | +0.0237% |
| Net CAGR at 0 / 1 / 3 / 5 / 10 bps per side | 5.2% / -0.0% / -10.6% / -23.4% / -27.3% | 7.0% / 1.8% / -8.5% / -22.8% / -29.1% |
| Net Sharpe at 1 bp (buy and hold) | 0.06 (0.63) | 0.20 (0.77) |
| Max drawdown at 1 bp (buy and hold) | -44.8% (-55.4%) | -35.7% (-53.4%) |
| 1st half / 2nd half / post-2010 CAGR at 1 bp | -3.8% / 3.9% / 1.4% | -2.0% / 5.7% / 3.6% |
| t-statistic of mean daily net return at 1 bp | 0.25 | 0.90 |
| **Break-even slippage per side** | **0.99 bps** | **1.35 bps** |
| Orders / total costs at 1 bp | 10,048 / 115,783 USD | 10,050 / 157,452 USD |
| Buy and hold CAGR | 10.8% | 15.8% |

SPY with 10,000 instead of 100,000 at 1 bp: CAGR -13.7% (the 1.00 minimum commission). SPY by year at 1 bp swings from -27.2% (2008) to +16.4% (2024).

Criteria: FAIL Sharpe at or above buy and hold (0.06 vs 0.63); FAIL CAGR > 0 at 3 bps (-10.6%); FAIL positive in both halves (1st half -3.8%); PASS post-2010 positive (1.4%); FAIL t > 3.0 (0.25); PASS drawdown shallower than buy and hold (-44.8% vs -55.4%); FAIL QQQ also passes.

**What it says.** The effect is there gross: the average night beats the average day (SPY +0.031% vs +0.017%; QQQ +0.044% vs +0.024%), but the literature's strong form, that the whole premium is earned overnight, does not hold in 2006 to 2026: the daytime leg is positive too. More important, the trade is two orders a day, about 10,000 orders in 20 years, and costs consume the whole edge: break-even slippage is about 1 bp per side, which equals our assumed 1 bp, and even with zero slippage net CAGR is 5.2% against 10.8% for simply holding. The 10,000 account loses 13.7% a year to the 1.00 minimum commission alone. Not a strategy.

**Limits.** The SEC sell fee is the 2026 rate (20.60 per million) applied to all years; it was lower or zero in some years (about 9% of total costs here, not enough to change the verdict). Fills at the official auction prices could beat 1 bp, but even at 0 bps the result trails buy and hold. Slippage in real MOC and MOO fills is still unmeasured.
**Running tally of pre-registered swing-style tests: four, all failed** (SMA 200 trend, 12-1 momentum rotation, pairs, overnight drift). Lesson common to all four: a small real effect, eaten by trading costs.

## 2026-11-03: low-exposure mean reversion on SPY and QQQ pre-registered (before any signal was computed)
Second of the ranked swing queue, fixed in `evidence/mean_reversion_etf.json`: RSI(2) with a 200-day trend filter (Connors) and internal bar strength, long or flat, four variants (two rules, two ETFs), eight pass criteria. The key design choice: the literature's signals use the close and assume a fill at the same close, which cannot be done honestly; the primary test fills at the NEXT OPEN, and the optimistic same-close result is reported only as a reference. A shuffled-bar control (whole bars permuted) is used because mean reversion needs serial structure. Expectation stated up front: small positive Sharpe, below buy and hold.

### 2026-11-03: result, low-exposure mean reversion on SPY and QQQ: FAIL (2 of 8 criteria failed, the closest call so far)
Run once, `python -m tempo.meanrev_report` (code committed first, 8b5f07a). Next-open fills, 19.9 years, ADJUSTED_LAST, today's unfinished bar dropped, `Costs()` plus slippage, capital 100,000, 4 variants tried.

| Variant | Net CAGR at 0 / 1 / 3 / 5 / 10 bps | Sharpe at 1 bp | maxDD | Invested | Round trips | Avg net per trip | Break-even slippage |
|---|---|---|---|---|---|---|---|
| **RSI(2) on SPY (primary)** | 3.5 / 3.4 / 3.1 / 2.8 / 2.0% | 0.57 | -15.2% | 10.2% | 151 | +0.46% | 22.9 bps |
| IBS on SPY | 12.0 / 11.4 / 10.2 / 8.9 / 5.9% | 0.86 | -27.2% | 36.8% | 563 | +0.40% | 20.1 bps |
| RSI(2) on QQQ | 3.6 / 3.4 / 3.1 / 2.8 / 1.9% | 0.46 | -13.9% | 11.9% | 162 | +0.44% | 21.7 bps |
| IBS on QQQ | 11.7 / 11.0 / 9.8 / 8.5 / 5.5% | 0.75 | -30.4% | 35.1% | 569 | +0.39% | 19.3 bps |
| SPY buy and hold | 10.8% | 0.63 | -55.4% | 100% | 1 | | |

Primary: first half 3.5%, second half 3.4%, post-2010 3.2% (Sharpe 0.51), t = 2.55; shuffled-bar control: real Sharpe 0.57, shuffled mean 0.20, best 0.69, real beats 97%; same-close reference (not achievable) CAGR 4.1%, Sharpe 0.69; 10,000 account CAGR 3.3%.

Criteria: FAIL Sharpe at or above buy and hold (0.57 vs 0.63); PASS CAGR > 0 at 3 bps (3.1%); PASS positive in both halves; PASS post-2010 CAGR > 0 and Sharpe >= 0.4 (3.2%, 0.51); FAIL t > 3.0 (2.55); PASS drawdown shallower than buy and hold (-15.2% vs -55.4%); PASS beats 95% of shuffled bars (97%); PASS 3 of 4 variants positive at 3 bps (all four).

**What it says.** First test where the effect survives costs with room to spare (break-even slippage about 20 bps per side, against 1 bp for overnight drift), because these rules trade rarely (151 round trips in 20 years for the primary). The primary is a small, steady, real-looking effect (about 3.4% a year while invested about 10% of the time, with a worst drawdown of -15%), but it does not beat buy and hold on risk-adjusted terms and its t-statistic misses the 3.0 bar. Registered verdict stands: FAIL.

**Exploratory addendum (NOT a test, changes no verdict; the IBS variants were registered but were not the primary).** Full-sample IBS on SPY looks better than buy and hold (CAGR 11.4% vs 10.8%, Sharpe 0.86 vs 0.63, maxDD -27% vs -55%, t = 3.82), but that is dominated by 2008 and 2009 (+42% and +30% against buy and hold's -37% and +26%). Since 2010 it is no better than buy and hold: CAGR 9.1% vs 13.9%, Sharpe 0.81 vs 0.85; since 2015, 8.2% vs 13.5% and 0.73 vs 0.81; since 2020, 10.5% vs 14.7% and 0.82 vs 0.79. IBS on QQQ: since 2010 11.5% vs 18.3%, Sharpe 0.85 vs 0.92. In plain terms: invested a third of the time it earns about the same risk-adjusted return as holding, with a smaller worst loss, but less money. This is the decay the literature warns about (the strong results sit before 2010). Choosing IBS because it looked best after seeing the numbers would be exactly the selection effect the pre-registration guards against (4 variants were tried; and this is the fifth registered test in a row), so IBS is NOT promoted. Any follow-up needs a fresh pre-registration.

**Limits.** Survivorship is not an issue for SPY and QQQ but the sample has a few regimes; RSI(2) and IBS thresholds are the literature's, untuned; same-close reference shows only modest sensitivity to the fill rule (4.1% vs 3.4%); slippage in real market-on-open fills is still unmeasured (but the margin is large: 20 bps).
**Running tally of pre-registered swing-style tests: five, none passed** (SMA 200 trend, 12-1 momentum rotation, pairs, overnight drift, mean reversion). Pattern: effects that trade often are eaten by costs; effects that trade rarely survive costs but no longer beat the market since 2010.

## 2026-11-03 (late): forward test of the frozen mean reversion rules, pre-registered
Correction first: my earlier suggestion to measure real slippage on the paper account was wrong. IBKR paper fills are simulated and optimistic (the ibkr-algo-trader research documents this) and our quotes are 15 minutes delayed, so paper would have produced a misleading number. Only tiny real trades measure slippage.
What can add honest evidence for free is a forward test: the four mean reversion variants are frozen exactly as registered, flat from the close of 2026-11-03, evaluated only on data after that date (`evidence/forward_test.json`), at 3 bps per side. No verdict until the pooled count reaches 60 completed round trips or 2028-11-03, whichever comes first; the criteria are an average net return per trip above 0.10%, a pooled t-statistic above 2.0, and no single variant above 60% of the profit. IBS trades about 28 times a year per ETF and RSI(2) about 7, so expect roughly 15 to 24 months.

## 2026-11-03 (late): what people actually do, deeper research (about 20 searches in three rounds)
Write-up: `docs/research/what-people-do.md`, every claim tagged by source quality. Headlines: no credible, audited evidence of a retail account that systematically beats the index with a repeatable rule; on Quantopian, backtest Sharpe explained under 3% of live results across 888 algorithms (R squared below 0.025); prop firm challenge pass rates are about 5 to 15% and about 7% of traders reach a payout (unaudited, and the model profits from failed challenges); Faber-style tactical allocation, the most common retail systematic approach, went from Sharpe 0.81 and CAGR 11.7% in sample to Sharpe 0.68 and CAGR 6.05% out of sample (2006 to March 2025, vendor figures); Cboe's put-writing index since 2007 has Sharpe 0.49 against 0.60 for the S&P 500 and returned 6.7% against 10.7% a year; insider-purchase returns reported to vanish when the dollar size per signal is capped; buyback abnormal returns reported gone after 2002; machine-learning stock-return models lose most of their edge once microcaps and distressed stocks are excluded. The one new and on-theme frontier is LLM-read text (headline and filing signals), where historical tests are contaminated by memorization and only a forward test is clean. Proposed, not started: pre-register tactical asset allocation; build a signal ledger and attach forward tests for insider purchases (free SEC Form 4 data from 2006) and a Claude reading of earnings releases; keep the mean-reversion forward test running.

## 2026-11-03 (late): tactical asset allocation pre-registered (before any signal was computed)
Step 1 of the plan in `what-people-do.md`. Fixed in `evidence/tactical_allocation.json`: Faber's five asset classes (SPY, EFA, AGG, DBC, VNQ; AGG and DBC replace IEF and GSG for history length, not performance), 10-month average on month-end closes, 20% per asset that is on and cash otherwise, next-close fills, four variants (6, 8, 10, 12 months), three benchmarks (the same five assets always held, 60/40, SPY), eight pass criteria including a shuffled-data control. Expectation stated up front: lower drawdown than buy and hold, not more money.

### 2026-11-03 (late): implementation decision for the tactical allocation test, made BEFORE the first run
The pre-registration did not say how to compare strategies that sit in cash while their averages warm up (the first 6 to 12 months) against benchmarks that invest at once. Decision, recorded before any result existed: every strategy and benchmark is measured over the same window, starting at the 12th month end (the longest warm-up among the four variants). No criterion or parameter in `evidence/tactical_allocation.json` changes.

### 2026-11-03 (late): result, tactical asset allocation (Faber-style, five ETFs): FAIL (4 of 8 criteria failed)
Run once, `python -m tempo.tactical_report` (code committed first, 4719c8c). SPY, EFA, AGG, DBC, VNQ; window 2007-11-30 to 2026-11-02 (18.9 years), identical for every row; `Costs()` plus 1 bp; 4 variants tried; cash earns 0.

| Strategy | CAGR | Sharpe | maxDD | Orders | Costs USD |
|---|---|---|---|---|---|
| **M=10 (primary)** | 3.8% | 0.51 | -17.2% | 817 | 1,702 |
| M=6 | 4.1% | 0.56 | -12.5% | 834 | 2,362 |
| M=8 | 4.5% | 0.60 | -15.2% | 841 | 1,971 |
| M=12 | 4.1% | 0.55 | -13.5% | 803 | 1,710 |
| Equal weight of the 5, always held | 5.9% | 0.46 | -47.4% | 1,134 | 1,253 |
| 60/40 SPY/AGG | 8.0% | 0.71 | -35.1% | 459 | 566 |
| SPY buy and hold | 11.0% | 0.63 | -54.1% | 1 | 15 |

Primary net CAGR at 0 / 1 / 3 / 5 / 10 bps per side: 3.9 / 3.8 / 3.8 / 3.8 / 3.7% (costs are not the issue; 32% of equity sat in cash on average). Shuffled control: real Sharpe 0.51, shuffled mean 0.38, best 0.75, real beats 84%. t-statistic 2.20; Sharpe by half 0.29 and 0.81.
Criteria: FAIL Sharpe at or above both always-held equal weight (0.46) and 60/40 (0.71); PASS drawdown shallower than SPY and equal weight (-17.2% vs -54.1% and -47.4%); FAIL CAGR above the 60/40's (3.8% vs 8.0%); PASS positive Sharpe in both halves; FAIL t > 3.0 (2.20); PASS CAGR > 0 at 5 bps; FAIL beats 95% of shuffles (84%); PASS 3 of 4 variants at or above equal-weight Sharpe.

**What it says.** The timing rule does what the literature says: it cuts the worst drawdown by about two thirds (-17% against -47% for the same assets always held) and lifts Sharpe a little (0.51 vs 0.46), but it makes less money than the same assets always held (3.8% vs 5.9%), far less than a plain 60/40 (8.0%), and the 60/40 also has the higher Sharpe (0.71). Out of sample the vendor figure was CAGR 6.05% and Sharpe 0.68 (2006 to March 2025); ours is lower, plausibly because cash earns 0 here (about 32% of equity in cash; at a 2% cash rate that would add roughly 0.6 points, still well short of the 60/40) and DBC and AGG replace GSG and IEF. Exploratory arithmetic, not a test. The most common retail systematic approach, as specified, is a risk reducer that loses to a two-fund 60/40 on both return and Sharpe in 2007 to 2026.
**Running tally of pre-registered tests: six, none passed** (SMA 200 trend, 12-1 momentum rotation, pairs, overnight drift, mean reversion, tactical allocation). Forward test of the mean-reversion rules is running.

## 2026-11-03 (night): signal ledger built (step 2 of the plan in what-people-do.md)
`tempo/ledger.py`: append-only (reuses the locked `Journal` store), every signal stamped with the system clock and the New York date, no backdating (a `backfill` flag keeps old records out of evaluation), one signal per source, symbol and event id, scored by entering at the open of the first trading day strictly after the signal date and exiting at the close `horizon` days later (1, 5 and 21), against SPY over the same days, with an assumed 6 bps round trip, and no verdict before 30 scored signals per source and horizon. 20 tests; a 12-mutation check on a scratch copy found two weak spots (hit rate counting an exact zero as a win, and none other once the test was added), both fixed. No signal source is attached yet. Two things are needed from the owner before the sources can run: a contact string for the SEC's required User-Agent (so Tempo can collect Form 4 insider purchases without sending the owner's email on its own), and a spending cap plus a decision on automation for the Claude reading of earnings releases.

## 2026-11-03 (16:35 ET): Claude earnings-release reading, forward test pre-registered (before any release was read)
Protocol in `evidence/llm_earnings_forward.json`. Universe rule: US-listed companies on the Digrin calendar's after-close list for the day, in calendar order; first 10 whose own press release can be retrieved for the pilot. Forced long or short call versus SPY plus a 1 to 5 confidence, recorded in the signal ledger right after each reading; no prices or market reaction allowed as inputs. Full test needs 100 signals and four conditions at the 5-day horizon (mean net excess above 0.30%, t above 2.0, hit rate above 55%, permutation p below 0.05). A pilot of 10 proves nothing statistically; its job is to test the pipeline and measure the effort per document.

### 2026-11-03 (16:35 to 17:00 ET): pilot of the Claude earnings-reading forward test, 10 signals recorded
Protocol: `evidence/llm_earnings_forward.json` (committed before any release was read). Universe: Digrin's after-close list for 2026-11-03, US-listed tickers in calendar order. Calls recorded in `ledger/ledger.jsonl` (source `claude_earnings_v1`), each right after reading and before looking at the next company, with no prices or reaction seen.

| Order | Ticker | Call | Conf | Key facts read |
|---|---|---|---|---|
| 1 | AMD | long | 3 | Revenue 13.4B (+45%), data center +97%, non-GAAP EPS 2.09 vs 1.97 est, Q4 guide about 17B |
| 2 | AMGN | long | 2 | Non-GAAP EPS 6.45 vs 5.91 est, revenue +8%; Prolia -45%, FCF lower |
| 3 | ANET | long | 3 | Revenue 3.66B (+58.5%), beat own guide by 11%; EPS 1.20 vs 1.10 |
| 4 | BKNG | short | 3 | Adj EPS 4.66 vs 4.59; revenue -1%; travel demand moderated late Q3 |
| 5 | ALAB | long | 2 | Revenue 584.9M (+154% y/y); expectations very high |
| 6 | AIG | long | 2 | AATI/share 2.06 vs 1.90 est; down y/y; combined ratio worse |
| 7 | PRU | long | 2 | Adj EPS 3.77 vs 3.40 est; Japan sales suspension |
| 8 | SMCI | long | 2 | Non-GAAP EPS 1.81 vs 1.26 est; gross margin 12.7%; operating cash flow negative |
| 9 | CPNG | short | 3 | Operating loss -450M, net loss -501M vs about breakeven est |
| 10 | IFF | long | 2 | Adj EPS 0.83 vs 0.80; raised low end of guide; softer Q4 profit warned |

Skips (the protocol allows only "release cannot be retrieved"): ITUB3.SA, SU.TO, IFC.TO, GFNORTEO.MX (non-US tickers, by the universe rule); ROKU (no 8-K item 2.02 on EDGAR yet at about 16:55 ET). AMGN, ANET, BKNG, ALAB, AIG and PRU were first "skipped" because my fetch of each company's own investor-relations page failed (404, 403, JavaScript-only pages, or not updated); that was my retrieval method, not their content, so they were re-attempted in the same calendar order through SEC EDGAR, which worked for all of them.

**Findings about the process.** (1) Company IR pages are an unreliable source (only AMD's worked); SEC EDGAR is uniform: every release is an 8-K item 2.02 with an EX-99.1 exhibit, found through the document-type column of the filing index. Built `tempo/edgar.py` (identifies itself with the contact string in `.env`, one request per 0.25 s, fails loudly). (2) Effort: about 2 short tool calls and 1.5 to 2.5 thousand tokens of reading per company in brief mode, so 100 signals is roughly 250 thousand tokens of reading; automating it through the API would cost real money and needs the owner's cap. (3) **Weaknesses of this pilot:** 8 longs and 2 shorts, confidences mostly 2, so even a perfect reading could not show much; the guidance numbers were often cut off in brief mode (ANET and ALAB Q4 outlooks were not read); the reader has priors about these companies from before its training cutoff.
**Pilot reading, not a conclusion:** nothing can be concluded from 10 signals, and nothing will be until at least 30 are scored (the ledger enforces that) and the full test's 100.
Scoring: `python -m tempo.ledger_score` (needs Gateway) writes scores as days pass; the first 1-day scores are possible after the close of 2026-11-04. Then `python -m tempo.ledger` shows the state.

## 2026-11-03 (evening): insider-purchase forward test pre-registered (before the collector was built)
Protocol in `evidence/insider_forward.json`. Feasibility probe (read-only): the SEC's daily index for 2026-11-02 exists (940 Form 4 index lines, about 470 filings once the owner and issuer lines of the same filing are merged); the index for the current day is not generated until overnight. Rule: at least 2 distinct insiders making open-market purchases (code P, not flagged as a pre-planned 10b5-1 trade) at a volume-weighted price of at least 5 USD for at least 200,000 USD in the trailing 7 days, one long signal per issuer per 30 days, a harsher 50 bps round-trip cost assumption stored with each signal, horizons 1, 5 and 21 days against SPY. Full test: 100 scored signals at 21 days, mean net excess above 1.0%, t above 2.0, hit rate above 52%, positive in both halves, and fewer than 10% unscoreable.

### 2026-11-03 (night): first insider collection, 15 signals recorded (source `insider_cluster_v1`)
Code committed first (d2ddd69, URL fix e43b0c7: the first attempt used a wrong index URL, failed cleanly, wrote nothing). Run: 5 trading days of filings (2026-10-27, 28, 29, 30 and 11-02, the 7-day window ending 11-02): 1,600 Form 4 filings read, 247 counted purchases (65, 34, 61, 31 and 56 per day), 0 failed downloads, 15 clusters, all recorded as signals at the clock time of the run (entry: open of 2026-11-04).

| Symbol | Insiders | Value USD | VWAP | Symbol | Insiders | Value USD | VWAP |
|---|---|---|---|---|---|---|---|
| ACN | 2 | 3,200,889 | 246.22 | NONE | 2 | 1,757,190 | 15.95 |
| ASPE | 13 | 37,999,995 | 15.00 | NPB | 5 | 1,819,349 | 15.39 |
| BBTX | 2 | 12,000,000 | 16.00 | OCFC | 2 | 267,777 | 17.85 |
| CTEV | 11 | 3,356,212 | 23.69 | ROL | 2 | 99,913,331 | 34.59 |
| GOLD | 3 | 3,927,258 | 39.27 | SAMG | 2 | 348,694 | 10.44 |
| HBAN | 2 | 453,554 | 16.99 | SCQCU | 3 | 2,665,900 | 10.00 |
| LRN | 3 | 12,240,310 | 78.98 | TTMI | 2 | 1,342,810 | 89.52 |
| LYCA | 9 | 38,298,575 | 18.50 | | | | |

**What the composition shows (before any returns exist).** The rule as registered lets in several non-informative cases: ASPE (13 insiders at exactly 15.00) and SCQCU (a SPAC unit at exactly 10.00) look like IPO or SPAC allocations, not open-market conviction; "NONE" is not a ticker (will likely be unscoreable); ROL's 99.9M is two very large holders, not typical insiders. Signals are immutable and the registered criteria stand, so all 15 stay in the registered test. A mechanical sensitivity analysis (excluding symbol "NONE", 5-letter symbols ending in U or W, and whole-dollar VWAP with at least 3 insiders) was added to `evidence/insider_forward.json` as a reported number, not a criterion, on 2026-11-03 before any return existed. A cleaner rule would be a new source name with new signals; it is not started.
**Pace:** about 3 clusters a day, so 100 signals take roughly 5 to 6 weeks and the 21-day scoring pushes a verdict to January 2027 at the earliest. The unscoreable-share criterion (under 10%) is already at risk from "NONE" and the SPAC unit (2 of 15).
Routine: each morning `python -m tempo.insider <previous trading day>` (the SEC builds a day's index overnight; run any missed days in order), then `python -m tempo.ledger_score` and `python -m tempo.ledger`.

## 2026-11-03 (night): paper execution of the forward signals, pre-registered before it exists
Prompted by the owner asking why predictions are only written down and not traded on the paper account. Answer recorded: the ledger judges the idea cleanly; paper trading judges Tempo's plumbing and gives realistic-ish cost numbers, and is also the next step of the gate, so both are done. Protocol in `evidence/paper_run.json`: every claude_earnings_v1 signal (5-day horizon) and insider_cluster_v1 signal (21-day horizon), 0.5% of equity each, market orders at about 09:35 ET on the entry day and about 15:45 ET on the exit day, through the order door, skips and refusals counted with reasons, results compared with the ledger's returns for the same signals. Paper P&L is never an input to a strategy verdict (paper fills are optimistic and quotes delayed).

### 2026-11-03 (night): paper runner built (not yet run live)
`tempo/paper_run.py`: reads the ledger, trades every claude_earnings_v1 (5-day) and insider_cluster_v1 (21-day) signal on the paper account through the order door, 0.5% of equity each, market orders at 09:35 ET or later on the entry day and 15:45 ET or later on the exit day, skips and refusals recorded with reasons, missed entry days recorded and never traded late. 14 tests plus a 15-mutation check on a scratch copy (one boundary gap found and closed). Not yet exercised against the real broker: the first live run is the morning of 2026-11-04 with 25 entries; earlier modules each showed a surprise at their first live run (a stale P&L callback, a rejection code only on a different channel), so expect to find something. The planner for 2026-11-04 lists the 10 earnings and 15 insider signals; "NONE" and the SPAC unit are expected to be skipped (cannot qualify), IPO-priced names may lack history.

## 2026-11-03 to 04: code-quality pass (plan-to-friday.md, objectives 1 to 6)
Owner's instruction: make the current code the best it can be before adding features. What was done and what it found:
* **Verdict code made trustworthy.** `tools/golden.py` froze a data snapshot and the exact output of all seven runners (they match every number reported in this log). New end-to-end tests feed each runner pure random-walk data and require that none says PASS (mmr's "what does your pipeline report on nothing"). Four duplicated helpers consolidated into `tempo/reporting.py` with the golden outputs byte-identical afterwards.
* **Automatic checking.** GitHub Actions (private repo) runs ruff, the 609 offline tests and the mutation check on every push; first run green. Ruff's only real findings: unused imports and one unused variable in a live test; 22 identical B904 hits in command entry points were switched off with a stated reason.
* **First live run prepared.** `paper_run preflight` and `entries --dry-run [--as-of]`: the real broker and the order door's real checks, nothing sent or recorded. The tests exposed a wart (dry runs wrote orphan outcome records), fixed.
* **Coverage 77% to 89%.** The 11% left is command wiring (connect, run, print) covered by the live suite, plus refusal tests for every order tool proving they refuse before connecting.
* **Silent-fallback audit.** Seven broad exception handlers, none silent: each re-raises after cleanup, journals the error, or returns an explicit failed check with the reason. No `except: pass`.
* **Mutation tool.** `tools/mutate.py` and six per-module mutation files, run in CI. Its first run found a stale mutation (a pattern that no longer matched after a code change) and refused to count it as caught. One documented expected survivor (the DTD check in the insider parser is unreachable by real input).
* **Bugs the new tests caught this session in code written earlier today:** the insider collector's index URL lacked `edgar/` (caught by running it; the offline tests had not covered `process_day`, now they do); backslash-collapse in how my tooling writes files caused three corrupted source lines (caught by the compiler and tests each time; the lesson is to write files with the file tools, not heredocs, whenever escapes are involved).

### 2026-11-04 (review before the first live run): two real gaps in the paper runner found and fixed, test first
Found by re-reading `tempo/paper_run.py` for what could go wrong on its first contact with the broker, both on paths the earlier offline tests never exercised:
1. **Partial fills were forgotten.** A market order that only partly filled was cancelled and recorded as "not filled", leaving the filled shares held but untracked. Now the order is cancelled, the cancel is waited for, the FINAL state is journaled, and what actually filled is tracked and later exited (partial entries are flagged; a partly filled exit keeps its remainder tracked and retries).
2. **An exit could open the opposite position.** The exit quantity came from the paper journal, not the broker; if the account held less than recorded (or was on the other side), selling the recorded amount would not be an exit and the order door would treat it as an ordinary entry. Now the exit is capped at what the broker actually holds in the recorded direction; with nothing held it sends no order and closes the tracking with a note.
Six new tests (30 in the file) and seven new mutations; the mutation tool also flagged two of my mutation patterns as stale after the rewrite and one genuine survivor (the opposite-side case), which got its own test. The pre-registered protocol (`evidence/paper_run.json`) is unchanged; these are implementation details of executing it safely.

### 2026-11-10 (evening): two new forward sources pre-registered; multiplicity; IBKR news probed
- **Pre-registered before any code or signal:** `evidence/insider_opportunistic_forward.json` (officer/director purchases by non-routine insiders, Cohen-Malloy-Pomorski split, more signals per week than the cluster rule) and `evidence/earnings_reaction_forward.json` (drift after a 5%+ market-adjusted reaction to an out-of-hours 8-K item 2.02, liquid stocks only, longs and shorts). Why now: at 100 signals the cluster test can only detect large effects (about 2.4% a trade at a guessed 12% per-trade standard deviation), so the funnel needs volume. Constraint from the owner: no spending except a future VPS, so no paid data and no Claude API.
- **Multiplicity:** with four ledger sources running, new sources need t above 2.5 (Bonferroni, about 5% one-sided split four ways). The two earlier sources keep their registered t above 2.0; a pass of theirs is to be read with four sources in mind.
- **Real-money size fixed by the owner:** at most 20,000 USD. Costs for new sources are set for that size.
- **IBKR news (free, probed read-only on the paper account):** 8 providers by default (Briefing.com x2, Dow Jones x6); per-stock headlines up to 300 per request, current to the same day, article text available (about 4,500 characters). The start/end window of `reqHistoricalNews` does NOT filter correctly (it returned headlines from before the window); request without a window and filter by time ourselves.

### 2026-11-10 (night): both new sources built and live; a parser bug in insider_cluster_v1 fixed
- **Bug fixed (affects insider_cluster_v1 from now on):** the Form 4 flag for a pre-planned 10b5-1 trade is written `1` OR `true` (about 3% of Form 4s in the 2025q4 SEC data set use `true`/`false`). The parser only excluded `1`, so some pre-planned purchases were counted, against the registered rule ("not flagged aff10b5One"). Now both spellings are excluded. Signals already recorded are left as they are (append-only); the effect on them is not measured.
- **insider_opportunistic_v1 built:** routine index from the SEC data sets 2023q1 to 2025q4 (11,376 officers/directors with purchases; 44 routine for November 2026). The Form 4 cache now keeps each filing's officer/director owners; filings cached before 2026-11-10 lack them and cannot produce this source's signals. Runs in the morning job after the cluster source.
- **earnings_reaction_v1 built and run live the same evening (20:30 ET, reaction day 2026-11-10, within the registered "after the close of the reaction day"):** 196 out-of-hours item 2.02 events, 124 filtered (price or liquidity), 35 below the 5% threshold, 2 without a ticker, 1 short history; 34 signals recorded (11 long, 23 short). Events come from the SEC current-filings feed (items and acceptance time per filing); the daily index is not published until the night, too late for the evening job.
- **Scheduler:** the evening job now runs earnings_reaction, ledger_score and ledger, keeps going if one fails, commits, then alerts; it starts at 16:35 ET so the delayed close has settled.

### 2026-11-11 (04:30 ET): two fast-feedback sources pre-registered; six sources in parallel
- **Why:** the owner wants many strategies tested in parallel from now, inside a one-month VPS window, instead of waiting 21 days to start the next. Sources with a 5-day primary horizon give feedback four times faster.
- **Pre-registered before any code or signal:** `evidence/analyst_actions_forward.json` (Briefing.com upgrades/downgrades, free via IBKR, long/short, entry the session after the announcement) and `evidence/weekly_reversal_forward.json` (each week's 10 biggest market-adjusted losers long, 10 biggest winners short, S&P 500). Universe frozen in `evidence/universe_sp500_20261111.txt` (501 symbols).
- **Multiplicity:** six ledger sources run at once; these two need t above 2.7. Earlier sources keep their registered thresholds.
- **Feasibility measured:** 60 symbols took about 20 s for news and 20 s for daily bars, so the full universe costs about 6 minutes in the evening job; a few news requests time out (counted, not hidden).

### 2026-11-11 (evening): paper runner now also trades analyst_actions_v1 and short_volume_v1
- **Why:** to measure real execution cost and fill quality on the fastest-feedback sources (5-day horizon). Same sizing (0.5% of equity per signal) and timing as the other sources; no selection. Done before any of their signals was entered; ledger criteria untouched. Paper P&L still feeds no verdict.

### 2026-11-12 (night): measurement amendment, found by comparing the paper account with the ledger on day one
**Why.** The first full day of paper entries (28 orders, 2026-11-12) showed that the ledger scores a trade the runner cannot make. The ledger entered at the official open print and exited at the close; the runner enters at 09:40 ET (cron) and exits from 15:46 ET. Per trade, fill versus ledger open differed by -250 to +577 bps (mean +9, median -11). NVDA, downgraded to Neutral by Baird on 11/11 (target $200 against a $173.73 price) and then by eight more firms on 11/12 after the CEO's exit was announced: it opened 150.99 (-13%), the runner filled at 159.70, the stock closed 166.19. The ledger scored that short -10.1%, the executable price -4.1%. A ledger that cannot be reconciled with the account cannot be trusted by it.
**What changed (all before any verdict; only 1 to 3 signal days had scored at any horizon, so nothing is tuned to a result).**
1. **exec_v2 scoring** (`tempo/exec_score.py`): entry at the open of the 09:40 5-minute bar, exit at the open of the 5-minute bar 15 minutes before the close (15:45; 12:45 on early-close days), the same times the cron jobs use. Rows carry `method: "exec_v2"`. Earlier rows (no method) are kept, never rewritten, never counted: `Ledger.scores()` returns only exec_v2 unless asked for `method=None`. All signals are rescored under exec_v2 (history is available; the rule was fixed before looking at its results).
2. **Beta-adjusted excess return**: `direction * (stock return - beta * SPY return)`; beta is the trailing 60-day daily beta to SPY using returns that END strictly before the entry day, Blume-shrunk (2/3 raw + 1/3). The old benchmark subtracted the whole SPY move, which mis-hedges any stock whose beta is not 1 (a NVDA short against SPY).
3. **Fail closed**: fewer than 40 return days before the entry day, or a missing bar, means no score; the signal stays "waiting" and is counted as unscorable (the registered under-10%-unscorable criterion now applies to it). No guessed beta.
4. **analyst_actions_v1 keeps what the headlines said** (firms, ratings, targets, number of actions, target versus price) in each signal's features. The rule itself is unchanged (registered 2026-11-11); the data is for `tempo.autopsy` cells and for a later challenger, not for editing v1.
5. **insider_cluster_v1 retired from paper entries** (`NO_NEW_ENTRIES` in `tempo/paper_run.py`); its 31 open positions still exit on 2026-12-08, and the source keeps being logged and scored. Reasons: 5 of its first 48 signals had whole-dollar VWAPs (ASPE 15.00, BBTX 16.00, SCQCU 10.00, TRAD 10.00, OBIO 5.00: IPO or SPAC allocations, not informed purchases), and it held 57% of paper gross.
6. **claude_earnings_v1** has recorded nothing since 2026-11-03 (10 signals, one day, API spend not authorised). Treated as a closed pilot: it no longer counts toward the multiplicity denominator.
**What the new scoring showed immediately** (read-only run on the VPS against a scratch copy of the ledger, 102 scores in 2 min 20 s): insider_cluster_v1 5-day was +3.94% (14 signals, one day) under the old scoring and +0.38% (10 signals) under exec_v2. The difference is four signals, LYCA, BBTX, ASPE and SCQCU, which carried +15%, +8%, +8% and +1.5% in the old scoring: recently listed names with fewer than 40 days of price history, so they have no beta and are now unscorable. The apparent insider edge was the IPO pop. One day, 10 signals: not a verdict either way.
**Known limits of the amendment.** Beta from 60 daily returns is noisy (a shrunk beta of 3.7 appeared for TTMI); earnings-gap days inflate it. Not tuned; to be reviewed with more data, not before. Costs are still the flat per-source assumptions; the paper fills against the 09:40 bar are now the way to measure them. The 5-minute bar open is the price at 09:40:00; the cron fires at 09:40:45.
**Not done yet (said so, not forgotten):** volatility-scaled sizing (changes the order path: needs a dry run against the broker first), a 2010-2025 backtest of short_volume_v1 and earnings_reaction as a cheap kill filter (survivorship flatters long legs: a failed long leg is dead, a passing one proves nothing), and an analyst_actions_v2 challenger (to be registered through tempo.champion only after tempo.autopsy finds a cell).

### 2026-11-12 (night, later): independent research pass and plan v2
Sixteen questions framed independently of the day's discussion and searched (McLean-Pontiff decay, Hou-Xue-Zhang replication, Harvey-Liu-Zhu t > 3, PEAD by size, analyst-revision net returns, short volume and borrow-fee confound, insider opportunistic split, Chan news/no-news, Nagel VIX-conditioned reversal, LLM look-ahead, deflated Sharpe, always-valid sequential tests, fractional Kelly, PDT rule change, IBKR borrow and commission costs, Canadian FX and tax). Results, confidence tags, open gaps and the sequenced plan with kill rules are in `docs/plan-quant-v2.md`. Main consequences: (1) forward tests detect only large edges, so noise must fall (beta/sector-neutral book) and priors must come from history (cheap kill filters); (2) the 1 USD minimum commission caps live breadth at about 8 to 10 positions, so a selection layer is needed; (3) borrow fees confound both the short-volume and the options-skew signals, so shortability and fee must be logged before either is trusted; (4) news is best used as a classifier (news vs no-news moves), not as a speed signal. No rule was changed by this entry.

### 2026-11-12 (night, last): external review of plan v2, checked claim by claim
Accepted and written into `docs/plan-quant-v2.md`: mSPRT on daily mark-to-market incremental book returns with HAC standard errors for trade-level means (overlapping horizons break i.i.d.); Benjamini-Hochberg instead of Bonferroni for autopsy *nominations* only; news_split split into two separately registered tests with a sector-ETF residual filter; unambiguous skip-below-floor sizing; Tiered commission as the live cost model (0.0035 USD/share, 0.35 USD minimum, plus pass-through fees); C1 legs evaluated separately; C2 defined as the price reaction; delayed quotes cannot give a 09:40 spread. Not accepted as stated: the 4.50 USD real-time bundle (not found; the Canadian page lists 10 USD), and "point-in-time constituents eliminate survivorship bias" (membership is not prices; IBKR serves no delisted history). The review's FTP host was wrong (`ftp3`); the IBKR knowledge base and a live connection confirm `ftp2.interactivebrokers.com`, file `usa.txt`. Measured on that file: S&P 500 median borrow fee 0.41% a year, 2 of 501 names above 1%; ASPE 38%, LYCA 24.5%. Built: daily `ibkr_shortstock/` snapshot in `tempo.snapshots` (parse, refuse stale or truncated, one file per day; 852 tests). Fixed: the flaky order-door mutation survivor (explicit boundary examples; caught 3 of 3 runs). No signal rule was changed.

### 2026-11-13: second external review (structural events) saved in plan v2, section 4b
A second AI reviewer audited its own first answer. Saved with trust status: verified (SEC 2026-04-16 tender-period order, Russell June/December 2026 dates, IBKR Canada 0% on the first 10,000 USD of cash, T-bill about 4.2%), unchecked (SGOV yield, election fee and cutoff, Section 302(b)(3) mechanics) and flagged (SPAC yield contradicts itself between the two answers; the 15% SGOV withholding assumption may be wrong under IRC 871(k); the pasted EDGAR script is corrupted and uses a wrong endpoint). Decision: measure the structural events passively (event counts, daily price versus payout, Russell close on 2026-12-11); add borrow-fee features to the small-cap earnings sleeve; reject the trend-rotation idea on prior; no orders, no new live rules.

### 2026-11-13 (night): B4 registered, owner delegated the open choices
Owner said: take the best decisions for me. Resolved as the drafts recommended, BEFORE any collector exists and before any signal or return of these sources: move = close-to-close excess over SPY; headline = DJ-RTG, DJ-N, BRFG (BRFUPDN excluded), symbol as a whole word or in the provider's ticker tag, one- and two-letter symbols only via the tag or the forms (SYM) and $SYM; t bar 2.8 for both legs (eight-source family); sector residual fixed at 4%; sector map = GICS from the public S&P 500 constituents table mapped once to the 11 SPDR ETFs, frozen in `evidence/sector_map_20261113.csv` (501 of 501 universe symbols). Registered as `evidence/news_drift_forward.json` and `evidence/no_news_fade_forward.json` (drafts removed). Same day, also decided by the owner's delegation: sizing target risk 0.3% of equity per sigma20 move (stays a proposal constant until the sizing path is wired and dry-run on real signals), keep the 15:00 catch-up entry (late trades stay tagged and out of the stats), passwords not rotated by owner's choice (risk accepted by the owner). No rule of an existing source was changed.

### 2026-11-13 (night, later): B4 headline rule corrected before the collector ran
Probing the live feed for NVDA and A showed that headlines carry no ticker tag: the metadata `{A:800015:L:en}` is identical on every headline. The rule registered earlier tonight ("symbol as a whole word or in the provider's ticker tag") therefore referred to something that does not exist. Corrected in both evidence files, before any collector run and before any signal or return: a headline counts when the provider returns it for the company's contract id within the window (previous 16:00 ET to today's 16:00 ET). No symbol text matching. Consequence, stated honestly: "news" is liberal (peer-comparison stories attached to a company also count), which makes news_drift_v1 noisier and no_news_fade_v1 cleaner (a no-news move had no story at all). A failed news lookup is skipped and counted. Built `tempo.news_split` (both legs, evening job, 25th mypy module, 17 mutations all caught).

### 2026-11-13 (night): C2 history result, earnings bands dropped from paper entries
`python -m tempo.history_earnings report` (2011-2025, 7,923 measured events, current-constituent sample so long legs are flattered): large band mean gross 5-day drift -0.09% (CI -0.35% to +0.16%) against the 0.20% cost; small band +0.50% (CI +0.01% to +0.99%) against 0.60%; small long +0.08% (killed), small short +0.86% (not killed; survivorship hides bankrupt shorts, and borrow on small caps is the open question). Plan rule: drop a band whose gross drift is below its cost. Applied: `earnings_reaction_v1` and `earnings_reaction_small_v1` added to `NO_NEW_ENTRIES` in `tempo/paper_run.py` (open positions still exit; both sources keep being logged and scored forward, which is their registered test, unchanged). The small band's short leg is the one thing to watch in forward data, with borrow fee as a feature. No registered rule was edited.

### 2026-11-14 (night): C1 history result, short_volume_v1 dropped from paper entries
`python -m tempo.history_shortvol report` (FINRA consolidated short volume, 2018-08 to 2025, 1,845 signal days, 10 per side per day, current-constituent bars: 3,680 candidates had no IBKR bars): long leg mean gross 5-day drift +0.01% (CI -0.09% to +0.12%), short leg +0.06% (CI -0.04% to +0.16%), both against the registered 0.20% cost with intervals that agree. Survivorship flatters long legs and hides bankrupt shorts, but a flattered long leg that still earns nothing is dead. Plan rule: drop the source when both legs fail. Applied: `short_volume_v1` added to `NO_NEW_ENTRIES` in `tempo/paper_run.py`; open positions still exit, logging and forward scoring continue (the registered test, unchanged). It also drops out of the multiplicity count for any future source. No registered rule was edited.


### 2026-11-16 (night): owner decision, history first; fast-track protocol frozen BEFORE any run
Owner: the VPS (about 15 to 20 USD a month) cannot be paid until May for a verdict that may be "no", finance may not be a factor by then, and a result is wanted within a week; has a GPU and can train models. Decision: Workstream F in `docs/plan-quant-v2.md` (history verdicts for the frozen-rule sources, one GPU model under a strict protocol, a book of survivors or an honest "no book", README "Run the strategy", VPS cancel-or-keep, all by Friday 2026-11-20). The protocol (frozen rules, hypothesis list, data window ending 2025-12-31 with 2026 kept as holdout, 2023/2024 validation and 2025 test touched once, costs and a 1.5x stress, KILL and FORWARD thresholds, GPU rules, Benjamini-Hochberg) is written in that section before any bar was pulled or any test run. Said plainly to the owner: a week of forward data cannot give a verdict; history can kill but not confirm; the 120-day real-money gate is unchanged. Today's state for the record: paper account -1,147 CAD unrealized, 0 realized, every scored source slightly negative and none significant on 1 to 4 entry days.


### 2026-11-16 (night, later): GPU model dropped from the fast track
Owner: forget the GPU. Rules 2 and 8 of Workstream F now say no fitted model; hypothesis list H is the three frozen-rule sources (insider_cluster_v1, insider_opportunistic_v1, weekly_reversal_v1). Done before any bar was pulled. Where it runs: the bar pull on the VPS Gateway (Tuesday, once), everything else on the PC.


### 2026-11-17: Workstream F history verdicts, all three KILL (outcome B: no book)
`python -m tempo.history_report` on the PC from data copied off the VPS (reproduces the VPS run exactly). Test years 2023-2025, 5-session horizon, net of registered cost, frozen rules, no tuning. weekly_reversal_v1: 3,116 events, net -0.05% [-0.39%, +0.30%], t -0.27. insider_cluster_v1: 1,575 events, +0.22% [-0.46%, +0.90%], t 0.63, negative at 1.5x cost. insider_opportunistic_v1: 4,285 events, +0.04% [-0.45%, +0.54%], t 0.17. Rule 7 KILL for all three; none reaches the FORWARD bar (t 2.8). Limits: current-constituent bars (442 and 737 insider signals had no bars), so long legs are flattered and the true numbers are likely worse; pre-2023-04 Form sets cannot exclude 10b5-1 trades. Same day: the live insider_opportunistic_v1 now skips late or mistyped Form 4 purchases instead of raising HistoryMissing (robustness only: it removes signals that were never actionable and changes no qualifying one; commit 9efd81f). B4 first evening: 15 news_drift_v1 and 1 no_news_fade_v1 signals recorded, after two EDGAR 8-K timeouts in the run (bounded retry added). Gateway: the 00:55 full-login restart worked and the 23:59 autorestart logged in cleanly afterwards (one night, consistent with the token theory, not proof). Remaining: README written; VPS cancel-or-keep is the owner's call by 2026-11-20.


### 2026-11-17 (night): research read, Workstream G frozen and run: all four ETF trend rules NO
Read first (web, secondary sources, check primaries): Deflated Sharpe (Bailey and Lopez de Prado 2014); Chen-Velikov 2023 (204 anomalies, 93% net decay); Novy-Marx-Velikov (turnover under 50% a month survives costs); Martineau "Rest in Peace PEAD" (drift only in microcaps with analyst coverage; a 2020-24 small-cap thesis loses significance after costs); Hurst-Ooi-Pedersen (century of trend following); Morningstar (trend funds -2.3% a year, 3 years to Aug 2025); Brazil (97% of persistent day traders lose) and Taiwan (under 1% repeat profit). No audited live record of retail LLM-built strategies was found: the useful role of an LLM is coding and text extraction, not prediction. Protocol G frozen in plan v2 before any run (N = 4, fixed textbook parameters, 2008-2025, 5 bps a side, 60/40 benchmark, 2026 holdout). `python -m tempo.history_trend`: G1 SMA200 Sharpe 0.58, CAGR 6.1%, maxDD -29.6%; G2 12-1 0.57, 6.4%, -30.1%; G3 dual top-3 0.52, 7.9%, -39.8%; G4 blend 0.60, 6.3%, -29.2%. Benchmarks: SPY 0.62, 11.0%, -51.9%; 60/40 0.71, 8.1%, -33.8%. All four NO (none reaches the 60/40 Sharpe; G3 also fails the drawdown test). Trend cut the 2008 and 2022 drawdowns but gave up return. Candid limits: cash earns 0 in the protocol, which handicaps rules that sit in cash (a T-bill-yield version would be a NEW hypothesis, counted as N = 5, not a re-run); 60/40 benefited from 2008-2025 bond returns that may not repeat; the Deflated Sharpe passes are weak because the four trials are highly correlated. 12 tests.


### 2026-11-17 (night): reference-repo audit (breadth read, not line by line)
Cloned into `Trading/reference/`: edgartools, machine-learning-for-trading, alphalens-reloaded, TradingAgents, ai-hedge-fund (the other 17 were already there). Read READMEs, MMR's `docs/` (STRATEGY_EVALUATION, RESEARCH_LOG, MONITORING), ib-gateway-docker's restart options, ThetaGang's stage pipeline, pysystemtrade's intro, edgartools' `entity_facts.py` (point-in-time mode confirmed in code, not run). Findings: (1) MMR independently reached our result: every armed strategy failed honest evaluation (flagship backtest Sharpe 3.46, deployable out-of-sample +0.097%), long-only momentum walk-forward Sharpe 0.71 vs 0.94 for an equal-weight book, price-derived signals cap near 0.5 gross, two thirds lost to costs, slower rebalancing beat fresher signals. Its tools worth copying: a null-market control (run the pipeline on data with no edge), PBO, an equal-weight benchmark, a gauntlet that refuses to arm an unverified strategy, `mmr verify` preflight. (2) ib-gateway-docker exposes `TWS_COLD_RESTART` and `RELOGIN_AFTER_TWOFA_TIMEOUT` (IBC 3.19+): a native alternative to our nightly container restart; our compose settings were not checked. (3) ThetaGang: SQLite state and execution tracking, dry-run, SGOV cash sweep, and bounded "external decision providers" that may only scale target weights within limits: the safe place for an LLM in the loop. (4) pysystemtrade: trend Sharpe comes from breadth (38+ instruments). No repo has audited live profit from an AI agent.


### 2026-11-17 (late night): N4a news history on FNSPID, all six trials KILL or NO VERDICT
Protocol frozen in plan v2 before any join; two amendments, both before any return was seen: (1) 99% of archive rows are date-only (00:00:00 UTC), so a date-only headline counts for the first session on or after its date (no look-ahead: entry is the next open); (2) the archive has no headline after 2020 for symbols with bars, so the test years moved from 2022-2023 to **2019-2020**, touched once. 659,265 headlines (2016-2020), 2,206 symbols with bars, events are liquid >=5% excess moves, earnings days excluded where the 8-K list reaches back (76,034 kept as `earnings_unknown_kept`), entry next open, exit 5 sessions, net of 0.20%.
Result (net mean, 95% interval, t): news_any +0.07% [-0.71%, +0.85%] t 0.18 (1,413 events; 2019 +0.19%, 2020 -1.01%); news_substantive +0.20% [-0.59%, +1.00%] t 0.50; news_analyst -0.20% t -0.35; no_news_fade +0.06% [-0.77%, +0.90%] t 0.15; news_press_release 0 events and news_filing 3 events (NO VERDICT: labels almost never occur in this archive). Benjamini-Hochberg: none. Placebo (headline dates shifted +-30 days): KILL for every trial, so the pipeline does not manufacture edges. Nothing is near the t 2.8 bar, and every positive mean is below the 0.20% cost-scale noise of its interval.
Limits: current-constituent bars; older and shorter period than planned and includes the 2020 crash; archive thins for small names; headline time is the provider's. This kills headline-conditioned continuation and fade on large liquid names in 2019-2020. It says nothing about 2021 onward, which only the live B4 collector can answer. N4b (8-K item types) not run: it needs its own direction rule frozen first.


### 2026-11-17 (night, later): Workstream M, cross-sectional ML ranking and re-tests: no edge, no model beats the placebo
Owner asked for the model to decide and for the earlier tests to be redone properly. Protocol M1-M10 frozen in plan v2 before any fit. Panel: 1.5M liquid stock-days, 1,644 symbols, 2019-01 to 2025-12-22, 18 rank-normalised features (price, volume, beta, 4 insider-purchase features), label = 5-session forward excess return from the next open, beta-hedged scoring as exec_v2. Purged expanding-window walk-forward, test 2022-2025, one fit per fold, fixed hyperparameters, books of the top and bottom K (K <= 50) at 0.20% per trade, Newey-West lag 6. Label alignment checked against raw bars to the last digit.
Result: **no book passes; every net mean is at or below zero.** LightGBM long-short -0.27% [-0.45%, -0.09%], long-only -0.46%; ridge long-short -0.25%; reversal_rank long-short -0.06% (the best, still a KILL). Placebo (permuted labels) -0.22% = minus the cost, as it must. Rank IC: LightGBM +0.0027 (t 0.32), ridge +0.0090 (t 1.13), reversal +0.0095 (t 1.40), placebo +0.0001. The model had no usable signal in this feature set, and the plain reversal beat it. Core run (563 symbols picked independently of insider signals, M10): same picture, ridge long-short -0.12%, IC +0.0142 (t 1.37). Gross edges (net plus 0.20%) are at most +0.14% for the best book: below the cost.
R1 re-test, weekly_reversal_v1 on the 2,196-symbol universe (was 563), test 2023-2025: net +0.20% [-0.33%, +0.72%], t 0.73, KILL (before: -0.05%, t -0.27). It improved with a wider universe but is nowhere near the t 2.8 bar. R2 unchanged (insider signals with no bars cannot be recovered with free data).
Bug found and fixed in the report code: `bh_flags` was two-sided and marked significantly NEGATIVE books as passing; now one-sided (verdicts were KILL either way). Limits: today's constituents; daily bars only; borrow not modelled; the main-run universe is partly selected on future insider activity (M10 checks it); features limited to price, volume and insider purchases (no point-in-time fundamentals, no intraday, no news after 2020), and 2022 trains on only 3 years.


### 2026-11-23: Workstream H, cash-yield trend (G5) and put-write (G6): both NO
Protocol frozen and committed first (plan v2, Workstream H, commit 238ef4f); data amendment stated before the run: no IBKR Gateway in this session, so the G universe was re-pulled as Yahoo adjusted closes plus FRED DTB3 and `^PUT`. Sanity check on the unchanged G rules before any H number: Sharpe 0.59 / 0.60 / 0.55 / 0.62 against IBKR 0.58 / 0.57 / 0.52 / 0.60; SPY and 60/40 identical; every G verdict still NO.
Result (2008-2025, net, N = 6 trials): **G5** (G4 blend, idle cash earns T-bill) Sharpe 0.63, CAGR 6.7%, max drawdown -27.2%, Deflated Sharpe 0.99, passes every check except one: 60/40 Sharpe is 0.71. Cash yield added about 0.01 Sharpe, because the vol-sized trend book is rarely much in cash, so the 0% cash handicap in G was not what held the rule back. **G6** (`^PUT` less 0.50% a year) Sharpe 0.43, CAGR 6.2%, max drawdown -37.3%, Deflated Sharpe 0.92: fails four of six checks; no better than SPY per unit of risk after the drag, as predicted in rule 5. Sharpe over cash (information only): G5 0.52, G6 0.35, SPY 0.56, 60/40 0.60.
Reading: G5 is the closest thing to a candidate so far (smaller drawdown than 60/40 and SPY, positive in every sub-period) but it buys that with lower return, and a 60/40 portfolio beats it per unit of risk. No rule is edited; no trial is removed. Limits as registered. Code: `tempo/history_cash.py`, `python -m tempo.history_cash <data dir>`; `history_trend.backtest` gained an optional `cash_daily` (default unchanged, G numbers identical).


### 2026-11-23 (later): Workstream X, gold and crypto trend: all three NO under the frozen rules; crypto trend beat buy and hold on Sharpe but not on drawdown
Protocol frozen and committed first (plan v2, Workstream X, commit c61cf36). Data: Yahoo adjusted closes to 2025-12-31 (GLD as the gold proxy, not spot XAUUSD), FRED DTB3 for cash. Costs 5 bps (GLD) and 10 bps (crypto) a side, 3x stress. N = 3.
Result, net: **X1** GLD SMA200 Sharpe 0.52, CAGR 6.4%, max drawdown -35.3% against buy and hold 0.59, 9.1%, -45.6%; negative in 2013-2018; fails five of six checks. Gold trend lowers drawdown a little and gives up Sharpe and return: no. **X2** BTC SMA100 (2015-2025) Sharpe 1.31, CAGR 72.0%, max drawdown -63.9% against buy and hold 1.10, 66.5%, -83.4%; positive in all three sub-periods (+87.8% / +125.7% / +28.5%); Deflated Sharpe 1.00; Sharpe 0.40+ at 3x cost; fails ONE check: drawdown is 77% of buy and hold's, the bar was 75%. **X3** BTC+ETH 90-day momentum (2018-03 to 2025) Sharpe 0.90, CAGR 37.3%, max drawdown -62.9% against 0.70, 27.5%, -83.0%; Deflated Sharpe 0.95 at the threshold's edge; also fails the drawdown check (76%).
Verdict stays NO; no threshold is adjusted after seeing the numbers. Reading: crypto trend is the first thing in this project that beats its own buy-and-hold on Sharpe after costs with every sub-period positive, but a -64% drawdown is still not a book anyone should size up, the sample is one boom-and-bust structure of two hindsight-selected coins, and the whole result rides on 2015-2021. It is a candidate for a NEW registered hypothesis (counted, N = 4): a volatility-targeted X2, which the frozen X2 cannot be changed into. Limits as registered (GLD not spot, daily bars, no funding or borrow, assumed costs, drift rebalancing free). Code: `tempo/history_xc.py`, `python -m tempo.history_xc <data dir>`; 5 tests.


### 2026-11-23 (night): Workstream Y, X4 PASS, X5 ROBUST, Y1 PASS by the frozen rule but flattered; protocol committed first (0a23224)
Global trial counter 12; Deflated Sharpe at N = 11 return-producing rules. Same data sources as X (Yahoo adjusted closes, FRED DTB3), 2026 untouched.
**X4** (BTC, 100-day SMA signal, position sized to 40% annual vol, 0.10 weight band, no leverage, 10 bps a side): net Sharpe 1.38 against BTC buy and hold 1.10; CAGR 51.8% (B&H 66.5%); max drawdown -38.6% (B&H -83.4%); sub-periods +60.2% / +80.4% / +26.3%; Deflated Sharpe 1.00; passes all seven frozen checks, including the 45% drawdown cap and Sharpe >= 0.40 at 3x cost. Diagnostics (information only, no criterion): Sharpe over cash 1.33 against 1.07 for buy and hold; average weight 0.43, invested 59% of days, about 23 weight changes a year; 2022-2025 alone CAGR 26.3%, drawdown -26.6%. The sizing did what it was meant to do: it cut the drawdown from -64% (X2) to -39% and kept the Sharpe. Cost of that: X4 was designed after seeing X2 miss on drawdown, so it is a second look at the same coin and signal; the trial counter and the 11-trial Deflated Sharpe carry that, and X5 is the check that the signal is not a lucky parameter.
**X5** (disclosed grid, 8 cells): X2 SMA 50/100/150/200 net Sharpe 1.46 / 1.31 / 1.37 / 1.23; X3 momentum 30/60/90/120 days 1.14 / 1.07 / 0.90 / 0.96. Every cell beats its buy and hold (BTC 1.10, BTC+ETH 0.70) and the minimum is 0.90: **ROBUST**. Within BTC and ETH the trend result does not depend on the exact lookback.
**Y1** (16 assets, risk-sized, monthly, point-in-time entry): net Sharpe 0.95, CAGR 3.1%, max drawdown -6.5%, sub-periods +1.9% / +1.7% / +5.1%; 60/40 Sharpe 0.71, 8.1%, -33.8%; equal weight 0.61, 7.4%, -37.0%. All six frozen checks pass, so the verdict is **PASS under the frozen rule**. Reading, and why this is not a result to trade: the book is mostly cash (mean invested fraction 0.39, annual volatility 3.3% against 12% for 60/40), so a raw Sharpe that counts the T-bill yield is flattered. Over cash the Sharpe is 0.55, below 60/40's 0.60 and equal weight's 0.51 is not far behind. CAGR 3.1% is 1.8 points above cash. Scaled to 60/40 volatility (3.6x leverage, information only and not tradable as is) it would give about 7.4% with a -22% drawdown against 60/40's 8.1% and -34%: a smoother ride, not more money. The criterion (raw Sharpe against 60/40) was registered before the run and is not edited; it is the weak spot. A follow-up Y1b with an excess-Sharpe test and an equal-risk comparison must be registered as a NEW trial (N = 13) before any run.
Limits as registered: two hindsight-selected coins, one path, assumed costs, daily bars, crypto exposure through ETFs and spot not yet verified on the paper account. Code: `tempo/history_y.py`, `python -m tempo.history_y <data dir>`, 4 tests.


### 2026-11-23 (night, later): Y1 closed, Y1b not run; Gateway probe written
Y1 is closed as "not a candidate". The planned Y1b (excess-Sharpe and equal-risk test) was NOT registered or run: the diagnostics above already show Sharpe over cash 0.55 against 60/40's 0.60, so a new test would add a trial to the counter (it stays at 12) for an answer already seen. `tempo/probe_assets.py` written (read-only, no order path, 4 tests) so the first thing X4 needs, whether this paper account can trade BTC at all, is answered by one command on a machine with the Gateway. Not run here (no Gateway in the container).

### 2026-11-23 (night, later): Workstream Z frozen before any Z number (owner "approve, freeze it")
Protocol written into plan v2 first (Workstream Z): X4 rule unchanged on ETH, LTC, BCH (Z1a-c), turn-of-month on SPY (Z2), USMV against SPY (Z3), plus a no-verdict independence diagnostic (Z0). N goes from 12 to 17 when the five trials run. Before the freeze: read-only Paxos probe (ETH, LTC, BCH qualify; AVAX error 200; LINK and SOL qualify but are not added), Yahoo and FRED data re-pulled with date ranges checked only, and the unchanged X4 reproduced to the logged numbers (Sharpe 1.38, CAGR 51.8%, max drawdown -38.6%). No Z return has been computed.

### 2026-11-23 (night, later): Workstream Z result, all five trials NO; N = 17
Protocol commit 76ff992, runner commit ed26564, both before the run; one run, no rule or threshold changed. `python -m tempo.history_z data/z` (6 tests). Net, Deflated Sharpe N = 16.
- **Z1a ETH** (X4 rule, from 2018-11-09) Sharpe 0.99, CAGR 33.1%, max drawdown -49.3%, sub-periods +91.2% / -2.3% / +26.2%; buy and hold 0.87 / 44.6% / -79.4%. Fails three checks: Deflated Sharpe 0.91, drawdown 49% against the 45% cap, one negative sub-period. Closest of the batch.
- **Z1b LTC** (from 2015-09-17) Sharpe 0.71, CAGR 22.5%, max drawdown -42.7%, subs +37.9% / +38.5% / -3.6%; buy and hold 0.81 / 37.9% / -93.5%. Fails: below buy and hold on Sharpe, Deflated Sharpe 0.78, last sub-period negative.
- **Z1c BCH** (from 2018-11-09) Sharpe 0.55, CAGR 15.0%, max drawdown -48.1%; buy and hold 0.51 / 0.6% / -94.2%. Fails: Sharpe under 0.60, Deflated Sharpe 0.57, drawdown.
- **Z2 turn-of-month SPY** (2000-2025, invested 19% of days) Sharpe 0.39, CAGR 2.9%, max drawdown -18.3%, positive in all three sub-periods; SPY 0.50 / 8.0% / -55.2%. Fails: Sharpe below SPY, Deflated Sharpe 0.47, Sharpe 0.39 at 2x cost.
- **Z3 USMV against SPY** (2012-2025) Sharpe 0.87, CAGR 11.5%, max drawdown -33.1%; SPY 0.91 / 14.8% / -33.7%. Fails the Sharpe check by 0.04; drawdown is shallower by 0.6 points only.
- **Z0 (no verdict).** Correlation of daily returns with X4: ETH 0.62, LTC 0.54, BCH 0.54 (the other coins move with BTC, so even a pass would add little); turn-of-month 0.05, USMV 0.08, SPY 0.11. Inverse-volatility blend Sharpe with X4: ETH 1.17, LTC 1.12, BCH 0.99, TOM 1.16, USMV 1.31, SPY 1.37 over the common window. Z5 never triggered because nothing passed.
Reading: the X4 rule does not transfer cleanly to other coins (ETH is close, LTC and BCH are not), which is what a one-path hindsight-selected result predicts; the independent sleeves (TOM, USMV) are independent but have no edge. X4 remains the only candidate. Nothing new goes to a paper trade. Z1a ETH was the closest miss; re-running it with tweaks would be a new trial and is not done.

### 2026-11-28: Workstream W result, all three NO; N = 20
Protocol commit 5066e84 before any W return. Runner `tempo/history_w.py` written after the freeze (7 tests, 10 mutations caught), run once, no rule or threshold changed; the runner was not committed before the run. `python -m tempo.history_w data/w`. Net, through 2025-12-31, Deflated Sharpe N = 19. No VIX or VIX3M close missing on a SPY day since 2008.
- **W1 VIX term filter on SPY** (2008-2025, invested 90%) Sharpe 0.57, over cash 0.48, CAGR 7.4%, max drawdown -34.7%; SPY 0.62 / 0.56 / 11.0% / -51.9%. Fails: Sharpe over cash below SPY, Deflated Sharpe 0.76.
- **W2 sector momentum** (2001-2025) Sharpe 0.54, over cash 0.45, CAGR 8.9%, max drawdown -45.5%; nine sectors equal weight 0.57 / 0.47 / 9.1% / -52.5%; SPY 0.53 / 0.44 / 8.8% / -55.2%. Fails: below equal weight on Sharpe over cash, Deflated Sharpe 0.75.
- **W3 gold vs real yields** (2008-2025, invested 53%) Sharpe 0.53, over cash 0.43, CAGR 6.2%, max drawdown -38.6%; GLD 0.59 / 0.51 / 9.1% / -45.6%. Fails: Sharpe over cash below GLD, Deflated Sharpe 0.71.
Reading: all three cut the drawdown and none was paid for it; each made less per unit of risk than simply holding. Nothing goes to a paper trade. The global counter is at 20; any further trial needs the owner's explicit decision.

### 2026-11-28: data fix, borrow terms were missing from most signals (no rule changed)
The evening job (16:35, 18:00 ET) recorded signals before the 19:15 job had downloaded IBKR's stock-loan file, so those signals say `borrow_known: false`, and `short_volume` never logged borrow at all. The A3 rule (a short with 0 shares available is left out of the verdict) therefore could not apply to them. Fix: the evening job downloads the file first (one copy per day, so the late job's sources now read that earlier copy too), and `short_volume` logs borrow terms. The A3 rule is unchanged. It applies to signals recorded after the fix is deployed; earlier signals stay as recorded, nothing is backfilled.
