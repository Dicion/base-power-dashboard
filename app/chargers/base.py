"""What every charger model has in common. To add one, read docs/CHARGERS.md."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, ClassVar

import httpx

# The states stored in the database, whatever the model calls its own. They are
# OpenEVSE's, because it came first and its numbers are already in people's history.
STARTING, NOT_CONNECTED, CONNECTED, CHARGING, SLEEPING, FAULT = 0, 1, 2, 3, 254, 100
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
    # For a charger that says something is wrong in its own way.
    FAULT: "The charger reports a fault",
}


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


class ChargerError(Exception):
    """Trouble with a charger, in words fit for the page. Never holds a password."""


class NotACharger(ChargerError):
    """Something answered, but not a charger of this model."""


class LoginRefused(ChargerError):
    """Asking again will not help until someone changes the login."""


class ControlError(ValueError):
    """A request the dashboard will not pass on to the charger."""


@dataclass(frozen=True)
class Login:
    """How to reach one charger. Each model uses the parts it has boxes for."""

    address: str = ""
    username: str = ""
    password: str = field(default="", repr=False)
    serial: str = ""


@dataclass(frozen=True)
class Box:
    """One box on the Settings page."""

    label: str
    hint: str = ""
    required: bool = False


def base_url(address: str) -> str:
    address = address.strip().rstrip("/")
    return address if address.startswith(("http://", "https://")) else f"http://{address}"


class Charger:
    """One charger. A model fills in the facts below and writes `fetch`."""

    # Saved in the config file, so never change one.
    id: ClassVar[str]
    name: ClassVar[str]
    # True once someone has used it with a real charger.
    tested: ClassVar[bool] = False
    # What to say about that until then.
    untested: ClassVar[str] = "Built from what others have published, without one to try it on."
    # What it can be told to do: "pause" (and resume), "current", "limit".
    controls: ClassVar[frozenset[str]] = frozenset()
    # False if a pause may stay when the car is unplugged. Then the guard ends it.
    pause_ends_on_unplug: ClassVar[bool] = False
    # True if resuming does nothing without a car, so it has to wait for the next one.
    resume_needs_car: ClassVar[bool] = False
    # Seconds before a reading shows what it was just told.
    settles: ClassVar[float] = 0
    # Seconds between readings. At most 100: the history expects one about that often.
    every: ClassVar[int] = 30
    # The company whose service is asked over the internet. Empty if it is on this network.
    cloud: ClassVar[str] = ""
    # What to ask for, by the names in Login.
    boxes: ClassVar[dict[str, Box]] = {"address": Box("Address", "192.168.1.50", required=True)}
    # One or two sentences under the model on the Settings page.
    note: ClassVar[str] = ""
    timeout: ClassVar[float] = 10

    def __init__(self, login: Login, transport: Any = None):
        self.login = login
        # Chargers are small devices: one request at a time, no idle sockets.
        self.client = httpx.AsyncClient(
            base_url=base_url(login.address) if "address" in self.boxes else "",
            timeout=self.timeout,
            limits=httpx.Limits(max_connections=1, max_keepalive_connections=0),
            transport=transport,
        )

    async def fetch(self) -> ChargerReading:
        """Read it now. Raise ChargerError, or let an httpx error through."""
        raise NotImplementedError

    async def control(self, action: str, value: float | None = None) -> None:
        if action not in ("pause", "resume") or "pause" not in self.controls:
            raise ControlError(f"This dashboard cannot do that with {self.name} chargers")
        await self.pause(action == "pause")

    async def pause(self, on: bool) -> None:
        raise NotImplementedError

    async def close(self) -> None:
        await self.client.aclose()

    def choose(self, found: list[tuple[str, str]]) -> str:
        """The serial number to use, from those in an account with their names."""
        if not found:
            raise ChargerError(f"This {self.cloud} account has no car charger")
        if len(found) > 1:
            listed = ", ".join(f"{serial} ({name})" if name and name != serial else serial for serial, name in found[:6])
            raise ChargerError(f"This {self.cloud} account has several chargers. Enter the serial number of one: {listed}")
        return found[0][0]

    def not_mine(self) -> NotACharger:
        article = "an" if self.name[0] in "AEIOU" else "a"
        return NotACharger(f"What answers at that address is not {article} {self.name}")
