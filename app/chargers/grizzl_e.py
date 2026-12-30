"""Grizzl-E Connect and Ultimate: reading them over the home network.

Untested. This is the data behind the charger's own web page. Fields, units and states
are from the Home Assistant integrations for it (mclare/grizzl_e-for-HA and
snarfattack/Grizzl-E_REST), and for the Eveus chargers it is built like.

Pausing turns the whole charger off, as the switch on its page does. Nothing suggests
that unplugging turns it on again. The same page can set the current, which is left out:
it is a lasting setting that protects the wiring.
"""

from __future__ import annotations

import time
from typing import Any

from ..models import number
from .base import (
    CHARGING, CONNECTED, FAULT, NOT_CONNECTED, SLEEPING, STARTING, Box, Charger, ChargerReading, Login,
)

STATES = {
    0: STARTING,
    1: STARTING,  # testing itself
    2: NOT_CONNECTED,
    3: CONNECTED,
    4: CHARGING,
    5: CONNECTED,  # finished
    6: SLEEPING,  # turned off or paused
    7: FAULT,
}


class GrizzlE(Charger):
    id = "grizzl-e"
    name = "Grizzl-E"
    every = 20
    controls = frozenset({"pause"})
    settles = 2
    boxes = {
        "address": Box("Address", "192.168.1.50", required=True),
        "username": Box("User name", "From its Page Access"),
        "password": Box("Password", "From its Page Access"),
    }
    note = ("Connect and Ultimate models, read over your network. The user name and password "
            "are the ones set under Page Access on the charger's own page. On a Duo, only the "
            "first cable is read.")

    def __init__(self, login: Login, transport: Any = None):
        super().__init__(login, transport)
        if login.username or login.password:
            self.client.auth = (login.username, login.password)

    async def fetch(self) -> ChargerReading:
        # Reading is a POST too. It changes nothing.
        response = await self.client.post("/main")
        if response.status_code in (404, 405):
            raise self.not_mine()
        response.raise_for_status()
        try:
            data = response.json()
        except ValueError:
            data = None
        if not isinstance(data, dict) or "state" not in data or "powerMeas" not in data:
            raise self.not_mine()

        plugged = number(data.get("pilot")) == 1
        state = STATES.get(number(data["state"]), CONNECTED if plugged else NOT_CONNECTED)
        most = number(data.get("currentSet"))
        off = number(data.get("evseEnabled"))  # 1 is off. The name says the opposite.
        serial = str(data.get("serialNum") or "").strip()
        return ChargerReading(
            ts=int(time.time()),
            state=state,
            connected=plugged if state in (SLEEPING, FAULT) else state in (CONNECTED, CHARGING),
            kw=(number(data.get("powerMeas")) or 0.0) / 1000,
            amps=number(data.get("curMeas1")) or 0.0,
            volts=number(data.get("voltMeas1")),
            pilot=most,
            temp_c=number(data.get("temperature1")),
            session_kwh=number(data.get("sessionEnergy")) or 0.0,
            session_seconds=int(number(data.get("sessionTime")) or 0),
            total_kwh=number(data.get("totalEnergy")),
            device=f"grizzl-e:{serial}" if serial else None,
            max_amps=int(most) if most else None,
            paused=state == SLEEPING if off is None else off == 1,
            info={
                "wifi_dbm": number(data.get("RSSI")),
                "firmware": str(data.get("verFWMain") or "").strip() or None,
                "wifi_firmware": str(data.get("verFWWifi") or "").strip() or None,
            },
        )

    async def pause(self, on: bool) -> None:
        response = await self.client.post("/pageEvent", data={"evseEnabled": "1" if on else "0"})
        response.raise_for_status()
