from __future__ import annotations

import asyncio

import httpx
import pytest

from app.config import Config
from app.config_writer import write_values
from app.database import Database
from app.ev import EVLog
from app.ev_guard import Guard
from app.models import Reading
from app.openevse import CHARGING, NOT_CONNECTED, ChargerReading


class House:
    """A house and a charger that can be put in any state, one minute at a time."""

    def __init__(self, tmp_path, enabled=True):
        self.db = Database(tmp_path / "g.db")
        self.ev = EVLog(self.db)
        self.paused, self.plugged, self.broken, self.orders = False, True, False, []
        self.now, self.state = 1_000_000, "onGrid"
        self.guard = Guard(self.db, self.ev, self, enabled)

    async def control(self, action, value=None):
        if self.broken:
            raise httpx.ConnectError("no")
        self.orders.append(action)
        self.paused = action == "pause"

    def restart(self):
        self.guard = Guard(self.db, self.ev, self, self.guard.enabled)

    def minutes(self, count=1, state=None):
        self.state = state or self.state
        for _ in range(count):
            self.now += 60
            if self.state:
                self.db.save_readings([Reading(ts=self.now, state=self.state)])
            car = CHARGING if self.plugged and not self.paused else 254 if self.plugged else NOT_CONNECTED
            self.ev.observe(ChargerReading(ts=self.now, state=car, connected=self.plugged))
            self.db.put("ev_now", {"paused": self.paused})
            asyncio.run(self.guard.step(self.now))
        return self.orders


@pytest.fixture
def house(tmp_path):
    h = House(tmp_path)
    h.minutes(3)
    yield h
    h.db.close()


def test_pauses_on_battery_and_resumes_once_the_grid_settles(house):
    assert house.minutes(1, "offGridOutage") == ["pause"]
    assert house.minutes(30) == ["pause"]
    assert house.minutes(1, "onGrid") == ["pause"]
    assert house.minutes(1) == ["pause"]
    assert house.minutes(1) == ["pause", "resume"]
    assert [e["kind"] for e in house.ev.events() if e["kind"].startswith("auto")] == ["auto_resume", "auto_pause"]


def test_bouncing_grid_does_not_switch_the_car_on_and_off(house):
    for _ in range(4):
        house.minutes(2, "offGridOutage")
        house.minutes(1, "onGrid")
    assert house.orders == ["pause"]


def test_leaves_a_pause_someone_made_before_the_outage(house):
    house.paused = True
    house.minutes(5, "offGridOutage")
    assert house.minutes(10, "onGrid") == []
    assert house.paused


def test_charge_anyway_is_respected_until_the_next_outage(house, monkeypatch):
    house.minutes(2, "offGridOutage")
    monkeypatch.setattr("app.ev_guard.time.time", lambda: house.now)
    house.guard.person_chose("resume")
    house.paused = False
    assert house.minutes(10) == ["pause"]
    house.minutes(5, "onGrid")
    assert house.minutes(1, "offGridOutage") == ["pause", "pause"]


def test_pauses_again_if_the_charger_forgot(house):
    house.minutes(2, "offGridOutage")
    house.paused = False
    assert house.minutes(1) == ["pause", "pause"]


def test_remembers_across_a_restart_of_the_dashboard(house):
    house.minutes(2, "offGridOutage")
    house.restart()
    assert house.minutes(4, "onGrid") == ["pause", "resume"]


def test_does_nothing_when_the_grid_state_is_unknown(house):
    assert house.minutes(5, "telemetryUnavailable") == []
    house.minutes(1, "offGridOutage")
    assert house.minutes(20, "telemetryUnavailable") == ["pause"]
    assert house.paused


def test_car_plugged_in_during_an_outage_is_paused(house):
    house.plugged = False
    assert house.minutes(3, "offGridOutage") == []
    house.plugged = True
    assert house.minutes(1) == ["pause"]


def test_off_means_off_and_switching_off_releases_the_car(tmp_path, house):
    house.minutes(2, "offGridOutage")
    house.guard.enabled = False
    assert house.minutes(1) == ["pause", "resume"]
    assert house.minutes(5) == ["pause", "resume"]


def test_keeps_trying_but_reports_a_failure_once(house):
    house.broken = True
    house.minutes(4, "offGridOutage")
    assert [e["kind"] for e in house.ev.events() if e["kind"].startswith("auto")] == ["auto_pause_failed"]
    house.broken = False
    assert house.minutes(1) == ["pause"]


def test_switch_is_saved_as_a_true_or_false_in_the_config(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text('[openevse]\nenabled = true\nallow_control = true\n\n[server]\nport = 8080\n')
    write_values(path, {("openevse", "pause_on_battery"): True})
    assert "pause_on_battery = true\n" in path.read_text()
    assert Config.load(path).ev_pause_on_battery is True
    write_values(path, {("openevse", "pause_on_battery"): False})
    config = Config.load(path)
    assert config.ev_pause_on_battery is False and config.port == 8080
