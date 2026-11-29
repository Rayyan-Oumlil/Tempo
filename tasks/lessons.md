
## 2026-11-11: CI went red six pushes in a row
- Pattern: I ran pytest and ruff before pushing, but not `python tools/mutate.py`, which CI also runs. Editing a line a mutation targets makes it stale and CI fails.
- Rule: before any push that touches tempo/, run `python tools/mutate.py` (about 10 min) or at least the module's section; after pushing, check `gh run list --limit 1`. Never push again on a red CI without fixing it first.

## 2026-11-28: the X4 report check crashed on real log lines while its tests passed
- Pattern: the test wrote its own signal dict with a key (`on`) that the real record never has (`signal_on`); code and test agreed with each other, not with production.
- Rule: build log-record fixtures from the real producer (`asdict(X4Signal(...))`), and after deploying a reader of a log, run it once on the server's real file.
