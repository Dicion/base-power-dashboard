"""A pretend charger for the demo."""

from __future__ import annotations

import math
import time

from .base import CHARGING, NOT_CONNECTED, SLEEPING, Charger, ChargerReading, ControlError, Login
from .openevse import MAX_LIMIT_KWH, MIN_AMPS, OpenEVSE


class MockCharger(Charger):
    """A pretend car that charges some nights and is charging now."""

    id = name = "demo"
    controls = OpenEVSE.controls
    pause_ends_on_unplug = True
    every = 20
    MAX_AMPS = 32

    def __init__(self, forget_after: float | None = None) -> None:
        super().__init__(Login())
        # In a public demo, so that one visitor's clicks do not stay for the next.
        self.forget_after, self.touched = forget_after, 0.0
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
            state=CHARGING if flowing else (SLEEPING if on else NOT_CONNECTED),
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
        if self.forget_after and now - self.touched > self.forget_after:
            self.paused, self.amps, self.limit = False, None, None
        if not self.paused and (self.limit is None or self.energy < self.limit):
            self.energy += (now - self.at) / 3600 * (self.amps or self.MAX_AMPS) * 0.2166
        self.at = now
        return self._reading(int(now), self.energy, True, 4200.0)

    async def control(self, action: str, value: float | None = None) -> None:
        await self.fetch()
        self.touched = time.time()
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
