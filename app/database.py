from __future__ import annotations

import json
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterable, Iterator

from .models import OUTAGE_STATES, Reading, Usage

# Base refreshes a snapshot every 1-5 minutes. Longer than this between two
# readings is a hole, and nothing is assumed about what happened inside it.
MAX_STEP = 660
GAP_INCIDENT = 900
# Older than this and a reading says nothing about now. Above the slowest polling rate.
GRID_FRESH = 660

SCHEMA = """
CREATE TABLE IF NOT EXISTS readings (
    ts INTEGER PRIMARY KEY, state TEXT NOT NULL,
    home_kw REAL, grid_kw REAL, battery_kw REAL, solar_kw REAL,
    voltage_v REAL, v_min REAL, v_max REAL,
    soc REAL, backup_h REAL, essential_h REAL
);
CREATE TABLE IF NOT EXISTS quarters (
    ts INTEGER PRIMARY KEY, home_kw REAL, backup_h REAL, essential_h REAL
);
CREATE TABLE IF NOT EXISTS hours (
    ts INTEGER PRIMARY KEY, home_kwh REAL, solar_kwh REAL, export_kwh REAL, cost REAL
);
CREATE TABLE IF NOT EXISTS days (
    ts INTEGER PRIMARY KEY, home_kwh REAL, solar_kwh REAL, export_kwh REAL, cost REAL
);
CREATE TABLE IF NOT EXISTS incidents (
    id INTEGER PRIMARY KEY, type TEXT NOT NULL,
    started_at INTEGER NOT NULL, ended_at INTEGER, extreme REAL
);
CREATE INDEX IF NOT EXISTS idx_incidents ON incidents(type, started_at);
CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT NOT NULL, updated INTEGER NOT NULL);
"""


class Database:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        # Not WAL: it needs shared memory, which folders shared from Windows, a Mac
        # or a network drive may not support. FULL, because power cuts happen here.
        self._db.execute("PRAGMA journal_mode=DELETE")
        self._db.execute("PRAGMA synchronous=FULL")
        self._db.executescript(SCHEMA)
        # A read-only file opens without complaint. Find out now, not by losing history.
        self.put("opened", None)

    def close(self) -> None:
        self._db.close()

    def query(self, sql: str, args: Iterable[Any] = ()) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(row) for row in self._db.execute(sql, tuple(args)).fetchall()]

    def one(self, sql: str, args: Iterable[Any] = ()) -> dict[str, Any]:
        rows = self.query(sql, args)
        return rows[0] if rows else {}

    def _write(self, sql: str, rows: Iterable[tuple]) -> None:
        with self.together():
            self._db.executemany(sql, rows)

    @contextmanager
    def together(self) -> Iterator[None]:
        """Save everything written inside at once. Each save waits for the disk, so
        thousands of separate ones can take a minute on a NAS."""
        with self._lock:
            if self._db.in_transaction:
                yield
                return
            self._db.execute("BEGIN")
            try:
                yield
                self._db.execute("COMMIT")
            except BaseException:
                self._db.execute("ROLLBACK")
                raise

    # -- writes ---------------------------------------------------------

    def save_readings(self, readings: Iterable[Reading]) -> None:
        self._write(
            "INSERT OR REPLACE INTO readings VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            [
                (r.ts, r.state, r.home_kw, r.grid_kw, r.battery_kw, r.solar_kw, r.voltage_v,
                 r.v_min, r.v_max, r.soc, r.backup_h, r.essential_h)
                for r in readings
            ],
        )

    def save_usage(self, usage: Usage) -> None:
        self._write("INSERT OR REPLACE INTO quarters VALUES (?,?,?,?)", usage.quarters)
        self._write("INSERT OR REPLACE INTO hours VALUES (?,?,?,?,?)", usage.hours)
        for start, end in usage.support:
            self.merge_incident("grid_support", start, end)
        self.put("mix", usage.mix)

    def save_days(self, days: list[tuple]) -> None:
        self._write("INSERT OR REPLACE INTO days VALUES (?,?,?,?,?)", days)

    def put(self, key: str, value: Any) -> None:
        self._write(
            "INSERT OR REPLACE INTO kv VALUES (?,?,?)", [(key, json.dumps(value), int(time.time()))]
        )

    def get(self, key: str, default: Any = None) -> Any:
        row = self.one("SELECT value FROM kv WHERE key=?", (key,))
        return json.loads(row["value"]) if row else default

    def prune(self, retention_days: int) -> None:
        cutoff = int(time.time()) - retention_days * 86400
        self._write("DELETE FROM readings WHERE ts < ?", [(cutoff,)])
        self._write("DELETE FROM quarters WHERE ts < ?", [(cutoff,)])

    # -- incidents ------------------------------------------------------

    def open_incident(self, kind: str) -> dict[str, Any]:
        return self.one(
            "SELECT * FROM incidents WHERE type=? AND ended_at IS NULL ORDER BY id DESC", (kind,)
        )

    def start_incident(self, kind: str, ts: int, extreme: float | None = None) -> None:
        self._write(
            "INSERT INTO incidents(type, started_at, extreme) VALUES (?,?,?)", [(kind, ts, extreme)]
        )

    def update_extreme(self, incident_id: int, extreme: float) -> None:
        self._write("UPDATE incidents SET extreme=? WHERE id=?", [(extreme, incident_id)])

    def end_incident(self, kind: str, ts: int) -> None:
        self._write(
            "UPDATE incidents SET ended_at=MAX(?, started_at) WHERE type=? AND ended_at IS NULL",
            [(ts, kind)],
        )

    def merge_incident(self, kind: str, start: int, end: int | None) -> None:
        """Record an interval, growing one that overlaps instead of repeating it."""
        with self._lock:
            row = self.one(
                """SELECT * FROM incidents WHERE type=? AND started_at <= ?
                   AND COALESCE(ended_at, 9e18) >= ? ORDER BY started_at LIMIT 1""",
                (kind, 9e18 if end is None else end, start),
            )
            if not row:
                self._write(
                    "INSERT INTO incidents(type, started_at, ended_at) VALUES (?,?,?)",
                    [(kind, start, end)],
                )
                return
            known = row["ended_at"]
            merged = None if end is None else max(end, known or end)
            self._write(
                "UPDATE incidents SET started_at=?, ended_at=? WHERE id=?",
                [(min(start, row["started_at"]), merged, row["id"])],
            )

    def incidents(self, start: int = 0, end: int = 2**53, kinds: Iterable[str] = ()) -> list[dict]:
        kinds = tuple(kinds)
        extra = f"AND type IN ({','.join('?' * len(kinds))})" if kinds else ""
        return self.query(
            f"""SELECT type, started_at, ended_at, extreme FROM incidents
                WHERE started_at < ? AND COALESCE(ended_at, 9e18) >= ? {extra}
                ORDER BY started_at DESC, id DESC""",
            (end, start, *kinds),
        )

    # -- reads ----------------------------------------------------------

    def latest(self) -> dict[str, Any]:
        return self.one("SELECT * FROM readings ORDER BY ts DESC LIMIT 1")

    def grid_state(self, now: int) -> str:
        """Up, down, or unknown when the last reading is too old or unclear."""
        live = self.latest()
        if not live or now - live["ts"] > GRID_FRESH:
            return "unknown"
        if live["state"] in OUTAGE_STATES:
            return "down"
        return "up" if live["state"] == "onGrid" else "unknown"

    def series(self, start: int, end: int, bucket: int) -> list[dict[str, Any]]:
        """Averages per bucket, with highs and lows kept where they matter.

        Quarter-hour figures from Base fill in where there are no readings,
        such as the day before this dashboard was installed.
        """
        rows = self.query(
            """SELECT ts/?*? AS t, AVG(home_kw) home, MAX(home_kw) home_max, AVG(grid_kw) grid,
                      AVG(battery_kw) battery, AVG(solar_kw) solar, AVG(soc) soc,
                      AVG(voltage_v) FILTER (WHERE state='onGrid') volts,
                      MIN(v_min) FILTER (WHERE state='onGrid') v_min,
                      MAX(v_max) FILTER (WHERE state='onGrid') v_max,
                      AVG(backup_h) backup, AVG(essential_h) essential
               FROM readings WHERE ts >= ? AND ts < ? GROUP BY 1""",
            (bucket, bucket, start, end),
        )
        rows += self.query(
            """SELECT q.ts/?*? AS t, AVG(q.home_kw) home, MAX(q.home_kw) home_max,
                      AVG(q.backup_h) backup, AVG(q.essential_h) essential
               FROM quarters q WHERE q.ts >= ? AND q.ts < ? AND NOT EXISTS
                 (SELECT 1 FROM readings r WHERE r.ts >= q.ts/?*? AND r.ts < q.ts/?*? + ?)
               GROUP BY 1""",
            (bucket, bucket, start, end, *(max(bucket, 900),) * 5),
        )
        return sorted(rows, key=lambda r: r["t"])

    def flows(self, start: int, end: int) -> dict[str, float]:
        """Battery and grid kWh added up from live power, and seconds covered."""
        row = self.one(
            """WITH s AS (
                 SELECT battery_kw b, grid_kw g, home_kw h,
                        LEAD(ts) OVER (ORDER BY ts) - ts AS dt
                 FROM readings WHERE ts >= ? AND ts < ?)
               SELECT SUM(MAX(b,0)*dt)/3600 discharged, SUM(MAX(-b,0)*dt)/3600 charged,
                      SUM(MAX(g,0)*dt)/3600 imported, SUM(MAX(-g,0)*dt)/3600 exported,
                      SUM(h*dt)/3600 home, SUM(dt) covered
               FROM s WHERE dt <= ?""",
            (start, end, MAX_STEP),
        )
        return {k: round(v or 0.0, 3) for k, v in row.items()}


class IncidentTracker:
    """Turns readings into incidents with a start, an end and a worst value."""

    def __init__(self, db: Database, voltage_low: float, voltage_high: float):
        self.db = db
        self.low, self.high = voltage_low, voltage_high
        self._pending: dict[str, int] = {}

    def resume(self, now: int) -> None:
        """Note the time this dashboard was off, when things may have been missed."""
        last = self.db.latest()
        if last and now - last["ts"] > GAP_INCIDENT:
            self.db.end_incident("cloud_unreachable", now)
            self.db.merge_incident("monitor_gap", last["ts"], now)

    def poll_failed(self, now: int) -> None:
        self._track("cloud_unreachable", True, now, hold=300)

    def observe(self, r: Reading) -> None:
        self._track("cloud_unreachable", False, r.ts)
        self._track("telemetry_lost", r.state == "telemetryUnavailable", r.ts, hold=300)
        if r.state not in OUTAGE_STATES and r.state != "onGrid":
            return  # Unknown state proves nothing about the grid either way.
        off_grid = r.state in OUTAGE_STATES
        self._track("outage", off_grid, r.ts)
        self._track("overcurrent", "Overcurrent" in r.state, r.ts)
        self._track("no_home_power", r.state == "offGridNoHomePower", r.ts)
        if r.v_min is None or off_grid:
            if off_grid:
                self._track("voltage_low", False, r.ts)
                self._track("voltage_high", False, r.ts)
            return
        self._track("voltage_low", r.v_min < self.low, r.ts, extreme=r.v_min, worst=min)
        self._track("voltage_high", r.v_max > self.high, r.ts, extreme=r.v_max, worst=max)

    def charger(self, ts: int, fault_code: int | None) -> None:
        self._track("ev_offline", False, ts)
        self._track("ev_fault", fault_code is not None, ts, extreme=fault_code)

    def charger_failed(self, now: int) -> None:
        self._track("ev_offline", True, now, hold=600)

    def _track(self, kind, active, ts, *, hold=0, extreme=None, worst=None) -> None:
        current = self.db.open_incident(kind)
        if not active:
            self._pending.pop(kind, None)
            if current:
                self.db.end_incident(kind, ts)
            return
        if current:
            if worst and worst(extreme, current["extreme"]) != current["extreme"]:
                self.db.update_extreme(current["id"], extreme)
            return
        first = self._pending.setdefault(kind, ts)
        if ts - first >= hold:
            self.db.start_incident(kind, first, extreme)
            self._pending.pop(kind, None)
