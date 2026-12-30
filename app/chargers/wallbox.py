"""Wallbox chargers, such as the Pulsar Plus, through the myWallbox service.

Wallbox publishes nothing about this. Addresses, fields and states are from the wallbox
library and the Home Assistant integration that uses it.

Checked in December 2026 with two real Pulsar Pros, firmware 6.6.12, both locked and
empty: signing in, renewing, finding them and reading them. A token lasts 15 minutes. The
number in the address is the serial number in their app. `added_energy` keeps showing the
last charge after the car has gone. Not seen yet: a car plugged in, charging, or a pause.
"""

from __future__ import annotations

import time
from typing import Any

import httpx

from ..models import number
from .base import (
    CHARGING, CONNECTED, FAULT, NOT_CONNECTED, STARTING, Box, Charger, ChargerError, ChargerReading,
    LoginRefused,
)

SIGN_IN = "https://user-api.wall-box.com/users/"
API = "https://api.wall-box.com/"

STATES = {
    0: NOT_CONNECTED, 163: NOT_CONNECTED,
    161: NOT_CONNECTED, 162: NOT_CONNECTED,  # "Ready", taken to mean ready for a car
    165: NOT_CONNECTED, 209: NOT_CONNECTED,  # locked. 210 is locked with a car
    166: STARTING,  # updating itself
    14: FAULT, 15: FAULT,
    193: CHARGING, 194: CHARGING, 195: CHARGING,
}
PAUSED = (178, 182)
PAUSE, RESUME = 2, 1


class Wallbox(Charger):
    id = "wallbox"
    name = "Wallbox"
    cloud = "Wallbox"
    untested = "It connects to real ones, but has not been seen with a car charging yet."
    # What Home Assistant agreed with Wallbox. More often gets refused.
    every = 90
    controls = frozenset({"pause"})
    resume_needs_car = True
    settles = 4
    boxes = {
        "username": Box("Email", "Your Wallbox account", required=True),
        "password": Box("Password", "Your Wallbox account", required=True),
        "serial": Box("Serial number", "Only if you have several"),
    }
    note = ("Pulsar Plus and others, read through your Wallbox account over the internet. An "
            "account that signs in with Google or Apple does not work.")

    _token = _refresh = ""
    _expires = 0.0
    _id: Any = None

    async def _sign_in(self) -> None:
        # A renewal first, as it does not send the password. If refused, start over.
        ways: list[dict[str, Any]] = [{"url": SIGN_IN + "signin", "auth": (self.login.username, self.login.password)}]
        if self._refresh:
            ways.insert(0, {"url": SIGN_IN + "refresh-token",
                            "headers": {"Authorization": f"Bearer {self._refresh}"}})
        self._token = self._refresh = ""
        for way in ways:
            headers = {"Partner": "wallbox", "Accept": "application/json", **way.pop("headers", {})}
            response = await self.client.get(headers=headers, **way)
            if response.status_code in (401, 403):
                continue
            response.raise_for_status()
            answer = _json(response)
            try:
                got = answer["data"]["attributes"]
                self._token, self._refresh = got["token"], got.get("refresh_token") or ""
            except (KeyError, TypeError):
                raise ChargerError("Wallbox answered the sign-in in an unexpected way") from None
            # When it ends, in milliseconds. Renewed a little early.
            self._expires = (number(got.get("ttl")) or 0) / 1000 - 120
            return
        raise LoginRefused("Wallbox did not accept the email and password")

    async def _call(self, method: str, path: str, body: Any = None) -> httpx.Response:
        fresh = not self._token or time.time() >= self._expires
        if fresh:
            await self._sign_in()
        response = await self._ask(method, path, body)
        if response.status_code == 401 and not fresh:
            await self._sign_in()
            response = await self._ask(method, path, body)
        if response.status_code == 401:
            raise LoginRefused("Wallbox did not accept the sign-in")
        if response.status_code == 403:
            if method != "GET":
                raise ChargerError("This Wallbox account may not control that charger. It needs admin rights")
            raise LoginRefused("This Wallbox account may not see that charger")
        response.raise_for_status()
        return response

    async def _get(self, path: str) -> dict[str, Any]:
        return _json(await self._call("GET", path))

    async def _ask(self, method: str, path: str, body: Any) -> httpx.Response:
        return await self.client.request(method, API + path, json=body, headers={
            "Authorization": f"Bearer {self._token}", "Accept": "application/json"})

    async def _find(self) -> Any:
        if self.login.serial:
            return self.login.serial
        groups = (await self._get("v3/chargers/groups")).get("result", {}).get("groups", [])
        return self.choose([(str(c["id"]), str(c.get("name") or ""))
                            for group in groups for c in group.get("chargers", []) if "id" in c])

    async def pause(self, on: bool) -> None:
        if self._id is None:
            self._id = await self._find()
        await self._call("POST", f"v3/chargers/{self._id}/remote-action", {"action": PAUSE if on else RESUME})

    async def fetch(self) -> ChargerReading:
        if self._id is None:
            self._id = await self._find()
        data = await self._get(f"chargers/status/{self._id}")
        if "status_id" not in data:
            raise ChargerError("Wallbox gave no status for that charger")
        # Anything not listed is one of many reasons to wait, all with a car plugged in.
        state = STATES.get(number(data["status_id"]) or 0, CONNECTED)
        config = data.get("config_data") or {}
        most = number(config.get("max_charging_current"))
        return ChargerReading(
            ts=int(time.time()),
            state=state,
            connected=state in (CONNECTED, CHARGING),
            kw=(number(data.get("charging_power")) or 0.0) if state == CHARGING else 0.0,
            pilot=most,
            session_kwh=number(data.get("added_energy")) or 0.0,
            session_seconds=int(number(data.get("charging_time")) or 0),
            device=f"wallbox:{self._id}",
            max_amps=int(most) if most else None,
            paused=number(data["status_id"]) in PAUSED,
            info={"firmware": (config.get("software") or {}).get("currentVersion")},
        )


def _json(response: httpx.Response) -> dict[str, Any]:
    try:
        data = response.json()
    except ValueError:
        data = None
    if not isinstance(data, dict):
        raise ChargerError("Wallbox answered in an unexpected way")
    return data
