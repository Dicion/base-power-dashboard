"""How often to ask Base: seldom when nobody is looking, more often when someone is."""

from __future__ import annotations

import asyncio
import random
import time

import httpx

from .auth import AuthenticationError
from .chargers.base import LoginRefused

FASTEST, SLOWEST = 30, 600
# An open page asks this server for news every 20 seconds. Quiet for longer than
# this and it was closed, or its screen is off.
WATCHED_FOR = 70
# Power often drops again soon after it returns, so stay quick for a while.
AFTER_OUTAGE = 600


class Pace:
    def __init__(self, active: int, background: int):
        self.set(active, background)
        # Set when the wait in progress may now be too long.
        self.changed = asyncio.Event()
        self._viewers: dict[str, float] = {}
        self._alert_until = 0.0

    def set(self, active: int, background: int) -> None:
        self.active = min(SLOWEST, max(FASTEST, active))
        self.background = min(SLOWEST, max(self.active, background))

    def saw(self, viewer: str, slow: bool, now: float | None = None) -> None:
        """A page asked for news. One in slow mode does not count as watching."""
        now = time.monotonic() if now is None else now
        before = self.rate(now)
        self._viewers = {k: t for k, t in self._viewers.items() if now - t < WATCHED_FOR}
        if slow:
            self._viewers.pop(viewer, None)
        else:
            self._viewers[viewer] = now
        if self.rate(now) != before:
            self.changed.set()

    def outage(self, now: float | None = None) -> None:
        self._alert_until = (time.monotonic() if now is None else now) + AFTER_OUTAGE

    def reason(self, now: float | None = None) -> str:
        now = time.monotonic() if now is None else now
        if now < self._alert_until:
            return "outage"
        if any(now - seen < WATCHED_FOR for seen in self._viewers.values()):
            return "watched"
        return "background"

    def rate(self, now: float | None = None) -> int:
        return self.background if self.reason(now) == "background" else self.active


def retry_after(exc: Exception, failures: int, first: int) -> float:
    """How long to leave a service alone after it failed this many times in a row.

    Doubles each time, and is never quite the same twice, so that many dashboards
    do not all come back at one moment while Base is recovering.
    """
    limit = 900
    if isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout)):
        limit = 120  # Most likely this home's own internet, which costs Base nothing.
    elif isinstance(exc, (AuthenticationError, LoginRefused)):
        limit = 3600  # Only signing in again helps.
    wait = min(limit, first * 2 ** min(failures - 1, 10))
    asked = 0.0
    if isinstance(exc, httpx.HTTPStatusError):
        try:
            asked = min(3600.0, float(exc.response.headers.get("Retry-After", 0)))
        except ValueError:
            pass
    return max(wait, asked) * random.uniform(1, 1.3)
