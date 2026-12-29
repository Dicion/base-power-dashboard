from __future__ import annotations

import sqlite3
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from app.battery import capacity_kwh, estimate_soc
from app.config import Config, ConfigError, ensure_config
from app.config_writer import write_values
from app.database import Database, IncidentTracker
from app.models import Reading, Usage
from app.providers.base import BasePowerProvider, apply_voltage, parse_energy, parse_overview, parse_snapshot
from app.reports import Reports, _span

CENTRAL = ZoneInfo("America/Chicago")


@pytest.fixture
def db(tmp_path):
    database = Database(tmp_path / "test.db")
    yield database
    database.close()


def ts(text: str) -> int:
    return int(datetime.fromisoformat(text).replace(tzinfo=CENTRAL).timestamp())


# Shapes below are what the live API returned on 2026-12-29.


def test_idle_battery_reads_zero_not_unknown():
    reading = parse_snapshot({"snapshot": {
        "wifi": {"status": "BATTERY_WIFI_CONNECTION_STATUS_NOT_CONNECTED", "ssid": "x"},
        "onGrid": {
            "observedAt": "2026-12-29T19:32:44Z",
            "powerFlow": {"fromGridKw": 1.7, "nonSolarToHomeKw": 1.7, "toHomeKw": 1.7},
            "estimatedBackupHoursAt750Watts": 49.13,
        },
    }})
    assert (reading.home_kw, reading.battery_kw, reading.soc) == (1.7, 0.0, None)
    assert reading.wifi["status"] == "NOT_CONNECTED"


def test_no_telemetry_has_no_numbers():
    reading = parse_snapshot({"snapshot": {"telemetryUnavailable": {}}})
    assert reading.state == "telemetryUnavailable"
    assert reading.home_kw is None and reading.battery_kw is None


def test_finished_grid_support_is_not_active():
    usage = parse_overview({"gridSupportIntervals": [
        {"intervalStart": "2026-12-29T17:30:00Z", "intervalEnd": "2026-12-29T17:45:00Z"}]})
    assert usage.support[0][1] - usage.support[0][0] == 900


def test_days_before_service_are_missing_not_zero():
    rows = parse_energy([
        {"intervalStart": "2026-11-29T06:00:00Z", "estimatedCost": {}},
        {"intervalStart": "2026-12-28T06:00:00Z", "energyToHomeKwh": 20.4,
         "estimatedCost": {"gridEnergyCents": 306.6}},
    ])
    assert len(rows) == 1 and rows[0][4] == pytest.approx(3.066)


def test_short_sag_between_polls_is_kept():
    samples = {"samples": [
        {"observedAt": "2026-12-29T19:00:00Z", "voltageV": 180},
        {"observedAt": "2026-12-29T19:01:02Z", "voltageV": 201},
        {"observedAt": "2026-12-29T19:01:04Z", "voltageV": 245},
    ]}
    reading = Reading(ts=0)
    seen = ts("2026-12-29T13:01:00")
    apply_voltage(reading, samples, seen)
    assert (reading.voltage_v, reading.v_min) == (245, 201)


async def _call_control():
    provider = BasePowerProvider("https://example.invalid", "a", "b", "c")
    try:
        await provider._call("BatteryService/StartManualBackup")
    finally:
        await provider.close()


def test_control_methods_are_refused():
    import asyncio

    with pytest.raises(PermissionError):
        asyncio.run(_call_control())


def test_charge_estimate():
    core = capacity_kwh({"batteries": [{"generation": "GEN3", "variant": "SINGLE"}]})
    assert core == 39.2
    assert estimate_soc(49.13, core) == 100.0
    assert estimate_soc(20, core) == pytest.approx(44.7)
    assert estimate_soc(20, None) is None


def test_outage_spans_unknown_readings_and_closes(db):
    tracker = IncidentTracker(db, 228, 252)
    for when, state in ((0, "onGrid"), (60, "offGridOutage"), (120, "telemetryUnavailable"),
                        (180, "offGridOutage"), (240, "onGrid")):
        tracker.observe(Reading(ts=when, state=state))
    assert [(i["started_at"], i["ended_at"]) for i in db.incidents(kinds=["outage"])] == [(60, 240)]


def test_switch_log_has_an_entry_each_way(db, tmp_path):
    tracker = IncidentTracker(db, 228, 252)
    readings = [
        Reading(ts=0, state="onGrid", battery_kw=0.0),
        Reading(ts=60, state="offGridOutage", battery_kw=6.0, soc=100),
        Reading(ts=660, state="offGridOutage", battery_kw=6.0, soc=97),
        Reading(ts=1260, state="onGrid", battery_kw=-1.0, essential_h=40),
        Reading(ts=5000, state="offGridOutage", battery_kw=1.0, soc=96),
    ]
    for reading in readings:
        tracker.observe(reading)
    db.save_readings(readings)
    again, back, out = Reports(db, Config(capacity_kwh=39.2, path=tmp_path / "c")).switches()
    assert (out["to"], out["ts"], out["soc"], out["ongoing"]) == ("battery", 60, 100, False)
    assert (back["to"], back["ts"], back["seconds"]) == ("grid", 1260, 1200)
    assert back["used_kwh"] == pytest.approx(2.0, abs=0.01)
    assert (again["to"], again["ongoing"]) == ("battery", True)


def test_low_voltage_keeps_the_worst_value(db):
    tracker = IncidentTracker(db, 228, 252)
    for when, low in ((0, 240), (60, 220), (120, 205), (180, 215), (240, 239)):
        tracker.observe(Reading(ts=when, state="onGrid", v_min=low, v_max=241))
    (incident,) = db.incidents(kinds=["voltage_low"])
    assert (incident["started_at"], incident["ended_at"], incident["extreme"]) == (60, 240, 205)


def test_brief_cloud_failure_is_not_an_incident(db):
    tracker = IncidentTracker(db, 228, 252)
    tracker.poll_failed(0)
    tracker.observe(Reading(ts=60, state="onGrid"))
    tracker.poll_failed(1000)
    tracker.poll_failed(1300)
    assert [i["started_at"] for i in db.incidents(kinds=["cloud_unreachable"])] == [1000]


def test_growing_support_interval_stays_one_incident(db):
    db.save_usage(Usage(support=[(1000, 1900)]))
    db.save_usage(Usage(support=[(1000, 2800)]))
    db.save_usage(Usage(support=[(1200, 2800), (9000, 9900)]))
    assert [(i["started_at"], i["ended_at"]) for i in db.incidents()] == [(9000, 9900), (1000, 2800)]


def test_flows_skip_holes(db):
    db.save_readings([
        Reading(ts=0, state="onGrid", battery_kw=2.0),
        Reading(ts=600, state="onGrid", battery_kw=-1.0),
        Reading(ts=1200, state="onGrid", battery_kw=5.0),
        Reading(ts=90000, state="onGrid", battery_kw=0.0),
    ])
    flows = db.flows(0, 100000)
    assert flows["discharged"] == pytest.approx(2 / 6, abs=0.001)
    assert flows["charged"] == pytest.approx(1 / 6, abs=0.001)
    assert flows["covered"] == 1200


def test_day_total_uses_local_midnight_and_prefers_finished_total(db, tmp_path):
    reports = Reports(db, Config(timezone="America/Chicago", path=tmp_path / "c.toml"))
    db.save_usage(Usage(hours=[
        (ts("2026-11-30T23:00:00"), 1.0, 0, 0, 0.1),
        (ts("2026-12-01T00:00:00"), 2.0, 0, 0, 0.2),
    ]))
    db.save_days([(ts("2026-12-01T00:00:00"), 30.0, 0, 0, 4.0)])
    days = reports.daily(date(2026, 11, 30), date(2026, 12, 1))
    assert days[date(2026, 11, 30)]["home"] == 1.0
    assert days[date(2026, 12, 1)]["home"] == 30.0
    report = reports.report("month", date(2026, 12, 15))
    assert report["total"]["cost"] == 4.0 and len(report["buckets"]) == 31


@pytest.mark.parametrize("period, day, first, last", [
    ("week", date(2026, 12, 29), date(2026, 12, 27), date(2027, 1, 2)),
    ("month", date(2028, 2, 10), date(2028, 2, 1), date(2028, 2, 29)),
])
def test_report_periods(period, day, first, last):
    start, end, before, after = _span(period, day)
    assert (start, end) == (first, last)
    assert _span(period, before)[1] == before and _span(period, after)[0] == after


def test_first_start_makes_a_private_config_and_never_replaces_one(tmp_path):
    path = tmp_path / "config" / "config.toml"
    ensure_config(path)
    assert Config.load(path).provider == "mock" and path.stat().st_mode & 0o077 == 0
    path.write_text("[display]\nsite_name = 'Mine'\n")
    ensure_config(path)
    assert Config.load(path).site_name == "Mine"


def test_saving_together_is_all_or_nothing(db):
    with pytest.raises(RuntimeError), db.together():
        db.put("a", 1)
        raise RuntimeError
    assert db.get("a") is None
    with db.together():
        db.put("a", 1)
        db.put("b", 2)
    assert (db.get("a"), db.get("b")) == (1, 2)


def test_settings_from_the_environment(tmp_path, monkeypatch):
    path = tmp_path / "config.toml"
    ensure_config(path)
    assert not Config.load(path).ev_enabled and not Config.load(path).ev_control
    write_values(path, {("display", "site_name"): "From the file"})
    monkeypatch.setenv("OPENEVSE_ENABLED", "True")
    monkeypatch.setenv("OPENEVSE_ADDRESS", " 192.0.2.7 ")
    monkeypatch.setenv("OPENEVSE_MILES_PER_KWH", "3.5, 2.5")
    monkeypatch.setenv("SITE_NAME", "")
    config = Config.load(path)
    assert config.ev_enabled and config.ev_address == "192.0.2.7"
    assert config.ev_miles_per_kwh == (2.5, 3.5) and config.site_name == "From the file"
    monkeypatch.setenv("OPENEVSE_ENABLED", "maybe")
    with pytest.raises(ConfigError, match="OPENEVSE_ENABLED.*true or false"):
        Config.load(path)


def test_history_that_cannot_be_written_stops_the_start(tmp_path):
    Database(tmp_path / "x.db").close()
    (tmp_path / "x.db").chmod(0o444)
    with pytest.raises(sqlite3.OperationalError):
        Database(tmp_path / "x.db")


def test_config_saved_by_a_windows_editor(tmp_path):
    path = tmp_path / "config.toml"
    path.write_bytes(b"\xef\xbb\xbf[collector]\r\nprovider = \"mock\"\r\n")
    write_values(path, {("collector", "provider"): "base"})
    assert Config.load(path).provider == "base"
    path.write_text("provider = oops")
    with pytest.raises(ConfigError, match="mistake"):
        Config.load(path)


def test_saving_the_login_keeps_the_rest_of_the_file(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text('# note\n[collector]\nprovider = "mock"\n\n[base]\n[display]\nsite_name = "Home"\n')
    write_values(path, {("collector", "provider"): "base", ("base", "client_token"): 'a"b'})
    config = Config.load(path)
    assert (config.provider, config.base_client_token, config.site_name) == ("base", 'a"b', "Home")
    assert path.read_text().startswith("# note")
    assert path.stat().st_mode & 0o777 == 0o600
