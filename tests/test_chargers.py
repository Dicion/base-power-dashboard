"""The chargers nobody here has. Answers are from the libraries people use with them."""

from __future__ import annotations

import asyncio
import base64
import json
from datetime import datetime

import httpx
import pytest

from app.chargers import MODELS, can_control, cognito, make_charger
from app.chargers.base import (
    CHARGING, CONNECTED, FAULT, NOT_CONNECTED, SLEEPING, ChargerError, ChargerReading, ControlError, Login,
    LoginRefused, NotACharger,
)
from app.collector import describe
from app.config import Config, ConfigError
from app.database import Database
from app.ev import EVLog

TESLA = {
    "vitals": '{"contactor_closed":true,"vehicle_connected":true,"session_s":600,"grid_v":240.0,'
              '"vehicle_current_a":32.0,"pcba_temp_c":31.5,"session_energy_wh":1280.5,"evse_state":11,'
              '"input_thermopile_uv":nan',  # not JSON twice over, as it sometimes is
    "lifetime": '{"energy_wh":386204,"charge_starts":175}',
    "version": '{"firmware_version":"24.36.3","serial_number":"PGT1"}',
}
GRIZZL_E = {
    "curMeas1": 22.17, "voltMeas1": 236, "powerMeas": 5234, "state": 4, "pilot": 1, "sessionTime": 600,
    "sessionEnergy": 1.5, "totalEnergy": 577.4, "temperature1": 20, "RSSI": -60, "currentSet": 32,
    "verFWMain": " 1.2.3 ", "verFWWifi": "4.5", "serialNum": "GR-1",
}
EMPORIA = {
    "status": {"charger_status": "CHARGING"}, "session_active": True, "active_charging_minutes": 42,
    "energy_delivered": 12.35, "charging_rate_kw": 7.68, "charging_rate_amps": 32.0, "offered_amps": 40.0,
    "plug_in": "2026-11-01T18:30:00Z",
}
WALLBOX = {
    "charging_power": 7.4, "status_id": 193, "added_energy": 44.697, "charging_time": 3600,
    "config_data": {"max_charging_current": 24, "software": {"currentVersion": "5.5.10"}},
}


def fetch(model, answer, login=Login("192.0.2.1", "me@example.com", "pw"), times=1):
    async def run():
        charger = MODELS[model](login, transport=httpx.MockTransport(answer))
        try:
            for _ in range(times):
                reading = await charger.fetch()
            return reading
        finally:
            await charger.close()

    return asyncio.run(run())


def tesla(**changed):
    pages = {**TESLA, **changed}
    return lambda request: httpx.Response(200, text=pages[request.url.path.rsplit("/", 1)[1]])


def test_tesla():
    r = fetch("tesla", tesla())
    assert (r.state, r.connected, r.kw, r.amps, r.temp_c) == (CHARGING, True, 7.68, 32.0, 31.5)
    assert (r.session_kwh, r.total_kwh, r.device) == (1.2805, 386.204, "tesla:PGT1")
    idle = '{"evse_state":1,"vehicle_connected":false,"grid_v":240,"vehicle_current_a":0.4}'
    r = fetch("tesla", tesla(vitals=idle))
    assert (r.state, r.connected, r.kw) == (NOT_CONNECTED, False, 0)


def grizzl_e(seen=None, **changed):
    def answer(request):
        if seen is not None:
            seen.append((request.method, request.url.path, request.headers.get("authorization")))
        return httpx.Response(200, json={**GRIZZL_E, **changed})

    return answer


def test_grizzl_e():
    seen = []
    r = fetch("grizzl-e", grizzl_e(seen))
    assert (r.state, r.connected, r.kw, r.amps, r.session_kwh, r.total_kwh) == (CHARGING, True, 5.234, 22.17, 1.5, 577.4)
    assert (r.max_amps, r.device, r.info["firmware"]) == (32, "grizzl-e:GR-1", "1.2.3")
    assert seen == [("POST", "/main", "Basic " + base64.b64encode(b"me@example.com:pw").decode())]
    for code, pilot, expected in ((2, 0, (NOT_CONNECTED, False)), (5, 1, (CONNECTED, True)),
                                  (6, 1, (SLEEPING, True)), (6, 0, (SLEEPING, False)), (7, 0, (FAULT, False))):
        r = fetch("grizzl-e", grizzl_e(state=code, pilot=pilot))
        assert (r.state, r.connected) == expected


class Cloud:
    """Emporia and Wallbox, with their sign-ins, and a list of what was asked."""

    def __init__(self, status, refuse=False, chargers=1):
        self.status, self.refuse, self.chargers = status, refuse, chargers
        self.asked, self.spoil, self.told, self.answer = [], False, [], 200

    def __call__(self, request):
        url, action = request.url, request.headers.get("x-amz-target", "").rsplit(".", 1)[-1]
        self.asked.append(action or url.path)
        if url.host.startswith("cognito"):
            if self.refuse:
                return httpx.Response(400, json={"__type": "NotAuthorizedException"})
            if action == "InitiateAuth" and b"USER_SRP_AUTH" in request.content:
                return httpx.Response(200, json={"ChallengeName": "PASSWORD_VERIFIER", "ChallengeParameters": {
                    "USER_ID_FOR_SRP": "id", "SALT": "ab", "SRP_B": "feedface", "SECRET_BLOCK": "c2VjcmV0"}})
            assert b'"pw"' not in request.content
            return httpx.Response(200, json={"AuthenticationResult": {
                "IdToken": "good", "RefreshToken": "again", "ExpiresIn": 3600}})
        if url.host == "user-api.wall-box.com":
            if self.refuse:
                return httpx.Response(401)
            return httpx.Response(200, json={"data": {"attributes": {
                "token": "good", "refresh_token": "again", "ttl": 4e12}}})
        assert request.headers["authorization"] == "Bearer good"
        if self.spoil:
            self.spoil = False
            return httpx.Response(401)
        if request.method == "POST":
            self.told.append((url.path, json.loads(request.content)))
            return httpx.Response(self.answer, json={})
        if url.path.endswith("/devices"):
            return httpx.Response(200, json={"devices": [{"device_type": "MONITOR", "device_id": "M"}] + [
                {"device_type": "EV_CHARGER", "device_id": f"E{n}", "display_name": f"Bay {n}"} for n in range(self.chargers)]})
        if url.path.endswith("/groups"):
            return httpx.Response(200, json={"result": {"groups": [
                {"chargers": [{"id": n, "name": f"Bay {n}"} for n in range(self.chargers)]}]}})
        return httpx.Response(200, json=self.status)


def test_emporia_signs_in_once_and_renews_when_told_to():
    cloud = Cloud(EMPORIA)
    r = fetch("emporia", cloud, times=2)
    assert (r.state, r.connected, r.kw, r.session_kwh, r.session_seconds) == (CHARGING, True, 7.68, 12.35, 2520)
    assert r.total_kwh is None and r.device == "emporia:E0"
    assert cloud.asked == ["InitiateAuth", "RespondToAuthChallenge", "/v1/customers/devices",
                           "/v1/customers/evse/control", "/v1/customers/evse/control"]
    cloud = Cloud({**EMPORIA, "status": {"charger_status": "DISCONNECTED_OFF"}, "energy_delivered": None})
    cloud.spoil = True
    r = fetch("emporia", cloud)
    assert (r.state, r.connected, r.session_kwh) == (NOT_CONNECTED, False, 0)
    assert cloud.asked[:5] == ["InitiateAuth", "RespondToAuthChallenge", "/v1/customers/devices",
                               "InitiateAuth", "/v1/customers/devices"]


def test_wallbox():
    cloud = Cloud(WALLBOX)
    r = fetch("wallbox", cloud, times=2)
    assert (r.state, r.connected, r.kw, r.session_kwh, r.max_amps) == (CHARGING, True, 7.4, 44.697, 24)
    assert r.info["firmware"] == "5.5.10" and r.total_kwh is None
    assert cloud.asked == ["/users/signin", "/v3/chargers/groups", "/chargers/status/0", "/chargers/status/0"]
    for code, state in ((161, NOT_CONNECTED), (181, CONNECTED), (210, CONNECTED), (209, NOT_CONNECTED), (14, FAULT)):
        assert fetch("wallbox", Cloud({**WALLBOX, "status_id": code})).state == state


@pytest.mark.parametrize("model", ["emporia", "wallbox"])
def test_trouble_with_an_account_is_told_plainly(model):
    status = EMPORIA if model == "emporia" else WALLBOX
    with pytest.raises(LoginRefused, match="did not accept the email and password"):
        fetch(model, Cloud(status, refuse=True))
    with pytest.raises(ChargerError, match="has no"):
        fetch(model, Cloud(status, chargers=0))
    with pytest.raises(ChargerError, match=r"serial number of one: E?0 \(Bay 0\), E?1 \(Bay 1\)"):
        fetch(model, Cloud(status, chargers=2))
    assert fetch(model, Cloud(status, chargers=2), Login("", "a@b.c", "pw", "77")).device == f"{model}:77"


def tell(model, answer, *orders):
    async def run():
        charger = MODELS[model](Login("192.0.2.1", "me@example.com", "pw"), transport=httpx.MockTransport(answer))
        try:
            for action in orders:
                await charger.control(action)
        finally:
            await charger.close()

    asyncio.run(run())


def test_pausing_and_resuming():
    cloud = Cloud(WALLBOX)
    tell("wallbox", cloud, "pause", "resume")
    assert cloud.told == [("/v3/chargers/0/remote-action", {"action": 2}), ("/v3/chargers/0/remote-action", {"action": 1})]
    cloud.answer = 403
    with pytest.raises(ChargerError, match="admin rights"):
        tell("wallbox", cloud, "pause")
    cloud = Cloud(EMPORIA)
    tell("emporia", cloud, "pause", "resume")
    assert cloud.told == [("/v1/customers/evse/control", {"device_id": "E0", "command": word})
                          for word in ("TURN_OFF", "TURN_ON")]
    told = []

    def page(request):
        told.append((request.method, request.url.path, request.content))
        return httpx.Response(200)

    tell("grizzl-e", page, "pause", "resume")
    assert told == [("POST", "/pageEvent", b"evseEnabled=1"), ("POST", "/pageEvent", b"evseEnabled=0")]
    with pytest.raises(ControlError):
        tell("tesla", page, "pause")


def test_a_pause_is_recognised():
    assert fetch("wallbox", Cloud({**WALLBOX, "status_id": 182})).paused
    assert not fetch("wallbox", Cloud(WALLBOX)).paused
    assert fetch("emporia", Cloud({**EMPORIA, "status": {"charger_status": "CONNECTED_OFF"}})).paused
    assert fetch("grizzl-e", grizzl_e(evseEnabled=1, state=3)).paused
    assert not fetch("grizzl-e", grizzl_e(evseEnabled=0, state=3)).paused
    assert fetch("grizzl-e", grizzl_e(state=6)).paused


def test_signing_in_matches_amazons_own_method():
    # The expected answer came from pycognito 2024.5, given the same numbers.
    challenge = {"USER_ID_FOR_SRP": "id-1", "SALT": "a1b2c3", "SRP_B": "feedface" * 8, "SECRET_BLOCK": "c2VjcmV0"}
    proof = cognito.prove("us-east-2_abcDEF", "correct horse", challenge, 0x1234567890ABCDEF,
                          datetime(2026, 12, 3, 4, 5, 6))
    assert proof["TIMESTAMP"] == "Thu Dec 3 04:05:06 UTC 2026"
    assert proof["PASSWORD_CLAIM_SIGNATURE"] == "hxImxeGX4iQNufEjZZ1XdwEDS2Kz3Y74hOXD08OVNUY="


@pytest.mark.parametrize("model", ["openevse", "tesla", "grizzl-e"])
@pytest.mark.parametrize("answer", [httpx.Response(200, text="<html>a printer</html>"), httpx.Response(200, json=[]),
                                    httpx.Response(200, json={"hello": 1})])
def test_something_else_at_the_address(model, answer):
    with pytest.raises(NotACharger) as told:
        fetch(model, lambda _: answer)
    assert MODELS[model].name in describe(told.value, "The charger")


def test_every_model_is_complete():
    for name, kind in MODELS.items():
        assert name == kind.id and kind.name and 10 <= kind.every <= 100
        assert set(kind.boxes) <= {"address", "username", "password", "serial"}
        assert any(box.required for box in kind.boxes.values())
        config = Config(ev_model=name, ev_control=True)
        assert can_control(config) == bool(kind.controls) and kind.controls <= {"pause", "current", "limit"}
        if "current" not in kind.controls:
            with pytest.raises(ControlError):
                asyncio.run(kind(Login("192.0.2.1", "a", "b")).control("current", 16))
        with pytest.raises(ValueError, match="missing"):
            make_charger(config)


# -- counting without a lifetime counter ----------------------------------------


def test_a_charger_with_no_lifetime_counter_is_still_counted(tmp_path):
    db = Database(tmp_path / "c.db")
    ev = EVLog(db)

    def see(minute, session, state=CHARGING):
        ev.observe(ChargerReading(ts=minute * 60, state=state, connected=state in (CONNECTED, CHARGING),
                                  kw=6.0, session_kwh=session, device="x"))

    see(0, 9.0, NOT_CONNECTED)  # still showing the charge before
    see(2, 9.0, CONNECTED)
    for minute, session in ((3, 0.0), (4, 0.1), (5, 0.2), (6, 0.3)):
        see(minute, session)
    see(7, 0.3, NOT_CONNECTED)
    for minute, session in ((9, 0.0), (10, 0.1)):
        see(minute, session)
    see(11, 0.0, CONNECTED)  # started counting again after a pause
    see(12, 0.1)
    assert [round(s["kwh"], 3) for s in ev.sessions()] == [0.2, 0.3]
    assert sum(ev.hours(0, 3600).values()) == pytest.approx(0.5)
    db.close()


# -- settings -------------------------------------------------------------------


def _config(tmp_path, text, **environment):
    path = tmp_path / "c.toml"
    path.write_text(text)
    return Config.load(path)


def test_settings_from_before_there_were_other_models_still_work(tmp_path, monkeypatch):
    old = '[openevse]\nenabled = true\naddress = "192.0.2.1"\npassword = "secret"\nallow_control = true\n'
    config = _config(tmp_path, old)
    assert (config.ev_enabled, config.ev_model, config.ev_address, config.ev_password) == (
        True, "openevse", "192.0.2.1", "secret")
    # What the page saved since then wins.
    config = _config(tmp_path, old + "[charger]\nenabled = false\n")
    assert not config.ev_enabled and config.ev_address == "192.0.2.1"
    # Another model gets nothing of it.
    config = _config(tmp_path, old + '[charger]\nmodel = "grizzl-e"\n')
    assert (config.ev_enabled, config.ev_address, config.ev_password) == (False, "", "")
    monkeypatch.setenv("OPENEVSE_ADDRESS", "192.0.2.8")
    assert _config(tmp_path, "").ev_address == "192.0.2.8"
    monkeypatch.setenv("CHARGER_ADDRESS", "192.0.2.9")
    monkeypatch.setenv("CHARGER_MODEL", "Tesla")
    config = _config(tmp_path, old)
    assert (config.ev_address, config.ev_model) == ("192.0.2.9", "tesla")


def test_an_unknown_model_in_the_file_is_explained(tmp_path):
    with pytest.raises(ConfigError, match="openevse, tesla"):
        _config(tmp_path, '[charger]\nmodel = "zappy"\n')
