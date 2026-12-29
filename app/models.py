from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

OUTAGE_STATES = {
    "offGridOutage",
    "offGridNoHomePower",
    "offGridOvercurrent",
    "offGridOvercurrentStandby",
}


@dataclass
class Reading:
    """One live observation. Times are Unix seconds; None means not reported."""

    ts: int
    state: str = "unknown"
    home_kw: float | None = None
    grid_kw: float | None = None
    battery_kw: float | None = None  # positive discharges, negative charges
    solar_kw: float | None = None
    voltage_v: float | None = None
    v_min: float | None = None
    v_max: float | None = None
    soc: float | None = None  # only when Base reports it, i.e. off grid
    backup_h: float | None = None
    essential_h: float | None = None
    wifi: dict[str, Any] = field(default_factory=dict, compare=False)
    generator: str | None = field(default=None, compare=False)


@dataclass
class Usage:
    """The rolling 24 hours: quarter-hour power, hourly energy, grid support."""

    quarters: list[tuple] = field(default_factory=list)  # ts, home_kw, backup_h, essential_h
    hours: list[tuple] = field(default_factory=list)  # ts, home, solar, export, cost
    support: list[tuple[int, int | None]] = field(default_factory=list)
    mix: dict[str, float] = field(default_factory=dict)


@dataclass
class Details:
    """Slow-moving facts, plus about a month of daily totals."""

    days: list[tuple] = field(default_factory=list)  # ts, home, solar, export, cost
    info: dict[str, Any] = field(default_factory=dict)


def number(value: Any) -> float | None:
    if value is None or value == "" or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def epoch(value: Any) -> int | None:
    """Unix seconds from an RFC 3339 UTC time."""
    if not isinstance(value, str) or not value:
        return None
    # Base sends up to nanoseconds, which fromisoformat rejects on older Pythons.
    whole = value.rstrip("Z").split(".")[0]
    try:
        return int(datetime.fromisoformat(whole + "+00:00").timestamp())
    except ValueError:
        return None
