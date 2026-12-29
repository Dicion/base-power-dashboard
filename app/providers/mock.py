from __future__ import annotations

import math
import time

from ..models import Details, Reading, Usage

DAY = 86400
UTC_OFFSET = 6 * 3600  # the demo home is in US Central time


def _hour(ts: int) -> float:
    return ((ts - UTC_OFFSET) % DAY) / 3600


def _home_kw(ts: int) -> float:
    hour = _hour(ts)
    evening = 2.4 * math.exp(-((hour - 19) ** 2) / 8)
    morning = 0.9 * math.exp(-((hour - 7.5) ** 2) / 3)
    wobble = 0.35 * math.sin(ts / 700) * math.sin(ts / 2300)
    return round(max(0.35, 0.8 + evening + morning + wobble), 2)


def _solar_kw(ts: int) -> float:
    hour = _hour(ts)
    return round(4.2 * math.sin((hour - 7) / 11 * math.pi), 2) if 7 < hour < 18 else 0.0


def _reading(ts: int, now: int) -> Reading:
    """A home that had a 45-minute outage nine hours ago, then recharged."""
    home, solar = _home_kw(ts), _solar_kw(ts)
    ago = now - ts
    began, ended, full = 9 * 3600 + 2700, 9 * 3600, 7 * 3600
    outage = ended < ago < began
    recharging = full < ago <= ended
    soc = 100.0
    if outage:
        soc = 100 - (began - ago) / 2700 * 9
    elif recharging:
        soc = 91 + (ended - ago) / 7200 * 9
    battery = home - solar if outage else (-1.6 if recharging else 0.0)
    essential = max(0.0, (soc - 6.4) / 100 * 39.2 / 0.75)
    volts = 0.0 if outage else round(243 + 2.5 * math.sin(ts / 5000) + math.sin(ts / 311), 1)
    return Reading(
        ts=ts,
        state="offGridOutage" if outage else "onGrid",
        home_kw=home,
        grid_kw=0.0 if outage else round(home - solar - battery, 2),
        battery_kw=round(battery, 2),
        solar_kw=solar,
        voltage_v=volts,
        v_min=volts if outage else volts - 0.8,
        v_max=volts if outage else volts + 0.6,
        soc=round(soc) if outage else None,
        backup_h=round(essential * 0.75 / home, 2),
        essential_h=round(essential, 2),
        wifi={"ssid": "Demo network", "status": "CONNECTED"},
        generator="DISCONNECTED",
    )


def _energy(ts: int, span: int) -> tuple:
    swing = 1 + 0.22 * math.sin(ts / DAY * 1.7)
    home = solar = export = 0.0
    for t in range(ts, ts + span, 900):
        use, sun = _home_kw(t) * swing / 4, _solar_kw(t) / 4
        home += use
        solar += min(use, sun)
        export += max(0.0, sun - use)
    return ts, home, solar, export, (home - solar) * 0.148


class MockProvider:
    """Made-up but consistent data, so the dashboard works without an account."""

    def __init__(self, charger=None):
        self.charger = charger

    def _with_car(self, reading: Reading, kw: float) -> Reading:
        reading.home_kw = round(reading.home_kw + kw, 2)
        reading.grid_kw = round(reading.grid_kw + kw, 2)
        reading.backup_h = round(reading.essential_h * 0.75 / reading.home_kw, 2)
        return reading

    def backlog(self) -> list[Reading]:
        now = int(time.time())
        rows = [_reading(ts, now) for ts in range(now - 3 * DAY, now - 60, 120)]
        if self.charger:
            for row in rows:
                self._with_car(row, self.charger.kwh_between(row.ts - 60, row.ts + 60) * 30)
        return rows

    async def fetch_live(self) -> Reading:
        now = int(time.time())
        reading = _reading(now, now)
        return self._with_car(reading, (await self.charger.fetch()).kw) if self.charger else reading

    def _energy(self, ts: int, span: int) -> tuple:
        ts, home, solar, export, cost = _energy(ts, span)
        car = self.charger.kwh_between(ts, ts + span) if self.charger else 0.0
        return ts, home + car, solar, export, cost + car * 0.148

    async def fetch_usage(self) -> Usage:
        top = int(time.time()) // 3600 * 3600
        hours = [self._energy(ts, 3600) for ts in range(top - 14 * DAY, top, 3600)]
        last_day = [row for row in hours if row[0] >= top - DAY]
        solar = sum(row[2] for row in last_day)
        support = [(top - n * DAY - 4 * 3600, top - n * DAY - 4 * 3600 + 2700) for n in (1, 4, 6)]
        return Usage(
            hours=hours,
            support=support,
            mix={"grid": sum(r[1] for r in last_day) - solar - 1.4, "solar": solar, "battery": 1.4},
        )

    async def fetch_details(self) -> Details:
        now = int(time.time())
        midnight = (now - UTC_OFFSET) // DAY * DAY + UTC_OFFSET
        account = {"balance": 0.0, "past_due": 0.0, "autopay": None}
        return Details(
            days=[self._energy(midnight - n * DAY, DAY) for n in range(34, 0, -1)],
            info={
                "timezone": "America/Chicago",
                "has_solar": True,
                "batteries": [{"generation": "GEN3", "variant": "SINGLE"}],
                "sku": "BASE1_SINGLE",
                "wifi_networks": [{"ssid": "Demo network", "signal": 72}],
                "rate_cents": 14.8,
                "cycle": {
                    "start": midnight - 18 * DAY,
                    "through": now,
                    "accrued": 71.32,
                    "projected": 118.6,
                },
                "accounts": [
                    {**account, "type": "energy", "plan": "Demo energy plan",
                     "last_bill": 109.18, "next_bill": midnight + 12 * DAY},
                    {**account, "type": "battery", "plan": "Demo battery plan",
                     "last_bill": 19.0, "next_bill": midnight + 9 * DAY},
                ],
            },
        )

    async def close(self) -> None:
        return None
