"""Tesla Wall Connector, Gen 3: reading it over the home network.

Untested. Tesla publishes nothing about this. Addresses, units and states are from
the tesla-wall-connector library and the Home Assistant integration that uses it.
The Wall Connector has no local way to be controlled.
"""

from __future__ import annotations

import json
import re
import time
from typing import Any

from ..models import number
from .base import CHARGING, CONNECTED, FAULT, NOT_CONNECTED, STARTING, Charger, ChargerReading

STATES = {
    0: STARTING, 1: NOT_CONNECTED, 2: CONNECTED,
    4: CONNECTED,  # ready
    6: CONNECTED,  # negotiating
    7: FAULT,
    8: CONNECTED,  # finished
    9: CONNECTED,  # waiting for the car
    10: CHARGING,  # at a reduced rate
    11: CHARGING,
}


class TeslaWallConnector(Charger):
    id = "tesla"
    name = "Tesla Wall Connector"
    note = ("Gen 3 with Wi-Fi, read over your network. Tesla offers no way to control it from "
            "here. Reserve its address in your router.")
    timeout = 20  # It can take several seconds to begin an answer.

    _version: dict[str, Any] = {}

    async def _get(self, what: str) -> dict[str, Any]:
        response = await self.client.get(f"/api/1/{what}")
        if response.status_code == 404:
            raise self.not_mine()
        response.raise_for_status()
        # It sometimes writes nan, which is not JSON, or leaves off the last brace.
        text = re.sub(r":\s*nan\b", ":null", response.text, flags=re.IGNORECASE).strip()
        for attempt in (text, text + "}"):
            try:
                data = json.loads(attempt)
            except ValueError:
                continue
            if isinstance(data, dict):
                return data
        raise self.not_mine()

    async def fetch(self) -> ChargerReading:
        vitals = await self._get("vitals")
        if "evse_state" not in vitals or "vehicle_connected" not in vitals:
            raise self.not_mine()
        lifetime = await self._get("lifetime")
        if not self._version:
            self._version = await self._get("version")

        connected = vitals["vehicle_connected"] is True
        state = STATES.get(number(vitals["evse_state"]), CONNECTED if connected else NOT_CONNECTED)
        volts, amps = number(vitals.get("grid_v")), number(vitals.get("vehicle_current_a")) or 0.0
        total = number(lifetime.get("energy_wh"))
        serial = self._version.get("serial_number")
        return ChargerReading(
            ts=int(time.time()),
            state=state,
            connected=connected or state in (CONNECTED, CHARGING),
            # Right for a North American home, where the car gets 240 V on two wires. A
            # little current is measured even when nothing is charging.
            kw=(volts or 0.0) * amps / 1000 if state == CHARGING else 0.0,
            amps=amps if state == CHARGING else 0.0,
            volts=volts,
            temp_c=number(vitals.get("pcba_temp_c")),
            session_kwh=(number(vitals.get("session_energy_wh")) or 0.0) / 1000,
            session_seconds=int(number(vitals.get("session_s")) or 0),
            total_kwh=None if total is None else total / 1000,
            device=f"tesla:{serial}" if serial else None,
            info={"firmware": self._version.get("firmware_version"), "uptime": number(vitals.get("uptime_s"))},
        )
