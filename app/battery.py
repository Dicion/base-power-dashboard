"""Battery size and state-of-charge estimate.

Base sends an exact charge percent only during an outage. On grid it sends
"backup hours at 750 W", which is the energy above the reserve divided by
0.75 kW, so the percent can be worked out from that and the battery size. The
method, sizes and 6.4% reserve come from jerrit/ha-base-power (MIT, see NOTICE).
"""

from __future__ import annotations

from typing import Any

ESSENTIAL_KW = 0.75
RESERVE_PERCENT = 6.4

SKU_KWH = {
    "GRO_SINGLE": 25.0,
    "GRO_DUAL": 50.0,
    "GRO_WALL": 20.0,
    "BASE1_SINGLE": 39.2,
    "BASE1_DUAL": 78.4,
}
MODEL_KWH = {
    ("GEN1", "SINGLE"): 25.0,
    ("GEN1", "DUAL"): 50.0,
    ("GEN1", "WALL"): 20.0,
    ("GEN3", "SINGLE"): 39.2,
    ("GEN3", "DUAL"): 78.4,
}


def capacity_kwh(info: dict[str, Any], override: float = 0) -> float | None:
    if override > 0:
        return override
    models = [(b.get("generation"), b.get("variant")) for b in info.get("batteries") or []]
    if models and all(m in MODEL_KWH for m in models):
        return round(sum(MODEL_KWH[m] for m in models), 1)
    return SKU_KWH.get(info.get("sku") or "")


def estimate_soc(essential_h: float | None, capacity: float | None) -> float | None:
    if essential_h is None or not capacity:
        return None
    percent = RESERVE_PERCENT + essential_h * ESSENTIAL_KW / capacity * 100
    return round(min(100.0, max(0.0, percent)), 1)
