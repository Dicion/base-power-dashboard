"""Signing in to Base from the page. The one in the terminal is login.py."""

from __future__ import annotations

import re
import secrets
import time
from collections.abc import Callable
from typing import Any

from .auth import finish_email_sign_in, list_locations, start_email_sign_in
from .chargers import login_of, missing
from .config import Config
from .settings import CAR, locked

CODE_LASTS = 15 * 60
BETWEEN_EMAILS = 30


class SignInError(Exception):
    """Something the person at the page can put right."""


def to_save(email: str, address_id: str, client_token: str, session_id: str) -> dict[tuple[str, str], Any]:
    return {
        ("collector", "provider"): "base",
        ("base", "email"): email,
        ("base", "address_id"): address_id,
        ("base", "client_token"): client_token,
        ("base", "session_id"): session_id,
    }


class SignIn:
    """One sign-in at a time, in memory only. The page gets a name for it, never a token."""

    def __init__(self, config: Callable[[], Config]):
        self._config = config
        self._under_way: dict[str, Any] | None = None
        self._emailed: float | None = None

    async def start(self, email: str) -> str:
        """Have Base email a code. Returns the name to finish it with."""
        email = email.strip()
        if len(email) > 200 or not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
            raise SignInError("Enter the email address of your Base account")
        config = self._config()
        if self._charger_in_the_way(config) and "enabled" in locked(config, CAR):
            raise SignInError("The compose file turns the car charger on but does not say where it is. Correct that first")
        if self._emailed is not None and (left := self._emailed + BETWEEN_EMAILS - time.monotonic()) > 0:
            raise SignInError(f"A code was just sent. You can ask for another in {int(left) + 1} seconds")
        begun = await start_email_sign_in(email)
        self._emailed = time.monotonic()
        self._under_way = {**begun, "name": secrets.token_urlsafe(16), "email": email,
                           "until": time.monotonic() + CODE_LASTS, "session_id": None}
        return self._under_way["name"]

    async def finish(self, name: str, code: str, home: int | None = None) -> dict[tuple[str, str], Any] | list[str]:
        """What to save, or the account's homes when someone has to choose one of them."""
        now = self._under_way
        if not now or not secrets.compare_digest(name.encode(), now["name"].encode()) or time.monotonic() > now["until"]:
            raise SignInError("That code is too old. Send a new one")
        if not now["session_id"]:
            code = re.sub(r"[\s-]", "", code)
            if not re.fullmatch(r"[0-9]{4,10}", code):
                raise SignInError("Enter the code from the email. It is six digits")
            # A code works once. Keep what it gave, in case the next step fails.
            now.update(await finish_email_sign_in(now["sign_in_id"], now["client_token"], code))
        config = self._config()
        homes, now["client_token"] = await list_locations(config.base_api_url, now["client_token"], now["session_id"])
        if not homes:
            raise SignInError("That Base account has no home with a battery yet")
        if config.base_address_id:
            # Another home's readings must not end up in this one's history.
            chosen = next((h for h in homes if h["address_id"] == config.base_address_id), None)
            if not chosen:
                raise SignInError("That account is for another home than the one recorded here. "
                                  "Use the account from before, or a new copy of the dashboard")
        elif len(homes) == 1:
            chosen = homes[0]
        elif home is None or not 0 <= home < len(homes):
            return [h["label"] for h in homes]
        else:
            chosen = homes[home]
        values = to_save(now["email"], chosen["address_id"], now["client_token"], now["session_id"])
        if self._charger_in_the_way(config):
            values["charger", "enabled"] = False
        return values

    @staticmethod
    def _charger_in_the_way(config: Config) -> bool:
        """The demo lets a charger be on without an address. With real data it could not start."""
        return config.ev_enabled and bool(missing(config.ev_model, login_of(config)))
