"""Pauses the car while the house runs on battery, and lets it go afterwards."""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from .database import Database
from .ev import EVLog

# Power often comes back and drops again. Wait for it to settle before resuming.
SETTLE = 120
# Older than this and a reading says nothing about now.
CAR_FRESH = 120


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
        self.state = {"held": False, "overruled": False, "up_since": None, "failed": False,
                      **db.get("ev_guard", {})}

    @property
    def held(self) -> bool:
        return bool(self.state["held"])

    def _set(self, **changes: Any) -> None:
        if any(self.state[k] != v for k, v in changes.items()):
            self.state.update(changes)
            self.db.put("ev_guard", self.state)

    def person_chose(self, action: str) -> None:
        """Someone pressed a button. Their choice stands until the grid is back."""
        if action == "resume" and self.grid(int(time.time())) != "up":
            self._set(held=False, overruled=True)
        elif action in ("pause", "resume"):
            self._set(held=False)

    def grid(self, now: int) -> str:
        return self.db.grid_state(now)

    def decide(self, now: int) -> str | None:
        """What to do now: "pause", "resume" or nothing. Updates what is remembered."""
        grid = self.grid(now)
        if grid == "down":
            self._set(up_since=None)
        elif grid == "up" and self.state["up_since"] is None:
            self._set(up_since=now)
        settled = grid == "up" and now - self.state["up_since"] >= self.settle
        if settled:
            self._set(overruled=False, failed=False)

        car = self.ev.latest()
        if not car or now - car["ts"] > CAR_FRESH:
            return None
        paused = bool(self.db.get("ev_now", {}).get("paused"))
        if not car["connected"]:
            # Unplugging ended the pause at the charger.
            if self.held:
                self._set(held=False)
            return None
        if self.held and (settled or not self.enabled):
            if paused:
                return "resume"
            self._set(held=False)
        if grid == "down" and self.enabled and not paused and not self.state["overruled"]:
            return "pause"
        return None

    async def let_go(self) -> None:
        """End a pause of ours before the charger is out of our hands."""
        if not self.held:
            return
        try:
            await self.charger.control("resume")
        except Exception as exc:
            logging.warning("Could not resume the car before letting go: %s", type(exc).__name__)
            return
        self._set(held=False)
        self.ev.event(int(time.time()), "auto_resume")

    async def step(self, now: int | None = None) -> bool:
        """Act if needed. True when the charger was changed."""
        now = now or int(time.time())
        action = self.decide(now)
        if not action:
            return False
        if action == "pause":
            # Noted first: if this is cut short, the pause must still be ended later.
            self._set(held=True)
        try:
            await self.charger.control(action)
        except Exception as exc:
            # Tried again at the next reading; written down once per outage.
            logging.warning("Could not %s the car automatically: %s", action, type(exc).__name__)
            if action == "pause":
                self._set(held=False)
            if not self.state["failed"]:
                self.ev.event(now, f"auto_{action}_failed")
                self._set(failed=True)
            return False
        self._set(held=action == "pause", failed=False)
        self.ev.event(now, f"auto_{action}")
        return True
