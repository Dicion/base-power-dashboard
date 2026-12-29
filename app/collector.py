from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

import httpx

from .auth import AuthenticationError
from .config import Config
from .database import Database, IncidentTracker
from .ev import EVLog
from .ev_guard import Guard

USAGE_EVERY = 900
DETAILS_EVERY = 6 * 3600
RETRY_AFTER = 300
CHARGER_EVERY = 20


class Collector:
    """Polls each source on its own clock, so a slow or failing one holds up nothing."""

    def __init__(self, provider: Any, db: Database, config: Config, charger: Any = None,
                 ev: EVLog | None = None, guard: Guard | None = None):
        self.provider = provider
        self.db = db
        self.config = config
        self.charger = charger
        self.ev = ev
        self.guard = guard
        self.tracker = IncidentTracker(db, config.voltage_low, config.voltage_high)
        every = {
            "live": config.poll_interval_seconds,
            "usage": USAGE_EVERY,
            "details": DETAILS_EVERY,
        }
        if charger:
            every["charger"] = CHARGER_EVERY
        self.sources: dict[str, dict[str, Any]] = {
            name: {"every": seconds, "ok_at": None, "error": None, "lock": asyncio.Lock()}
            for name, seconds in every.items()
        }
        self._tasks: list[asyncio.Task] = []

    def start(self) -> None:
        self.tracker.resume(int(time.time()))
        if hasattr(self.provider, "backlog") and not self.db.latest():
            with self.db.together():
                for reading in (backlog := self.provider.backlog()):
                    self.tracker.observe(reading)
                self.db.save_readings(backlog)
        if self.ev and hasattr(self.charger, "backlog") and not self.ev.latest():
            with self.db.together():
                for began, ended, kwh in self.charger.past():
                    self.ev.add_past(began, ended, kwh, estimated=False)
                for reading in self.charger.backlog():
                    self.ev.observe(reading)
        self._tasks = [asyncio.create_task(self._run(name), name=name) for name in self.sources]
        if self.guard:
            self._tasks.append(asyncio.create_task(self._watch(), name="guard"))

    async def stop(self) -> None:
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)

    async def _watch(self) -> None:
        """Let the guard look at every new reading of the house or the car."""
        while True:
            await self.guard.wake.wait()
            self.guard.wake.clear()
            try:
                if await self.guard.step():
                    await self.poll("charger")
            except Exception:
                logging.exception("Unexpected error in the battery guard")

    async def _run(self, name: str) -> None:
        while True:
            await asyncio.sleep(await self.poll(name))

    async def poll(self, name: str) -> float:
        """Read one source now. Returns how long to wait before the next time."""
        source = self.sources[name]
        async with source["lock"]:
            try:
                await getattr(self, f"_{name}")()
                if self.guard and name in ("live", "charger"):
                    self.guard.wake.set()
                source["ok_at"], source["error"] = int(time.time()), None
                return source["every"]
            except Exception as exc:
                source["error"] = describe(exc, "The charger" if name == "charger" else "Base")
                logging.warning("%s poll failed: %s", name, source["error"])
                if not isinstance(exc, (httpx.HTTPError, AuthenticationError)):
                    logging.exception("Unexpected error in %s poll", name)
                if name == "live":
                    self.tracker.poll_failed(int(time.time()))
                elif name == "charger":
                    self.tracker.charger_failed(int(time.time()))
                return min(source["every"], RETRY_AFTER)

    async def _charger(self) -> None:
        reading = await self.charger.fetch()
        if reading.starting:
            return
        self.ev.observe(reading)
        self.tracker.charger(reading.ts, reading.state if reading.fault else None)
        self.db.put("ev_now", {
            "ts": reading.ts,
            "fault": reading.fault,
            "max_amps": reading.max_amps,
            "paused": reading.paused,
            "override_amps": reading.override_amps,
            "limit_kwh": reading.limit_kwh,
            "info": reading.info,
        })

    async def _live(self) -> None:
        reading = await self.provider.fetch_live()
        self.db.save_readings([reading])
        self.tracker.observe(reading)
        if self.guard:
            # A charging car on battery is worth noticing sooner.
            busy = self.guard.enabled and self.ev.latest().get("connected")
            normal = self.config.poll_interval_seconds
            self.sources["live"]["every"] = min(30, normal) if busy else normal
        self.db.put("device", {"wifi": reading.wifi, "generator": reading.generator})

    async def _usage(self) -> None:
        self.db.save_usage(await self.provider.fetch_usage())
        self.db.prune(self.config.history_retention_days)
        if self.ev:
            self.ev.prune(int(time.time()) - self.config.history_retention_days * 86400)

    async def _details(self) -> None:
        details = await self.provider.fetch_details()
        self.db.save_days(details.days)
        # Merge, so a failed billing or Wi-Fi call keeps the last known values.
        self.db.put("info", {**self.db.get("info", {}), **details.info})


def describe(exc: Exception, who: str = "Base") -> str:
    """A message fit for the wall: says what is wrong, never leaks a URL or token."""
    if isinstance(exc, AuthenticationError):
        return str(exc)
    if isinstance(exc, httpx.HTTPStatusError):
        code = exc.response.status_code
        if who != "Base" and code in (401, 403):
            return "The charger wants a password. Set it under [openevse] in the config"
        return f"{who} answered with HTTP {code}"
    if isinstance(exc, httpx.TimeoutException):
        return f"{who} did not answer in time"
    if isinstance(exc, httpx.HTTPError):
        return "Could not reach Base over the internet" if who == "Base" else (
            "Could not reach the charger. Check its address in the config")
    return f"Unexpected problem ({type(exc).__name__}); see the log"
