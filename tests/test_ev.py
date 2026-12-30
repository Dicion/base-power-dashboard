from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from app.config import Config
from app.database import Database
from app.ev import EVLog
from app.models import Usage
from app.chargers.base import CHARGING, CONNECTED, NOT_CONNECTED, ChargerReading, ControlError, Login
from app.chargers.openevse import OpenEVSE, parse_status
from app.reports import Reports


@pytest.fixture
def db(tmp_path):
    database = Database(tmp_path / "test.db")
    yield database
    database.close()


class FakeCharger:
    """Enough of an OpenEVSE to check exactly what is sent to it."""

    def __init__(self, max_amps=24):
        self.max_amps, self.override, self.limit, self.sent = max_amps, {}, {}, []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path, method = request.url.path, request.method
        body = json.loads(request.content) if request.content else None
        if method != "GET":
            self.sent.append((method, path, body))
        if path == "/config":
            return httpx.Response(200, json={"max_current_soft": self.max_amps, "max_current_hard": 80})
        store = "override" if path == "/override" else "limit"
        if method == "POST":
            setattr(self, store, body)
            return httpx.Response(201, json={"msg": "done"})
        if method == "DELETE":
            setattr(self, store, {})
        return httpx.Response(200, json=getattr(self, store))


def order(fake, *orders):
    async def run():
        charger = OpenEVSE(Login("192.0.2.1"), transport=httpx.MockTransport(fake))
        try:
            for action, value in orders:
                await charger.control(action, value)
        finally:
            await charger.close()

    asyncio.run(run())


@pytest.mark.parametrize("amps", [25, 80, 5, 0, -1, 12.5, None])
def test_current_never_leaves_the_chargers_own_limit(amps):
    fake = FakeCharger(max_amps=24)
    with pytest.raises(ControlError):
        order(fake, ("current", amps))
    assert fake.sent == []


def test_pausing_keeps_a_lowered_current_and_resuming_restores_it():
    fake = FakeCharger()
    order(fake, ("current", 16), ("pause", None))
    assert fake.override == {"auto_release": True, "state": "disabled", "charge_current": 16}
    order(fake, ("resume", None))
    assert fake.override == {"auto_release": True, "charge_current": 16}
    order(fake, ("current", 24))
    assert fake.override == {} and fake.sent[-1][0] == "DELETE"


def test_settings_read_while_the_charger_starts_are_not_kept():
    configs = [{"firmware": "", "max_current_soft": 48}, {"firmware": "8.2.2", "max_current_soft": 24}]

    def answer(request):
        if request.url.path == "/config":
            return httpx.Response(200, json=configs.pop(0) if len(configs) > 1 else configs[0])
        return httpx.Response(200, json={"state": 2, "vehicle": 1})

    async def run():
        charger = OpenEVSE(Login("192.0.2.1"), transport=httpx.MockTransport(answer))
        try:
            return [(await charger.fetch()).max_amps for _ in range(2)]
        finally:
            await charger.close()

    assert asyncio.run(run()) == [None, 24]


def test_energy_limit_is_sent_in_watt_hours():
    fake = FakeCharger()
    order(fake, ("limit", 30))
    assert fake.limit == {"type": "energy", "value": 30000, "auto_release": True}
    with pytest.raises(ControlError):
        order(fake, ("limit", 0))


def test_status_units():
    r = parse_status({"state": 3, "vehicle": 1, "amp": 23900, "power": 5736, "temp": 425,
                      "session_energy": 12345.6, "total_energy": 1000.0, "voltage": 240})
    assert (r.kw, r.amps, r.temp_c, r.total_kwh) == (5.736, 23.9, 42.5, 1000.0)
    assert r.session_kwh == pytest.approx(12.3456) and r.charging


def reading(ts, state, session, total):
    return ChargerReading(ts=ts, state=state, connected=state in (CONNECTED, CHARGING, 254),
                          kw=6.0 if state == CHARGING else 0.0, session_kwh=session, total_kwh=total)


def test_a_charge_with_a_pause_is_one_session(db):
    ev = EVLog(db)
    for r in (
        reading(0, NOT_CONNECTED, 0, 100), reading(60, CONNECTED, 0, 100),
        reading(120, CHARGING, 0, 100), reading(180, CHARGING, 0.1, 100.1),
        reading(240, 254, 0.2, 100.2), reading(300, CHARGING, 0.2, 100.2),
        reading(360, CONNECTED, 0.3, 100.3), reading(420, NOT_CONNECTED, 0, 100.3),
    ):
        ev.observe(r)
    (session,) = ev.sessions()
    assert (session["started_at"], session["ended_at"]) == (60, 420)
    assert session["kwh"] == pytest.approx(0.3)
    assert sum(ev.hours(0, 3600).values()) == pytest.approx(0.3)
    assert [e["kind"] for e in reversed(ev.events())] == [
        "plugged_in", "charging", "stopped", "charging", "stopped", "unplugged"]


def test_empty_charger_is_stored_once_a_minute_but_a_car_at_once(db):
    ev = EVLog(db)
    for ts in (0, 20, 40, 60, 80):
        ev.observe(reading(ts, NOT_CONNECTED, 0, 100))
    ev.observe(reading(100, CONNECTED, 0, 100))
    assert [r["ts"] for r in db.query("SELECT ts FROM ev_readings")] == [0, 60, 100]
    assert ev.sessions()[0]["started_at"] == 100


def test_charger_restart_keeps_the_session_and_counter_reset_is_not_energy(db):
    ev = EVLog(db)
    ev.observe(reading(0, CHARGING, 20.38, 500.0))
    ev.observe(reading(120, CONNECTED, 20.32, 499.94))
    ev.observe(reading(180, CHARGING, 20.40, 500.02))
    ev.observe(reading(240, CHARGING, 20.45, 9000.0))
    assert len(ev.sessions()) == 1
    assert sum(ev.hours(-3600, 7200).values()) == pytest.approx(0.08, abs=0.001)


def test_power_cuts_at_the_charger_do_not_repeat_the_charge(db):
    # Some chargers share a circuit and lose power often. On power-up the
    # charger says "no car", then reloads counters saved up to 5 minutes earlier.
    ev = EVLog(db)
    ev.observe(reading(0, NOT_CONNECTED, 0, 1000.0))
    for n in range(61):
        ev.observe(reading(60 + n * 60, CHARGING, n * 0.08, 1000.0 + n * 0.08))
    ts = 3660
    for _ in range(4):
        ev.observe(reading(ts + 80, 0, 0, 0))
        ev.observe(reading(ts + 90, 0, 4.463, 1004.463))
        ev.observe(reading(ts + 110, CONNECTED, 4.463, 1004.463))
        ts += 120
    assert [e["kind"] for e in reversed(ev.events())] == ["plugged_in", "charging", "stopped"]
    (session,) = ev.sessions()
    assert session["ended_at"] is None and session["kwh"] == pytest.approx(4.8)
    # Carrying on from the older counter still counts as new energy.
    ev.observe(reading(ts, CHARGING, 4.463, 1004.463))
    ev.observe(reading(ts + 300, CHARGING, 4.963, 1004.963))
    assert ev.current_session()["kwh"] == pytest.approx(5.3)
    assert ev.current_session()["seconds"] == 3600 + 110 + 300
    assert sum(ev.hours(0, 7200).values()) == pytest.approx(5.3)


def test_total_left_over_from_an_unplug_without_power_is_not_counted_again(db):
    ev = EVLog(db)
    ev.observe(reading(0, CHARGING, 4.0, 100.0))
    ev.observe(reading(120, NOT_CONNECTED, 3.8, 99.8))
    ev.observe(reading(180, CONNECTED, 3.8, 99.8))
    ev.observe(reading(240, CHARGING, 3.9, 99.9))
    newest = ev.current_session()
    assert newest["started_at"] == 180 and newest["kwh"] == pytest.approx(0.1)


def test_car_swapped_while_dashboard_was_off_makes_two_sessions(db):
    ev = EVLog(db)
    ev.observe(reading(0, CHARGING, 30, 100))
    ev.observe(reading(36000, CHARGING, 5, 140))
    newest, oldest = ev.sessions()
    assert newest["ended_at"] is None and newest["kwh"] == 5
    assert oldest["ended_at"] == 0 and oldest["kwh"] == 30


def test_house_and_car_add_up_to_what_base_reports(db, tmp_path):
    ev = EVLog(db)
    config = Config(timezone="America/Chicago", path=tmp_path / "c.toml")
    reports = Reports(db, config, ev)
    noon = reports.midnight(reports.today()) - 12 * 3600
    db.save_usage(Usage(hours=[(noon, 7.0, 0, 0, 0.70), (noon + 3600, 2.0, 0, 0, 0.60)]))
    ev.add_past(noon, noon + 3600, 5.0, estimated=False)
    day = reports.daily(reports._day_of(noon), reports._day_of(noon))[reports._day_of(noon)]
    assert (day["home"], day["ev"]) == (9.0, 5.0)
    # Priced at that hour's 10 cents, not the day's average.
    assert day["ev_cost"] == pytest.approx(0.50)
    assert reports._with_cost(ev.sessions())[0]["cost"] == pytest.approx(0.50)
    with pytest.raises(ValueError):
        ev.add_past(noon, noon + 60, 1, estimated=False)


def test_house_does_not_vanish_when_charging_starts(db, tmp_path):
    from app.models import Reading

    ev = EVLog(db)
    reports = Reports(db, Config(path=tmp_path / "c.toml"), ev)
    # The charger is read more often than the house, and starts mid-bucket.
    for ts, kw in ((600, 0), (660, 0), (700, 6), (720, 6), (740, 6), (760, 6), (780, 6)):
        ev.observe(ChargerReading(ts=ts, state=CHARGING if kw else CONNECTED, connected=True, kw=kw))
    db.save_readings([Reading(ts=t, state="onGrid", home_kw=h) for t, h in ((605, 1.0), (665, 1.0), (765, 7.0))])
    (row,) = reports._power(600, 900, 300)
    assert row["home"] - row["ev"] == pytest.approx(1.0)


def test_without_a_charger_there_is_no_car_anywhere(db, tmp_path):
    reports = Reports(db, Config(timezone="America/Chicago", path=tmp_path / "c.toml"))
    now = reports.midnight(reports.today())
    db.save_usage(Usage(hours=[(now - 3600, 7.0, 0, 0, 0.70)]))
    assert reports.hourly(now - 3600, now)[0]["ev"] is None
    assert reports.summary({})["ev"] is None


def _app(tmp_path, control):
    from app.main import make_app

    return make_app(Config(provider="mock", ev_enabled=True, ev_control=control,
                           database_path=str(tmp_path / "x.db"), path=tmp_path / "c.toml"))


async def _post(app, headers):
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://t") as client:
            return (await client.post("/api/ev/control", json={"action": "pause"}, headers=headers)).status_code


def test_control_needs_permission_and_the_dashboards_own_header(tmp_path):
    ours = {"X-Dashboard": "1"}
    assert asyncio.run(_post(_app(tmp_path / "a", False), ours)) == 403
    assert asyncio.run(_post(_app(tmp_path / "b", True), {})) == 403
    assert asyncio.run(_post(_app(tmp_path / "c", True), ours)) == 200
