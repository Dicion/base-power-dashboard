"""OpenEVSE charger: reading it, controlling it, and a pretend one for the demo.

Units and behaviour checked against firmware v6.0.0: amp is milliamps, power is
watts, temp is tenths of a degree C, session_energy is Wh, total_energy is kWh.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field
from typing import Any

import httpx

from .models import number

STARTING, NOT_CONNECTED, CONNECTED, CHARGING = 0, 1, 2, 3
SLEEPING = {254, 255}
FAULTS = {
    4: "Ventilation required",
    5: "Diode check failed",
    6: "Ground fault (GFCI) trip",
    7: "No ground",
    8: "Stuck relay",
    9: "GFCI self-test failed",
    10: "Too hot",
    11: "Too much current",
    14: "Relay did not close",
    15: "Cable sensor shorted",
    16: "Cable sensor missing",
    17: "Memory failure",
}
MIN_AMPS = 6
MAX_LIMIT_KWH = 200


@dataclass
class ChargerReading:
    ts: int
    state: int
    connected: bool
    kw: float = 0.0
    amps: float = 0.0
    volts: float | None = None
    pilot: float | None = None
    temp_c: float | None = None
    session_kwh: float = 0.0
    session_seconds: int = 0
    total_kwh: float | None = None
    # Which charger this is, to notice when it is a different one.
    device: str | None = field(default=None, compare=False)
    # What the controls show. Not history, so not stored per reading.
    max_amps: int | None = field(default=None, compare=False)
    paused: bool = field(default=False, compare=False)
    override_amps: int | None = field(default=None, compare=False)
    limit_kwh: float | None = field(default=None, compare=False)
    info: dict[str, Any] = field(default_factory=dict, compare=False)

    @property
    def starting(self) -> bool:
        """For some seconds after power-up it says "no car" without having looked."""
        return self.state == STARTING

    @property
    def charging(self) -> bool:
        return self.state == CHARGING

    @property
    def fault(self) -> str | None:
        return FAULTS.get(self.state)


class NotACharger(Exception):
    """Something answered, but not an OpenEVSE."""


class ControlError(ValueError):
    """A request the dashboard will not pass on to the charger."""


def base_url(address: str) -> str:
    address = address.strip().rstrip("/")
    return address if address.startswith(("http://", "https://")) else f"http://{address}"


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


class OpenEVSE:
    def __init__(self, address: str, username: str = "", password: str = "", transport=None):
        auth = (username or "admin", password) if password else None
        # The charger is a small device: one request at a time, no idle sockets.
        self.client = httpx.AsyncClient(
            base_url=base_url(address),
            auth=auth,
            timeout=10,
            limits=httpx.Limits(max_connections=1, max_keepalive_connections=0),
            transport=transport,
        )
        self._config: dict[str, Any] = {}
        self._config_at = 0.0

    async def close(self) -> None:
        await self.client.aclose()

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
            raise NotACharger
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


class MockCharger:
    """A pretend car that charges some nights and is charging now."""

    MAX_AMPS = 32

    def __init__(self) -> None:
        self.started = int(time.time()) - 5400
        self.paused = False
        self.amps: int | None = None
        self.limit: float | None = None
        self.energy = 10.4
        self.at = time.time()

    def past(self) -> list[tuple[int, int, float]]:
        midnight = (self.started - 6 * 3600) // 86400 * 86400 + 6 * 3600
        return [
            (midnight - n * 86400 + 1800, midnight - n * 86400 + 1800 + int(kwh / 7.4 * 3600), kwh)
            for n, kwh in ((26, 31.0), (21, 44.5), (17, 22.8), (12, 38.2), (8, 27.4), (3, 41.6))
        ]

    def kwh_between(self, start: int, end: int) -> float:
        """What the car took, for adding to the demo home's total."""
        total = 0.0
        for began, ended, kwh in [*self.past(), (self.started, int(time.time()), self.energy)]:
            overlap = min(end, ended) - max(start, began)
            total += kwh * max(0, overlap) / max(1, ended - began)
        return total

    def backlog(self) -> list[ChargerReading]:
        now = int(time.time())
        out, total = [], 4200.0
        for ts in range(now - 86400, now, 60):
            on = ts >= self.started
            kwh = max(0.0, (ts - self.started) / 3600 * 6.93)
            out.append(self._reading(ts, kwh if on else 0.0, on, total))
        self.energy = out[-1].session_kwh
        self.at = time.time()
        return out

    def _reading(self, ts: int, kwh: float, on: bool, total: float) -> ChargerReading:
        amps = float(self.amps or self.MAX_AMPS) if on else 0.0
        full = self.limit is not None and kwh >= self.limit
        flowing = on and not self.paused and not full
        kw = amps * 0.2166 if flowing else 0.0
        return ChargerReading(
            ts=ts,
            state=CHARGING if flowing else (254 if on else NOT_CONNECTED),
            connected=on,
            kw=round(kw, 2),
            amps=amps if flowing else 0.0,
            volts=240.0,
            pilot=float(self.amps or self.MAX_AMPS),
            temp_c=round(24 + (14 if on else 0) + math.sin(ts / 900), 1),
            session_kwh=round(kwh, 3),
            session_seconds=max(0, ts - self.started) if on else 0,
            total_kwh=round(total + kwh, 3),
            max_amps=self.MAX_AMPS,
            paused=self.paused,
            override_amps=self.amps,
            limit_kwh=self.limit,
            info={"wifi_dbm": -52, "uptime": 864000, "ground_faults": 0, "gfci_trips": 0,
                  "stuck_relays": 0, "firmware": "demo", "wifi_firmware": "demo",
                  "gfci_check": True, "ground_check": True},
        )

    async def fetch(self) -> ChargerReading:
        now = time.time()
        if not self.paused and (self.limit is None or self.energy < self.limit):
            self.energy += (now - self.at) / 3600 * (self.amps or self.MAX_AMPS) * 0.2166
        self.at = now
        return self._reading(int(now), self.energy, True, 4200.0)

    async def control(self, action: str, value: float | None = None) -> None:
        await self.fetch()
        if action in ("pause", "resume"):
            self.paused = action == "pause"
        elif action == "current":
            if value is None or not MIN_AMPS <= value <= self.MAX_AMPS:
                raise ControlError(f"The current must be {MIN_AMPS} to {self.MAX_AMPS} A")
            self.amps = None if value == self.MAX_AMPS else int(value)
        elif action == "limit":
            if value is None or not 1 <= value <= MAX_LIMIT_KWH:
                raise ControlError(f"The limit must be 1 to {MAX_LIMIT_KWH} kWh")
            self.limit = value
        elif action == "clear_limit":
            self.limit = None
        else:
            raise ControlError("Unknown action")

    async def close(self) -> None:
        return None
