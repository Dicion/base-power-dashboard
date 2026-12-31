from __future__ import annotations

import asyncio
import json
import logging
import tomllib

import httpx
import pytest

from app.config import Config, ensure_config
from app.config_writer import write_values
from app.database import Database
from app.ev import EVLog
from app.ifttt import Notifier, SendError, clean_key
from app.main import make_app
from app.models import Reading
from app.chargers.base import CHARGING, CONNECTED, ChargerReading

KEY = "abcDEF_123-secret"
OURS = {"X-Dashboard": "1"}


class Ifttt:
    """Stands in for IFTTT and remembers what it was sent."""

    def __init__(self):
        self.status, self.events, self.bodies = 200, [], []

    def __call__(self, request):
        assert request.url.host == "maker.ifttt.com" and request.url.path.endswith(f"/with/key/{KEY}")
        if self.status is None:
            raise httpx.ConnectError(f"no route to {request.url}")
        if self.status == 200:
            self.events.append(request.url.path.split("/")[2])
            self.bodies.append(json.loads(request.content))
        return httpx.Response(self.status)


class House:
    def __init__(self, tmp_path):
        self.db, self.ifttt, self.now = Database(tmp_path / "n.db"), Ifttt(), 1_000_000
        self.restart()

    def restart(self):
        live = lambda: {"soc": 88.4, "backup_h": 11.02}
        self.news = Notifier(self.db, live, True, KEY, httpx.MockTransport(self.ifttt))

    def minutes(self, count, state):
        for _ in range(count):
            self.now += 60
            self.db.save_readings([Reading(ts=self.now, state=state)])
            asyncio.run(self.news.step(self.now))
        return self.ifttt.events


@pytest.fixture
def house(tmp_path):
    h = House(tmp_path)
    yield h
    h.db.close()


def test_one_message_each_way_and_none_when_first_turned_on(house):
    assert house.minutes(3, "onGrid") == []
    assert house.minutes(5, "offGridOutage") == ["base_on_battery"]
    assert house.minutes(2, "onGrid") == ["base_on_battery"]
    assert house.minutes(5, "onGrid") == ["base_on_battery", "base_on_grid"]
    assert house.ifttt.bodies[0] == {
        "value1": "88", "value2": "11 h 1 min",
        "value3": "The house is on battery power. About 11 h 1 min left at this rate."}


def test_flickering_grid_is_one_outage_and_unclear_readings_say_nothing(house):
    house.minutes(1, "onGrid")
    for _ in range(4):
        house.minutes(2, "offGridOutage")
        house.minutes(1, "telemetryUnavailable")
        house.minutes(1, "onGrid")
    assert house.ifttt.events == ["base_on_battery"]


def test_restart_during_an_outage_neither_repeats_nor_forgets(house):
    house.minutes(1, "onGrid")
    house.minutes(2, "offGridOutage")
    house.restart()
    assert house.minutes(3, "offGridOutage") == ["base_on_battery"]
    house.restart()
    assert house.minutes(4, "onGrid") == ["base_on_battery", "base_on_grid"]


def test_failed_message_is_tried_again_but_not_once_it_is_old_news(house):
    house.minutes(1, "onGrid")
    house.ifttt.status = None
    assert house.minutes(2, "offGridOutage") == []
    house.ifttt.status = 200
    assert house.minutes(5, "offGridOutage") == ["base_on_battery"]
    house.minutes(5, "onGrid")
    house.ifttt.status = 500
    house.minutes(3, "offGridOutage")
    house.ifttt.status = 200
    assert house.minutes(30, "onGrid") == ["base_on_battery", "base_on_grid"]


@pytest.mark.parametrize("status", [None, 401, 429, 500])
def test_the_key_is_never_in_an_error_or_the_log(house, status, caplog):
    caplog.set_level(logging.DEBUG, logger="root")
    house.ifttt.status = status
    house.minutes(1, "onGrid")
    house.minutes(1, "offGridOutage")
    with pytest.raises(SendError) as error:
        asyncio.run(house.news.send("grid", house.now, test=True))
    kept = json.dumps(house.db.get("ifttt")) + str(error.value) + " ".join(
        r.getMessage() for r in caplog.records if r.name == "root")
    assert KEY not in kept and house.news.state["last"]["error"]


def test_key_can_be_pasted_as_the_address_ifttt_shows():
    assert clean_key(f" https://maker.ifttt.com/use/{KEY}/ ") == KEY
    newer = "v2.abcDEF_123-secret"
    assert clean_key(newer) == newer
    assert clean_key(f"https://maker.ifttt.com/trigger/{{event}}/with/key/{newer}") == newer
    with pytest.raises(ValueError):
        clean_key("https://maker.ifttt.com/")
    for bad in ("", "short", "two words here", "a?b=cdefghij"):
        with pytest.raises(ValueError):
            clean_key(bad)


def test_saving_text_cannot_add_lines_to_the_config(tmp_path):
    path = tmp_path / "c.toml"
    path.write_text("[openevse]\nusername = \"\"\nmiles = [\n  1,\n]\n")
    nasty = 'x"\n[base]\nclient_token = "gone\\'
    write_values(path, {("openevse", "username"): nasty, ("ifttt", "enabled"): True})
    saved = tomllib.loads(path.read_text())
    assert saved["openevse"]["username"] == nasty and "base" not in saved and saved["ifttt"]["enabled"]
    before = path.read_text()
    with pytest.raises(OSError):
        write_values(path, {("openevse", "miles"): [2.5, 3.5]})
    assert path.read_text() == before


# -- the page's settings ------------------------------------------------------


def _app(tmp_path, monkeypatch=None, provider="mock", **environment):
    path = tmp_path / "config.toml"
    ensure_config(path)
    for name, value in environment.items():
        monkeypatch.setenv(name, value)
    config = Config.load(path)
    return make_app(Config(**{**config.__dict__, "provider": provider, "database_path": str(tmp_path / "x.db"),
                              "base_client_token": "t", "base_session_id": "s"}))


def _with(app, work):
    async def run():
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://t") as client:
                return await work(client)

    return asyncio.run(run())


def test_charger_turned_on_and_off_without_a_restart(tmp_path):
    async def work(client):
        post = lambda body, path="settings/ev": client.post(f"/api/{path}", json=body, headers=OURS)
        car = lambda: client.get("/api/summary")
        seen = [(await car()).json()["ev"]]
        assert (await client.get("/api/ev")).status_code == 404
        assert (await post({"enabled": True, "miles_per_kwh": "3.5, 2.5"})).json() == {"error": None}
        ev = (await car()).json()["ev"]
        seen.append((ev["connected"], ev["control"], ev["miles_per_kwh"]))
        assert (await post({"action": "pause"}, "ev/control")).status_code == 403
        await post({"allow_control": True})
        assert (await post({"action": "pause"}, "ev/control")).status_code == 200
        assert (await post({"on": True}, "ev/pause-on-battery")).status_code == 200
        assert (await client.get("/api/settings")).json()["ev"]["pause_on_battery"]
        await post({"enabled": False})
        seen.append((await car()).json()["ev"])
        assert "charger" not in (await client.get("/api/health")).json()["sources"]
        return seen

    assert _with(_app(tmp_path), work) == [None, (True, False, [2.5, 3.5]), None]
    saved = Config.load(tmp_path / "config.toml")
    assert not saved.ev_enabled and saved.ev_control and saved.ev_pause_on_battery
    assert saved.ev_miles_per_kwh == (2.5, 3.5)


def test_secrets_are_kept_but_never_shown_and_do_not_follow_a_new_address(tmp_path):
    async def work(client):
        post = lambda body, path="ev": client.post(f"/api/settings/{path}", json=body, headers=OURS)
        await post({"address": "192.0.2.1", "username": "me", "password": "hunter22"})
        await post({"key": KEY, "enabled": True}, "ifttt")
        first = await client.get("/api/settings")
        assert "hunter22" not in first.text and KEY not in first.text
        await post({"address": "192.0.2.1", "username": "me"})
        kept = Config.load(tmp_path / "config.toml").ev_password
        await post({"address": "192.0.2.66"})
        await post({"key": ""}, "ifttt")
        return first.json(), kept, (await client.get("/api/settings")).json()

    first, kept, last = _with(_app(tmp_path), work)
    assert first["ev"]["has_password"] and first["ifttt"]["has_key"] and first["ifttt"]["enabled"]
    assert kept == "hunter22" and not last["ev"]["has_password"]
    assert not last["ifttt"]["has_key"] and not last["ifttt"]["enabled"]


@pytest.mark.parametrize("path, body", [
    ("ev", {"address": "http://192.0.2.1/other?x=1"}), ("ev", {"address": "me:pw@192.0.2.1"}),
    ("ev", {"miles_per_kwh": "lots"}), ("ev", {"miles_per_kwh": "1,2,3"}), ("ev", {"username": "a\nb"}),
    ("ev", {"model": "wallbox", "serial": "../1"}),
    ("ifttt", {"enabled": True}), ("ifttt", {"key": "nope"}),
])
def test_settings_that_make_no_sense_are_refused_and_nothing_is_saved(tmp_path, path, body):
    async def work(client):
        before = (tmp_path / "config.toml").read_text()
        refused = await client.post(f"/api/settings/{path}", json=body, headers=OURS)
        assert isinstance(refused.json()["detail"], str)
        assert (await client.post(f"/api/settings/{path}", json=body)).status_code == 403
        assert (tmp_path / "config.toml").read_text() == before
        return refused.status_code

    assert _with(_app(tmp_path), work) == 422


def test_settings_from_the_compose_file_are_locked(tmp_path, monkeypatch):
    async def work(client):
        shown = (await client.get("/api/settings")).json()
        refused = await client.post("/api/settings/ev", json={"address": "192.0.2.5"}, headers=OURS)
        allowed = await client.post("/api/settings/ev", json={"allow_control": True}, headers=OURS)
        return shown["ev"]["locked"], shown["ifttt"]["locked"], refused.status_code, allowed.status_code

    app = _app(tmp_path, monkeypatch, OPENEVSE_ADDRESS="192.0.2.1", IFTTT_KEY=KEY)
    assert _with(app, work) == (["address"], ["key"], 422, 200)


def test_a_public_demo_keeps_nothing_and_shows_nothing_of_anyones(tmp_path, monkeypatch):
    (tmp_path / "config.toml").write_text(
        '[collector]\nprovider = "base"\n[base]\nclient_token = "secret1"\nemail = "me@example.com"\n'
        f'[ifttt]\nenabled = true\nkey = "{KEY}"\n[charger]\nenabled = true\naddress = "192.0.2.1"\npassword = "secret2"\n'
        f'[server]\ndatabase_path = "{tmp_path / "x.db"}"\n')
    monkeypatch.setenv("PUBLIC_DEMO", "true")
    config = Config.load(tmp_path / "config.toml")
    before = (tmp_path / "config.toml").read_text()

    async def work(client):
        post = lambda path, body: client.post(f"/api/{path}", json=body, headers=OURS)
        for path, body in (("settings/ev", {"enabled": False}), ("settings/ifttt", {"key": KEY}),
                           ("ifttt/test", {"event": "grid"}), ("polling", {"active": 30, "background": 30}),
                           ("ev/pause-on-battery", {"on": False})):
            refused = await post(path, body)
            assert (refused.status_code, refused.json()["detail"]) == (403, "This is a public demo, so nothing is saved")
        shown = (await client.get("/api/summary")).json()
        everything = "".join([(await client.get(f"/api/{p}")).text for p in ("settings", "summary", "system", "health")])
        assert shown["site"]["public"] and shown["ev"]["charging"]
        assert not any(word in everything for word in ("secret1", "secret2", KEY, "me@example.com", "192.0.2.1"))
        assert (await post("ev/control", {"action": "pause"})).json()["ev"]["paused"]
        return True

    assert config.provider == "mock"
    assert _with(make_app(config), work)
    assert (tmp_path / "config.toml").read_text() == before


def test_a_visitors_clicks_are_undone(monkeypatch):
    from app.chargers import MockCharger

    clock = [1_800_000_000.0]
    monkeypatch.setattr("app.chargers.demo.time.time", lambda: clock[0])
    car = MockCharger(forget_after=300)

    async def work():
        await car.control("pause")
        clock[0] += 200
        early = (await car.fetch()).paused
        clock[0] += 200
        return early, (await car.fetch()).paused

    assert asyncio.run(work()) == (True, False)


def test_changing_the_model(tmp_path):
    async def work(client):
        post = lambda body, path="settings/ev": client.post(f"/api/{path}", json=body, headers=OURS)
        await post({"enabled": True, "address": "192.0.2.1", "username": "me", "password": "hunter22",
                    "allow_control": True})
        assert (await post({"action": "pause"}, "ev/control")).status_code == 200
        # Same address or not, the next one never gets the last one's password.
        await post({"model": "tesla", "address": "192.0.2.1"})
        saved = Config.load(tmp_path / "config.toml")
        assert (saved.ev_model, saved.ev_address, saved.ev_username, saved.ev_password) == ("tesla", "192.0.2.1", "", "")
        ev = (await client.get("/api/summary")).json()["ev"]
        assert (ev["model"], ev["control"]) == ("Tesla Wall Connector", False)
        assert (await post({"action": "pause"}, "ev/control")).status_code == 403
        assert (await post({"model": "zappy"})).status_code == 422
        await post({"model": "wallbox", "address": "192.0.2.1", "username": "a@b.c", "password": "x", "serial": "12"})
        shown = (await client.get("/api/settings")).json()["ev"]
        assert (shown["address"], shown["serial"], shown["has_password"]) == ("", "12", True)
        assert [m["id"] for m in shown["models"] if m["tested"]] == ["openevse"]
        return True

    assert _with(_app(tmp_path), work)


def test_another_chargers_lifetime_count_is_not_energy(tmp_path):
    db = Database(tmp_path / "c.db")
    ev = EVLog(db)
    read = lambda ts, device, total, state=CHARGING: ev.observe(ChargerReading(
        ts=ts, state=state, connected=True, session_kwh=1.0, total_kwh=total, device=device))
    read(0, "aa", 100.0)
    read(60, "aa", 100.1)
    read(360_000, "bb", 1900.0, CONNECTED)
    read(360_060, "bb", 1900.2)
    assert sum(ev.hours(0, 400_000).values()) == pytest.approx(0.3)
    assert [s["ended_at"] is None for s in ev.sessions()] == [True, False]
    db.close()


class Chargers:
    """Two chargers and something that is not one, by address."""

    def __init__(self):
        self.override, self.sent = {}, []

    def __call__(self, request):
        host, path = request.url.host, request.url.path
        if host == "192.0.2.3":
            return httpx.Response(200, text="<html>a printer</html>")
        if host == "192.0.2.4":
            raise httpx.ConnectError("off")
        if path == "/override" and request.method != "GET":
            self.sent.append((host, request.method))
            self.override = json.loads(request.content) if request.method == "POST" else {}
        if path == "/override":
            return httpx.Response(200, json=self.override)
        if path == "/config":
            return httpx.Response(200, json={"max_current_soft": 24, "firmware": "8"})
        return httpx.Response(200, json={
            "state": 254 if self.override else 3, "vehicle": 1, "power": 5000, "total_energy": 100,
            "macaddress": host, "manual_override": 1 if self.override else 0})


def test_moving_to_another_charger_while_running(tmp_path, monkeypatch):
    from app import main
    from app.chargers import login_of
    from app.chargers.openevse import OpenEVSE
    from app.providers import MockProvider

    class Out(MockProvider):
        async def fetch_live(self):
            reading = await super().fetch_live()
            reading.state = "offGridOutage"
            return reading

    chargers, made = Chargers(), []

    def charger(config):
        made.append(OpenEVSE(login_of(config), transport=httpx.MockTransport(chargers)))
        return made[-1]

    monkeypatch.setattr(main, "make_charger", charger)
    monkeypatch.setattr(main, "BasePowerProvider", lambda *_: Out())

    async def work(client):
        post = lambda body, path="settings/ev": client.post(f"/api/{path}", json=body, headers=OURS)
        assert (await post({"enabled": True})).status_code == 422
        assert (await post({"enabled": True, "address": "192.0.2.4"})).json()["error"].startswith("Could not reach")
        assert "not an OpenEVSE" in (await post({"address": "192.0.2.3"})).json()["error"]
        assert (await post({"address": "192.0.2.1", "allow_control": True})).json() == {"error": None}
        await post({"on": True}, "ev/pause-on-battery")
        for _ in range(1000):
            await asyncio.sleep(0.02)
            if chargers.sent:
                break
        assert chargers.sent == [("192.0.2.1", "POST")]
        # Our pause ends with the charger we made it on.
        await post({"miles_per_kwh": "3"})
        assert len(chargers.sent) == 1
        await post({"enabled": False})
        assert chargers.sent[-1] == ("192.0.2.1", "DELETE") and len(chargers.sent) == 2
        assert all(c.client.is_closed for c in made) and len(made) == 3
        return True

    assert _with(_app(tmp_path, provider="base"), work)
