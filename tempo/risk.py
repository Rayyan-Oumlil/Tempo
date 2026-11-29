"""Position sizing from risk rules. Pure functions: no IBKR, no I/O except load_rules."""
from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path

RULES_FILE = Path(__file__).resolve().parents[1] / "rules.json"


@dataclass(frozen=True)
class RiskRules:
    risk_per_trade_pct: float  # max loss if the stop is hit, as % of equity
    max_position_pct: float  # max position value, as % of equity
    max_daily_loss_pct: float  # no new entries once the account is down this much today, as % of start-of-day equity
    max_gross_pct: float | None = None  # all positions together, long or short, as % of equity
    max_entries_per_day: int | None = None  # entry orders per New York day

    def __post_init__(self) -> None:
        if not 0 < self.risk_per_trade_pct <= 100:
            raise ValueError(f"risk_per_trade_pct must be in (0, 100], got {self.risk_per_trade_pct}")
        if not 0 < self.max_position_pct <= 100:
            raise ValueError(f"max_position_pct must be in (0, 100], got {self.max_position_pct}")
        if not 0 < self.max_daily_loss_pct <= 100:
            raise ValueError(f"max_daily_loss_pct must be in (0, 100], got {self.max_daily_loss_pct}")
        if self.max_gross_pct is not None and not self.max_gross_pct > 0:
            raise ValueError(f"max_gross_pct must be positive, got {self.max_gross_pct}")
        if self.max_entries_per_day is not None and self.max_entries_per_day < 1:
            raise ValueError(f"max_entries_per_day must be at least 1, got {self.max_entries_per_day}")


@dataclass(frozen=True)
class SizeResult:
    shares: int
    notional: float
    risk_amount: float  # loss if the stop fills exactly at the stop price
    limited_by: str  # "risk" or "position cap"


def load_rules(path: Path = RULES_FILE) -> RiskRules:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    keys = ("risk_per_trade_pct", "max_position_pct", "max_daily_loss_pct", "max_gross_pct", "max_entries_per_day")
    missing = [k for k in keys if k not in data]
    if missing:
        raise ValueError(f"{path}: missing {', '.join(missing)}")
    return RiskRules(float(data["risk_per_trade_pct"]), float(data["max_position_pct"]),
                     float(data["max_daily_loss_pct"]), float(data["max_gross_pct"]), int(data["max_entries_per_day"]))


def position_size(equity: float, entry: float, stop: float, rules: RiskRules) -> SizeResult:
    """Whole shares for a LONG trade. `equity`, `entry` and `stop` must share one currency."""
    if equity <= 0:
        raise ValueError(f"equity must be positive, got {equity}")
    if entry <= 0 or stop <= 0 or stop >= entry:
        raise ValueError(f"long trade needs 0 < stop < entry, got entry={entry} stop={stop}")
    by_risk = math.floor(equity * rules.risk_per_trade_pct / 100 / (entry - stop))
    by_cap = math.floor(equity * rules.max_position_pct / 100 / entry)
    shares = min(by_risk, by_cap)
    return SizeResult(
        shares=shares,
        notional=shares * entry,
        risk_amount=shares * (entry - stop),
        limited_by="risk" if by_risk < by_cap else "position cap",
    )
