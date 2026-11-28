# Audit of nine public repos as strategy sources (2026-11-28)

**Question.** How relevant is each to Tempo (US stocks, ETFs and BTC, daily data, free sources, long-only mostly, IBKR paper, public repo)?

**Method.** Four subagents read the repos through the GitHub API and the web. Nothing was cloned, installed or executed; none of the strategies were run. Scores are judgment, 0-5. **[checked]** = re-read a second time from source; everything else is a single reading.

## Verdicts

| Repo | Relevance | Quality of evidence or method | Maintenance | Licence | Verdict |
|---|---|---|---|---|---|
| [OpenSourceAP/CrossSection](https://github.com/OpenSourceAP/CrossSection) | 4 | 5 | 4 | code GPL-2.0, data CC-BY-4.0 | **Use** as an evidence filter |
| [stefan-jansen/machine-learning-for-trading](https://github.com/stefan-jansen/machine-learning-for-trading) | 4 | 4 | 4 | MIT | Skim; read the evaluation chapters |
| [Kryhr/26-quant-trading-skills](https://github.com/Kryhr/26-quant-trading-skills) | 4 | 3 | 1 | MIT | Borrow ideas |
| [tradermonty/claude-trading-skills](https://github.com/tradermonty/claude-trading-skills) | 3 | 2 | 5 | MIT | Borrow ideas, do not install |
| [pst-group/pysystemtrade](https://github.com/pst-group/pysystemtrade) | 2 | 4 | 4 | GPL-3.0 | Skim for sizing and risk |
| [paperswithbacktest/awesome-systematic-trading](https://github.com/paperswithbacktest/awesome-systematic-trading) | 2 | 1 | 3 | none | Skip for ideas |
| [wilsonfreitas/awesome-quant](https://github.com/wilsonfreitas/awesome-quant) | 2 | 1 | 5 | none found | Skim for tools only |
| [je-suis-tm/quant-trading](https://github.com/je-suis-tm/quant-trading) | 2 | 1 | 1 | Apache-2.0 | Skip |
| [freqtrade/freqtrade-strategies](https://github.com/freqtrade/freqtrade-strategies) | 1 | 0 | 3 | GPL-3.0 | Skip (warnings only) |

## Findings

**CrossSection.** 212 published stock predictors, portfolio returns free (rebuilding them needs paid WRDS). Published work says the edge shrinks: McLean and Pontiff find returns 58% lower after publication; Chen and Velikov find the average long-short anomaly nets about 4 bps a month after costs. Candidates for long-only large caps: cash-based operating profitability, gross profitability, one-year share issuance, residual momentum, 52-week high. Limits: Yahoo lacks many delisted stocks (survivorship), SEC XBRL history is short, and screening their returns spends the out-of-sample period, so the list must be registered first.

**machine-learning-for-trading.** Good evaluation discipline (Deflated Sharpe, multiple testing, purged splits, costs). It does not show an edge: reported ETF holdout Sharpe 1.31 did not beat equal weight (p = 0.92). Python 3.14 only, WSL2 on Windows.

**pysystemtrade.** Futures only. Worth reading: `systems/positionsizing.py`, `sysquant/estimators/vol.py`, `systems/buffering.py`, `systems/risk_overlay.py`. Trap **[checked]**: `sysquant/portfolio_risk.py` has a bare `except` that assumes zero correlation, which understates risk. Copying code would likely make Tempo GPL.

**Claude skills.** No malicious code or injection text found in what was scanned (partial reading: most of tradermonty's 74 skills were not read).
- tradermonty: `backtest-expert`'s script takes no out-of-sample result, Sharpe or trial count **[checked]**. `edge-candidate-agent` requires full-sample validation **[checked]**. `--llm-ideas-cmd` runs any command passed to it. `skill-idea-miner` reads `~/.claude/projects` logs. An example folder ships a `.claude/settings.json` that pre-allows Python scripts **[checked: file exists]**.
- Kryhr: Markdown only, sound advice, no code or tests, one author, 1 star.

**awesome-systematic-trading.** A funnel to a paid product **[checked]**; 84 strategy links listed alphabetically; claimed replication statistics have no method shown.

**je-suis-tm.** Look-ahead and no costs. Examples: position size from the future maximum price **[checked]**; a signal that reads the next candle **[checked]**.

**freqtrade-strategies.** Mostly intraday crypto. Rules that cannot fire or depend on price units **[checked: `PowerTower.py`, `HourBasedStrategy.py`]**; backtester ignores slippage.

## What this means for Tempo

- No repo hands over an edge.
- Cheap hardening from the failures seen: a test that signals up to day t do not change when later data is removed.
- Any new strategy idea is a new trial (counter is at 20) and needs an explicit decision.

## Not covered

Quantpedia, Carver's blog, the French and AQR data libraries (websites, not repos).
