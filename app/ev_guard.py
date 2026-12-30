"""Pauses the car while the house runs on battery, and lets it go afterwards."""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

import httpx

from .chargers.base import ChargerError, ControlError
from .database import Database
from .ev import EVLog

# Power often comes back and drops again. Wait for it to settle before resuming.
SETTLE = 120
# Older than this and a reading says nothing about now.
CAR_FRESH = 120


def may_have_worked(exc: Exception) -> bool:
    """True if the charger may have done it anyway, such as when only its answer was lost."""
    refused = (httpx.ConnectError, httpx.ConnectTimeout, httpx.HTTPStatusError, ChargerError, ControlError)
    return isinstance(exc, httpx.HTTPError) and not isinstance(exc, refused)


class Guard:
    """Decides from the latest readings each time, so nothing depends on having
    seen the moment the grid went down: a restart picks up where it left off."""

    def __init__(self, db: Database, ev: EVLog, charger: Any, enabled: bool, settle: int = SETTLE):
        self.db = db
        self.ev = ev
        self.charger = charger
        self.enabled = enabled
        self.settle = settle
        self.wake = asyncio.Event()
        # held: the pause in force is ours, so ours to end.
        # overruled: someone chose to charge anyway during this outage.
        # owed: paused from here, by us or by a person, on a charger that would stay
        # paused for the next car. left: that car has gone, so it is time to end it.
        self.state = {"held": False, "overruled": False, "up_since": None, "failed": False,
                      "owed": False, "left": False, **db.get("ev_guard", {})}
        self._told = 0.0

    @property
    def held(self) -> bool:
        return bool(self.state["held"])

    def _set(self, **changes: Any) -> None:
        if any(self.state[k] != v for k, v in changes.items()):
            self.state.update(changes)
            self.db.put("ev_guard", self.state)

    def person_chose(self, action: str) -> None:
        """Someone pressed a button. Their choice stands until the grid is back."""
        if action not in ("pause", "resume"):
            return
        self._set(held=False, left=False, owed=action == "pause" and not self.charger.pause_ends_on_unplug)
        if action == "resume" and self.grid(int(time.time())) != "up":
            self._set(overruled=True)

    def grid(self, now: int) -> str:
        return self.db.grid_state(now)

    def decide(self, now: int) -> str | None:
        """What to do now: "pause", "resume", "release" (resume because that car has
        gone) or nothing. Updates what is remembered."""
        grid = self.grid(now)
        if grid == "down":
            self._set(up_since=None)
        elif grid == "up" and self.state["up_since"] is None:
            self._set(up_since=now)
        settled = grid == "up" and now - self.state["up_since"] >= self.settle
        if settled:
            self._set(overruled=False)
            if not self.held and not self.state["owed"]:
                self._set(failed=False)

        car = self.ev.latest()
        if not car or now - car["ts"] > CAR_FRESH or car["ts"] < self._told:
            return None
        paused = bool(self.db.get("ev_now", {}).get("paused"))
        if not car["connected"]:
            self._set(held=False)
            if self.state["owed"]:
                self._set(left=True)
                if not self.charger.resume_needs_car:
                    return "release"
            return None
        wanted = grid == "down" and self.enabled and not self.state["overruled"]
        if self.state["left"]:
            # The next car, on a charger still paused for the last one.
            if paused and not wanted:
                return "release"
            self._set(left=False, owed=paused, held=paused)
        if self.held and (settled or not self.enabled):
            if paused:
                return "resume"
            self._set(held=False, owed=False)
        return "pause" if wanted and not paused else None

    async def let_go(self) -> None:
        """End a pause that nobody would end once the charger is out of our hands."""
        if not (self.held or self.state["owed"]):
            return
        try:
            await self.charger.control("resume")
        except Exception as exc:
            logging.warning("Could not resume the car before letting go: %s", type(exc).__name__)
            return
        self.ev.event(int(time.time()), "auto_resume" if self.held else "auto_release")
        self._set(held=False, owed=False, left=False)

    async def step(self, now: int | None = None) -> bool:
        """Act if needed. True when the charger was changed."""
        now = now or int(time.time())
        action = self.decide(now)
        if not action:
            return False
        again = self.held and not self.state["failed"]
        if action == "pause":
            # Noted first: if this is cut short, the pause must still be ended later.
            self._set(held=True, owed=not self.charger.pause_ends_on_unplug)
        try:
            await self.charger.control("pause" if action == "pause" else "resume")
        except Exception as exc:
            # Tried again at the next reading; written down once per outage.
            logging.warning("Could not %s the car automatically: %s", action, type(exc).__name__)
            if action == "pause" and not may_have_worked(exc):
                self._set(held=False, owed=False)
            if not self.state["failed"]:
                self.ev.event(now, "auto_pause_failed" if action == "pause" else "auto_resume_failed")
                self._set(failed=True)
            return False
        # What it says next may still be from before this.
        self._told = now + self.charger.settles
        if action == "pause":
            self._set(failed=False)
            if again:
                return True
        else:
            self._set(held=False, owed=False, left=False, failed=False)
        self.ev.event(now, f"auto_{action}")
        return True
