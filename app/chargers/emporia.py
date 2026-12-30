"""Emporia EV chargers, through the Emporia service.

Untested. Emporia publishes nothing about this. Addresses, fields and states are from
the PyEmVue library and its notes (magico13/PyEmVue, api_docs.md).
"""

from __future__ import annotations

import time
from typing import Any

import httpx

from ..models import number
from .base import (
    CHARGING, CONNECTED, FAULT, NOT_CONNECTED, Box, Charger, ChargerError, ChargerReading, Login,
    LoginRefused,
)
from .cognito import SignIn

API = "https://api.emporiaenergy.com/v1/customers/"
# Emporia's app identifies itself with these. They are not secret.
POOL, APP = "us-east-2_ghlOXVLi1", "4qte47jbstod8apnfic0bunmrq"

STATES = {
    "DISCONNECTED_OFF": NOT_CONNECTED, "DISCONNECTED_ON": NOT_CONNECTED,
    "CONNECTED_OFF": CONNECTED, "CONNECTED_ON": CONNECTED,
    "CHARGING": CHARGING, "FAULTING": FAULT,
}


class Emporia(Charger):
    id = "emporia"
    name = "Emporia"
    cloud = "Emporia"
    every = 60
    controls = frozenset({"pause"})
    settles = 4
    boxes = {
        "username": Box("Email", "Your Emporia account", required=True),
        "password": Box("Password", "Your Emporia account", required=True),
        "serial": Box("Serial number", "Only if you have several"),
    }
    note = ("Read through your Emporia account over the internet. An account that signs in with "
            "Google or Apple does not work.")

    def __init__(self, login: Login, transport: Any = None):
        super().__init__(login, transport)
        self.sign_in = SignIn(self.client, POOL, APP, login.username, login.password, "Emporia")
        self._id = login.serial

    async def _call(self, method: str, path: str, params: Any = None, body: Any = None) -> httpx.Response:
        for renew in (False, True):
            token = await self.sign_in.token(renew)
            response = await self.client.request(method, API + path, params=params, json=body,
                                                 headers={"Authorization": f"Bearer {token}"})
            if response.status_code != 401:
                response.raise_for_status()
                return response
        raise LoginRefused("Emporia did not accept the sign-in")

    async def _get(self, path: str, **params: str) -> dict[str, Any]:
        response = await self._call("GET", path, params)
        try:
            data = response.json()
        except ValueError:
            data = None
        if not isinstance(data, dict):
            raise ChargerError("Emporia answered in an unexpected way")
        return data

    async def _find(self) -> str:
        devices = (await self._get("devices")).get("devices") or []
        return self.choose([(str(d["device_id"]), str(d.get("display_name") or ""))
                            for d in devices if d.get("device_type") == "EV_CHARGER" and d.get("device_id")])

    async def pause(self, on: bool) -> None:
        """Turns the charger off, or on. Emporia has no command that is only a pause."""
        if not self._id:
            self._id = await self._find()
        await self._call("POST", "evse/control", body={
            "device_id": self._id, "command": "TURN_OFF" if on else "TURN_ON"})

    async def fetch(self) -> ChargerReading:
        if not self._id:
            self._id = await self._find()
        data = await self._get("evse/control", device_id=self._id)
        word = (data.get("status") or {}).get("charger_status")
        if word == "OFFLINE":
            raise ChargerError("Emporia says the charger is offline")
        if not word:
            raise ChargerError("Emporia gave no status for that charger")
        state = STATES.get(word, CONNECTED if data.get("plug_in") else NOT_CONNECTED)
        return ChargerReading(
            ts=int(time.time()),
            state=state,
            connected=state in (CONNECTED, CHARGING) or (state == FAULT and bool(data.get("plug_in"))),
            kw=(number(data.get("charging_rate_kw")) or 0.0) if state == CHARGING else 0.0,
            amps=(number(data.get("charging_rate_amps")) or 0.0) if state == CHARGING else 0.0,
            pilot=number(data.get("offered_amps")),
            session_kwh=number(data.get("energy_delivered")) or 0.0,
            session_seconds=int(60 * (number(data.get("active_charging_minutes")) or 0)),
            device=f"emporia:{self._id}",
            paused=word == "CONNECTED_OFF",
        )
