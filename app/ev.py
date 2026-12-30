"""EV history: readings, energy per hour, charging sessions and charger events."""

from __future__ import annotations

from typing import Any

from .chargers.base import CHARGING, ChargerReading
from .database import Database

SCHEMA = """
CREATE TABLE IF NOT EXISTS ev_readings (
    ts INTEGER PRIMARY KEY, state INTEGER NOT NULL, connected INTEGER NOT NULL,
    kw REAL, amps REAL, volts REAL, pilot REAL, temp_c REAL, session_kwh REAL, total_kwh REAL
);
CREATE TABLE IF NOT EXISTS ev_hours (ts INTEGER PRIMARY KEY, kwh REAL NOT NULL);
CREATE TABLE IF NOT EXISTS ev_sessions (
    id INTEGER PRIMARY KEY, started_at INTEGER NOT NULL, ended_at INTEGER,
    kwh REAL NOT NULL DEFAULT 0, seconds INTEGER NOT NULL DEFAULT 0, peak_kw REAL,
    source TEXT NOT NULL DEFAULT 'live'
);
CREATE TABLE IF NOT EXISTS ev_events (
    id INTEGER PRIMARY KEY, ts INTEGER NOT NULL, kind TEXT NOT NULL, detail TEXT
);
CREATE INDEX IF NOT EXISTS idx_ev_events ON ev_events(ts);
"""

# Longer than this between readings and the state in between is unknown.
MAX_STEP = 300


class EVLog:
    def __init__(self, db: Database):
        self.db = db
        with db._lock:
            db._db.executescript(SCHEMA)

    # -- recording ------------------------------------------------------

    def observe(self, r: ChargerReading) -> None:
        if r.starting:
            return
        if r.device and (known := self.db.get("ev_device")) != r.device:
            if known:
                self._new_charger()
            self.db.put("ev_device", r.device)
        last = self.db.one("SELECT * FROM ev_readings ORDER BY ts DESC LIMIT 1")
        if last and r.ts <= last["ts"]:
            return
        # Checked often so a car is noticed quickly, but an empty charger is not
        # worth writing down more than about once a minute.
        if last and not r.connected and not last["connected"] and r.ts - last["ts"] < 55:
            return
        self.db._write(
            "INSERT INTO ev_readings VALUES (?,?,?,?,?,?,?,?,?,?)",
            [(r.ts, r.state, int(r.connected), r.kw, r.amps, r.volts, r.pilot, r.temp_c,
              r.session_kwh, r.total_kwh)],
        )
        step = r.ts - last["ts"] if last else 0
        used = self._energy_since(last, r)
        if used:
            self.add_energy(last["ts"], r.ts, used)

        was_connected = bool(last and last["connected"])
        was_charging = bool(last and last["state"] == CHARGING)
        # The session counter falls when the car was unplugged. It also falls when the
        # charger loses power, because it saves only every 5 minutes, but then the
        # lifetime counter falls with it.
        reloaded = bool(last) and None not in (r.total_kwh, last["total_kwh"]) and r.total_kwh < last["total_kwh"]
        session = self.current_session()
        # Some chargers also show the previous charge until the next one starts. Others may
        # start counting again after a pause, and nothing but the count says which it was.
        unused = bool(session) and session["kwh"] < 0.05
        same_car = was_connected and (
            reloaded or unused or (r.total_kwh is None and step <= MAX_STEP)
            or r.session_kwh >= (last["session_kwh"] or 0) - 0.5)

        if was_connected and session and not (r.connected and same_car):
            self._finish(session, last["ts"] if step > MAX_STEP else r.ts, used if not r.connected else 0)
            session = {}
            if was_charging:
                self.event(r.ts, "stopped")
            self.event(r.ts, "unplugged", f"{self._last_kwh():.1f}")
            was_charging = False
        elif not was_connected and not r.connected and used > 0.1 and step > MAX_STEP:
            # A whole charge happened while nobody was watching.
            self._insert(last["ts"], r.ts, used, 0, None, "gap")

        if r.connected and not session:
            # A car unplugged while the charger had no power leaves its total behind,
            # so count only what was used since the last reading.
            kwh, seconds, began = r.session_kwh, r.session_seconds, r.ts
            if not last:
                began -= min(seconds, 86400 * 3)
            else:
                kwh, seconds = min(kwh, used), min(seconds, step) if used else 0
            self._insert(began, None, kwh, seconds, r.kw, "live")
            self.event(r.ts, "plugged_in")
            was_charging = False
        elif r.connected and session:
            # Added up here rather than copied, as the charger's own count can go back.
            if step <= MAX_STEP:
                charged = step if was_charging else 0
            else:
                charged = min(step, max(0, r.session_seconds - session["seconds"]))
            self.db._write(
                "UPDATE ev_sessions SET kwh=kwh+?, seconds=seconds+?, "
                "peak_kw=MAX(COALESCE(peak_kw,0),?) WHERE id=?",
                [(used, charged, r.kw, session["id"])],
            )
        if r.charging and not was_charging:
            self.event(r.ts, "charging")
        elif was_charging and r.connected and not r.charging and not r.fault:
            self.event(r.ts, "stopped", f"{self._last_kwh():.1f}")

    def _new_charger(self) -> None:
        """Another charger has its own counters, so the old ones must not be compared."""
        last, session = self.latest(), self.current_session()
        if session:
            self._finish(session, last.get("ts") or session["started_at"], 0)
        if last:
            self.db._write("UPDATE ev_readings SET total_kwh=NULL, session_kwh=NULL, connected=0 WHERE ts=?", [(last["ts"],)])

    def _energy_since(self, last: dict[str, Any], r: ChargerReading) -> float:
        if not last:
            return 0.0
        if r.total_kwh is not None and last["total_kwh"] is not None:
            used = r.total_kwh - last["total_kwh"]
        elif r.total_kwh is None and last["total_kwh"] is None and last["session_kwh"] is not None:
            # No lifetime counter, so go by this charge's. One that fell has started again.
            used = r.session_kwh - last["session_kwh"]
            if used < 0:
                used = r.session_kwh
        else:
            return 0.0
        hours = (r.ts - last["ts"]) / 3600
        # A counter reset or import is not energy. 25 kW is beyond any home charger.
        return used if 0 < used <= max(0.05, hours * 25) else 0.0

    def add_energy(self, start: int, end: int, kwh: float) -> None:
        """Spread energy evenly over the hours it was used in."""
        rows, at = [], start
        while at < end:
            hour = at // 3600 * 3600
            until = min(end, hour + 3600)
            rows.append((hour, kwh * (until - at) / (end - start)))
            at = until
        self.db._write(
            "INSERT INTO ev_hours VALUES (?,?) ON CONFLICT(ts) DO UPDATE SET kwh=kwh+excluded.kwh", rows
        )

    def add_past(self, start: int, end: int, kwh: float, estimated: bool) -> None:
        if self.db.one("SELECT id FROM ev_sessions WHERE started_at < ? AND COALESCE(ended_at, 9e18) > ?",
                       (end, start)):
            raise ValueError("There is already a charge recorded in that time")
        self.add_energy(start, end, kwh)
        self._insert(start, end, kwh, 0 if estimated else end - start, None,
                     "estimate" if estimated else "added")

    def _insert(self, start, end, kwh, seconds, peak, source) -> None:
        self.db._write(
            "INSERT INTO ev_sessions(started_at, ended_at, kwh, seconds, peak_kw, source) "
            "VALUES (?,?,?,?,?,?)",
            [(start, end, kwh, seconds, peak, source)],
        )

    def _finish(self, session: dict[str, Any], ts: int, extra: float) -> None:
        self.db._write(
            "UPDATE ev_sessions SET ended_at=MAX(?, started_at), kwh=kwh+? WHERE id=?",
            [(ts, extra, session["id"])],
        )

    def _last_kwh(self) -> float:
        return self.db.one("SELECT kwh FROM ev_sessions WHERE source='live' ORDER BY id DESC LIMIT 1").get("kwh") or 0.0

    def event(self, ts: int, kind: str, detail: str | None = None) -> None:
        self.db._write("INSERT INTO ev_events(ts, kind, detail) VALUES (?,?,?)", [(ts, kind, detail)])

    def prune(self, before: int) -> None:
        self.db._write("DELETE FROM ev_readings WHERE ts < ?", [(before,)])

    # -- reading --------------------------------------------------------

    def current_session(self) -> dict[str, Any]:
        return self.db.one("SELECT * FROM ev_sessions WHERE ended_at IS NULL ORDER BY id DESC")

    def latest(self) -> dict[str, Any]:
        return self.db.one("SELECT * FROM ev_readings ORDER BY ts DESC LIMIT 1")

    def kw_at(self, ts: int) -> float:
        """Car power at a moment, or 0 when it is not known."""
        row = self.db.one(
            "SELECT kw FROM ev_readings WHERE ts BETWEEN ? AND ? ORDER BY ABS(ts - ?) LIMIT 1",
            (ts - 150, ts + 150, ts),
        )
        return row.get("kw") or 0.0

    def hours(self, start: int, end: int) -> dict[int, float]:
        return {
            r["ts"]: r["kwh"]
            for r in self.db.query("SELECT ts, kwh FROM ev_hours WHERE ts >= ? AND ts < ?", (start, end))
        }

    def series(self, start: int, end: int, bucket: int) -> list[dict[str, Any]]:
        return self.db.query(
            """SELECT ts/?*? AS t, AVG(kw) kw, AVG(amps) amps, AVG(temp_c) temp
               FROM ev_readings WHERE ts >= ? AND ts < ? GROUP BY 1 ORDER BY 1""",
            (bucket, bucket, start, end),
        )

    def beside_home(self, start: int, end: int, bucket: int) -> dict[int, float]:
        """Car power at the very moments Base measured the house, per bucket.

        Averaging each meter over its own moments instead makes the house appear
        to drop to nothing whenever charging starts or stops.
        """
        rows = self.db.query(
            """SELECT r.ts/?*? AS t, AVG(MIN(r.home_kw, COALESCE(
                 (SELECT e.kw FROM ev_readings e WHERE e.ts <= r.ts + 10 AND e.ts > r.ts - 150
                  ORDER BY e.ts DESC LIMIT 1), 0))) kw
               FROM readings r WHERE r.ts >= ? AND r.ts < ? AND r.home_kw IS NOT NULL GROUP BY 1""",
            (bucket, bucket, start, end),
        )
        return {r["t"]: r["kw"] for r in rows}

    def sessions(self, start: int = 0, end: int = 2**53) -> list[dict[str, Any]]:
        return self.db.query(
            """SELECT id, started_at, ended_at, kwh, seconds, peak_kw, source FROM ev_sessions
               WHERE started_at < ? AND COALESCE(ended_at, 9e18) >= ? AND (kwh > 0.05 OR ended_at IS NULL)
               ORDER BY started_at DESC""",
            (end, start),
        )

    def events(self, start: int = 0, end: int = 2**53, limit: int = 1000) -> list[dict[str, Any]]:
        return self.db.query(
            "SELECT ts, kind, detail FROM ev_events WHERE ts >= ? AND ts < ? ORDER BY ts DESC, id DESC LIMIT ?",
            (start, end, limit),
        )
