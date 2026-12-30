"""OpenEVSE charger: reading it and controlling it.

Units and behaviour checked against firmware v6.0.0: amp is milliamps, power is
watts, temp is tenths of a degree C, session_energy is Wh, total_energy is kWh.
"""

from __future__ import annotations

import time
from typing import Any

from ..models import number
from .base import CHARGING, CONNECTED, Box, Charger, ChargerReading, ControlError, Login

MIN_AMPS = 6
MAX_LIMIT_KWH = 200


def parse_status(data: dict[str, Any], now: int | None = None) -> ChargerReading:
    state = int(number(data.get("state")) or 0)
    temp = number(data.get("temp"))
    return ChargerReading(
        ts=now or int(time.time()),
        state=state,
        connected=bool(data.get("vehicle")) or state in (CONNECTED, CHARGING),
        kw=(number(data.get("power")) or 0.0) / 1000,
        amps=(number(data.get("amp")) or 0.0) / 1000,
        volts=number(data.get("voltage")),
        pilot=number(data.get("pilot")),
        temp_c=None if temp is None else temp / 10,
        session_kwh=(number(data.get("session_energy")) or 0.0) / 1000,
        session_seconds=int(number(data.get("session_elapsed")) or 0),
        total_kwh=number(data.get("total_energy")),
        device=str(data.get("macaddress") or "") or None,
        info={
            "wifi_dbm": number(data.get("srssi")),
            "uptime": number(data.get("uptime")),
            "ground_faults": number(data.get("nogndcount")),
            "gfci_trips": number(data.get("gfcicount")),
            "stuck_relays": number(data.get("stuckcount")),
        },
    )


class OpenEVSE(Charger):
    id = "openevse"
    name = "OpenEVSE"
    tested = True
    controls = frozenset({"pause", "current", "limit"})
    pause_ends_on_unplug = True
    every = 20
    boxes = {
        "address": Box("Address", "192.168.1.50", required=True),
        "username": Box("User name", "Only if it has one"),
        "password": Box("Password", "Only if it has one"),
    }

    def __init__(self, login: Login, transport: Any = None):
        super().__init__(login, transport)
        if login.password:
            self.client.auth = (login.username or "admin", login.password)
        self._config: dict[str, Any] = {}
        self._config_at = 0.0

    async def _request(self, method: str, path: str, body: Any = None) -> dict[str, Any]:
        response = await self.client.request(method, path, json=body)
        response.raise_for_status()
        try:
            data = response.json()
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}

    async def _settings(self, fresh: bool = False) -> dict[str, Any]:
        if fresh or time.monotonic() - self._config_at > 3600 or not self._config:
            raw = await self._request("GET", "/config")
            # Just after power-up the firmware is blank and nothing here is right yet.
            ready = raw.get("firmware") != ""
            self._config = {
                "max_amps": int(number(raw.get("max_current_soft")) or 0) or None if ready else None,
                "firmware": raw.get("firmware"),
                "wifi_firmware": raw.get("version"),
                "gfci_check": raw.get("gfci_check"),
                "ground_check": raw.get("ground_check"),
            }
            self._config_at = time.monotonic()
            if not ready or self._config["max_amps"] is None:
                settings, self._config = self._config, {}
                return settings
        return self._config

    async def fetch(self) -> ChargerReading:
        status = await self._request("GET", "/status")
        if "state" not in status:
            raise self.not_mine()
        reading = parse_status(status)
        if reading.starting:
            return reading
        settings = await self._settings()
        reading.max_amps = settings["max_amps"]
        reading.info.update({k: v for k, v in settings.items() if k != "max_amps"})
        if status.get("manual_override"):
            override = await self._request("GET", "/override")
            reading.paused = override.get("state") == "disabled"
            reading.override_amps = int(number(override.get("charge_current")) or 0) or None
        if status.get("limit"):
            limit = await self._request("GET", "/limit")
            if limit.get("type") == "energy":
                reading.limit_kwh = (number(limit.get("value")) or 0) / 1000 or None
        return reading

    async def control(self, action: str, value: float | None = None) -> None:
        """Change the charger. Everything here ends by itself on unplugging."""
        if action == "limit":
            if value is None or not 1 <= value <= MAX_LIMIT_KWH:
                raise ControlError(f"The limit must be 1 to {MAX_LIMIT_KWH} kWh")
            body = {"type": "energy", "value": round(value * 1000), "auto_release": True}
            await self._request("POST", "/limit", body)
            return
        if action == "clear_limit":
            await self._request("DELETE", "/limit")
            return

        # An override replaces the previous one, so keep the half not being changed.
        now = await self._request("GET", "/override")
        amps = int(number(now.get("charge_current")) or 0) or None
        paused = now.get("state") == "disabled"
        if action == "pause":
            paused = True
        elif action == "resume":
            paused = False
        elif action == "current":
            # An override can exceed the charger's own limit, up to its hardware
            # maximum. That limit protects the wiring, so check it fresh, here.
            ceiling = (await self._settings(fresh=True))["max_amps"]
            if ceiling is None:
                raise ControlError("The charger did not report its current limit")
            if value is None or value != int(value) or not MIN_AMPS <= value <= ceiling:
                raise ControlError(f"The current must be {MIN_AMPS} to {ceiling} A")
            amps = None if value == ceiling else int(value)
        else:
            raise ControlError("Unknown action")

        if not paused and amps is None:
            if now:
                await self._request("DELETE", "/override")
            return
        body: dict[str, Any] = {"auto_release": True}
        if paused:
            body["state"] = "disabled"
        if amps is not None:
            body["charge_current"] = amps
        await self._request("POST", "/override", body)
