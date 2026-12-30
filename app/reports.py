"""Everything the pages show, worked out from the database."""

from __future__ import annotations

import time
from datetime import date, datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .battery import RESERVE_PERCENT, capacity_kwh, estimate_soc
from .chargers import MODELS, can_control
from .chargers.base import FAULTS
from .config import Config
from .database import Database
from .ev import EVLog

RANGES = {
    "6h": (6 * 3600, 60),
    "24h": (86400, 300),
    "7d": (7 * 86400, 1800),
    "30d": (30 * 86400, 7200),
    "1y": (365 * 86400, 86400),
}
# home and cost are the whole house as Base reports it. ev and ev_cost are the
# part of those that went to the car, or None when no charger is set up.
BASE_FIELDS = ("home", "solar", "export", "cost")
FIELDS = (*BASE_FIELDS, "ev", "ev_cost")
DAY = 86400


class Reports:
    def __init__(self, db: Database, config: Config, ev: EVLog | None = None):
        self.db = db
        self.ev = ev
        self.config = config

    # -- context --------------------------------------------------------

    @property
    def info(self) -> dict[str, Any]:
        return self.db.get("info", {})

    @property
    def tz(self):
        try:
            return ZoneInfo(self.config.timezone or self.info.get("timezone") or "UTC")
        except (ZoneInfoNotFoundError, ValueError):
            return timezone.utc

    @property
    def capacity(self) -> float | None:
        return capacity_kwh(self.info, self.config.capacity_kwh)

    def today(self) -> date:
        return datetime.now(self.tz).date()

    def midnight(self, day: date) -> int:
        return int(datetime(day.year, day.month, day.day, tzinfo=self.tz).timestamp())

    def _day_of(self, ts: int) -> date:
        return datetime.fromtimestamp(ts, self.tz).date()

    # -- energy ---------------------------------------------------------

    def hourly(self, start: int, end: int) -> list[dict[str, Any]]:
        rows = self.db.query(
            """SELECT ts, home_kwh home, solar_kwh solar, export_kwh export, cost
               FROM hours WHERE ts >= ? AND ts < ? ORDER BY ts""",
            (start, end),
        )
        car = self.ev.hours(start, end) if self.ev else {}
        for row in rows:
            self._split(row, car.get(row["ts"], 0.0))
        return rows

    def _split(self, row: dict[str, Any], ev: float) -> None:
        """Work out the car's share of a total, at that hour's or day's own price."""
        row["ev"] = row["ev_cost"] = None
        if self.ev:
            # Two meters never agree exactly, so the car cannot exceed the total.
            row["ev"] = min(ev, row["home"] or 0.0)
            if row["cost"] is not None:
                row["ev_cost"] = row["cost"] * row["ev"] / row["home"] if row["home"] else 0.0

    def daily(self, first: date, last: date) -> dict[date, dict[str, Any]]:
        """Totals per local day. Base's finished-day total wins over adding up hours."""
        start, end = self.midnight(first), self.midnight(last + timedelta(days=1))
        out: dict[date, dict[str, Any]] = {}
        for row in self.hourly(start, end):
            day = out.setdefault(self._day_of(row["ts"]), dict.fromkeys(FIELDS))
            for field in FIELDS:
                if row[field] is not None:
                    day[field] = (day[field] or 0) + row[field]
        car: dict[date, float] = {}
        for ts, kwh in (self.ev.hours(start, end) if self.ev else {}).items():
            car[self._day_of(ts)] = car.get(self._day_of(ts), 0.0) + kwh
        today = self.today()
        for row in self.db.query(
            """SELECT ts, home_kwh home, solar_kwh solar, export_kwh export, cost
               FROM days WHERE ts >= ? AND ts < ?""",
            (start, end),
        ):
            day = self._day_of(row["ts"])
            known = out.get(day)
            # Polled every few hours, a day still running (or just finished) can
            # be behind the hourly figures, so keep whichever has more.
            if day < today and (not known or row["home"] >= (known["home"] or 0) * 0.999):
                self._split(row, car.get(day, 0.0))
                # Hour by hour is the better price when rates vary through the day.
                if known and known["ev_cost"] and known["ev"] >= row["ev"] * 0.95:
                    row["ev_cost"] = known["ev_cost"]
                out[day] = {f: row[f] for f in FIELDS}
        return out

    # -- pages ----------------------------------------------------------

    def live(self) -> dict[str, Any] | None:
        row = self.db.latest()
        if not row:
            return None
        row["soc_exact"] = row["soc"] is not None
        if not row["soc_exact"]:
            row["soc"] = estimate_soc(row["essential_h"], self.capacity)
        if row["voltage_v"] is None:
            recent = self.db.one(
                "SELECT voltage_v FROM readings WHERE voltage_v IS NOT NULL AND ts > ? "
                "ORDER BY ts DESC LIMIT 1",
                (row["ts"] - 600,),
            )
            row["voltage_v"] = recent.get("voltage_v")
        row["ev_kw"] = min(self.ev.kw_at(row["ts"]), row["home_kw"] or 0.0) if self.ev else None
        return row

    def incidents(self, start: int = 0) -> list[dict[str, Any]]:
        rows = self.db.incidents(start)
        for row in rows:
            if row["type"] == "ev_fault":
                row["detail"] = FAULTS.get(int(row["extreme"] or 0), "Unknown fault")
        return rows

    def switches(self, start: int = 0, end: int = 2**53) -> list[dict[str, Any]]:
        """Every move to battery and back, newest first, as separate entries."""
        capacity = self.capacity

        def charge(ts: int) -> float | None:
            row = self.db.one(
                "SELECT soc, essential_h FROM readings WHERE ts >= ? AND ts <= ? ORDER BY ts LIMIT 1",
                (ts, ts + 900),
            )
            if not row:
                return None
            return row["soc"] if row["soc"] is not None else estimate_soc(row["essential_h"], capacity)

        out = []
        for outage in self.db.incidents(start, end, kinds=["outage"]):
            began, ended = outage["started_at"], outage["ended_at"]
            if ended is not None and start <= ended < end:
                out.append({
                    "to": "grid",
                    "ts": ended,
                    "seconds": ended - began,
                    "used_kwh": self.db.flows(began, ended + 1)["discharged"],
                    "soc": charge(ended),
                })
            if began >= start:
                out.append({"to": "battery", "ts": began, "soc": charge(began), "ongoing": ended is None})
        return sorted(out, key=lambda s: s["ts"], reverse=True)

    def summary(self, health: dict[str, Any]) -> dict[str, Any]:
        now, today = int(time.time()), self.today()
        midnight, yesterday = self.midnight(today), self.midnight(today - timedelta(days=1))
        week = self.daily(today - timedelta(days=13), today)
        hours_today = self.hourly(midnight, now)
        # Compare like with like: yesterday only up to the last hour we have today.
        elapsed = hours_today[-1]["ts"] + 3600 - midnight if hours_today else 0
        before = self.hourly(yesterday, yesterday + elapsed)
        info = self.info
        outages = self.db.incidents(now - 30 * DAY, kinds=["outage"])
        first = self.db.one("SELECT MIN(ts) ts FROM readings").get("ts")
        last_outage = self.db.one(
            "SELECT started_at, ended_at FROM incidents WHERE type='outage' ORDER BY started_at DESC"
        )
        return {
            "now": now,
            "site": {
                "name": self.config.site_name,
                "timezone": str(self.tz) if self.info or self.config.timezone else None,
                "theme": self.config.theme,
                "idle_return": self.config.idle_return_seconds,
                "has_solar": bool(info.get("has_solar")),
                "demo": self.config.provider == "mock",
                "public": self.config.public_demo,
            },
            "live": self.live(),
            "capacity": self.capacity,
            "hardware": {"batteries": info.get("batteries")},
            "generator": self.db.get("device", {}).get("generator"),
            "reserve": RESERVE_PERCENT,
            "voltage_band": [self.config.voltage_low, self.config.voltage_high],
            "today": week.get(today),
            "yesterday_by_now": sum(r["home"] - (r["ev"] or 0) for r in before)
            if elapsed and len(before) == len(hours_today)
            else None,
            "days": [
                {"day": d.isoformat(), **(week.get(d) or dict.fromkeys(FIELDS))}
                for d in (today - timedelta(days=n) for n in range(13, -1, -1))
            ],
            "usage": [
                [r["t"], r["home"], r["ev"]]
                for r in self._power(now - DAY, now, 300)
                if r["home"] is not None
            ],
            "ev": self.ev_now(now),
            "outages_30d": len(outages),
            "last_outage": last_outage or None,
            "watching_since": first,
            "incidents": self.incidents(now - 90 * DAY)[:12],
            "switches": self.switches(now - 90 * DAY)[:12],
            "billing": {k: info.get(k) for k in ("cycle", "rate_cents", "accounts")},
            "health": health,
        }

    def _power(self, start: int, end: int, bucket: int) -> list[dict[str, Any]]:
        """Power per bucket, with the car's share of it."""
        rows = self.db.series(start, end, bucket)
        car: dict[int, float] = {}
        if self.ev:
            car = {r["t"]: r["kw"] for r in self.ev.series(start, end, bucket)}
            if end - start <= 31 * DAY:
                car.update(self.ev.beside_home(start, end, bucket))
        for row in rows:
            row["ev"] = None
            if self.ev and row.get("home") is not None:
                row["ev"] = min(car.get(row["t"]) or 0.0, row["home"])
        return rows

    def series(self, name: str) -> dict[str, Any]:
        span, bucket = RANGES[name]
        end = int(time.time())
        rows = self._power(end - span, end, bucket)
        capacity = self.capacity
        for row in rows:
            if row.get("soc") is None:
                row["soc"] = estimate_soc(row.get("essential"), capacity)
        columns = ("home", "home_max", "grid", "battery", "solar", "volts", "v_min", "v_max",
                   "soc", "backup", "essential", "ev")
        load = sorted(r["home"] - (r["ev"] or 0) for r in rows if r.get("home") is not None)
        return {
            "start": end - span,
            "end": end,
            "bucket": bucket,
            "t": [r["t"] for r in rows],
            **{
                c: [None if r.get(c) is None else round(r[c], 3) for r in rows] for c in columns
            },
            "always_on": load[len(load) // 20] if load else None,
            "flows": self.db.flows(end - span, end),
            "incidents": self.db.incidents(end - span),
        }

    def battery_days(self, count: int = 14) -> list[dict[str, Any]]:
        today = self.today()
        out = []
        for n in range(count - 1, -1, -1):
            day = today - timedelta(days=n)
            flow = self.db.flows(self.midnight(day), self.midnight(day + timedelta(days=1)))
            seen = flow["covered"] > 0
            out.append({
                "day": day.isoformat(),
                "charged": flow["charged"] if seen else None,
                "discharged": flow["discharged"] if seen else None,
            })
        return out

    # -- the car --------------------------------------------------------

    def _prices(self, start: int, end: int):
        """A function giving dollars per kWh at a moment: that hour's, that day's,
        or the plan's rate."""
        rate = (self.info.get("rate_cents") or 0) / 100 or None
        hours = {r["ts"]: r["cost"] / r["home"] for r in self.hourly(start - 3600, end + 3600)
                 if r["home"] and r["cost"] is not None}
        days = {d: v["cost"] / v["home"] for d, v in
                self.daily(self._day_of(start), self._day_of(end)).items()
                if v["home"] and v["cost"] is not None}
        return lambda ts: hours.get(ts // 3600 * 3600) or days.get(self._day_of(ts)) or rate

    def _with_cost(self, sessions: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if not sessions:
            return sessions
        now = int(time.time())
        price = self._prices(min(s["started_at"] for s in sessions), now)
        for s in sessions:
            end = s["ended_at"] or now
            used = self.ev.hours(s["started_at"] // 3600 * 3600, end + 1)
            weights = [(kwh, price(ts)) for ts, kwh in used.items() if kwh > 0] or [
                (1.0, price(s["started_at"]))]
            known = [(k, p) for k, p in weights if p]
            s["cost"] = (
                s["kwh"] * sum(k * p for k, p in known) / sum(k for k, _ in known) if known else None
            )
        return sessions

    def ev_now(self, now: int) -> dict[str, Any] | None:
        if not self.ev:
            return None
        row = self.ev.latest()
        held = self.db.get("ev_now", {})
        session = self.ev.current_session()
        fresh = bool(row) and now - row["ts"] < 300
        return {
            "fresh": fresh,
            "seen": row.get("ts"),
            "connected": bool(row.get("connected")) and fresh,
            "charging": row.get("state") == 3 and fresh,
            "kw": row.get("kw") if fresh else None,
            "amps": row.get("amps"),
            "temp_c": row.get("temp_c"),
            "session": self._with_cost([session])[0] if session else None,
            "model": MODELS[self.config.ev_model].name,
            "cloud": bool(MODELS[self.config.ev_model].cloud),
            "control": can_control(self.config),
            "actions": sorted(MODELS[self.config.ev_model].controls),
            "address": self.config.ev_address,
            "miles_per_kwh": self.config.ev_miles_per_kwh,
            **{k: held.get(k) for k in ("fault", "max_amps", "paused", "override_amps", "limit_kwh")},
        }

    def ev_page(self) -> dict[str, Any]:
        today, now = self.today(), int(time.time())
        first = today - timedelta(days=29)
        start = self.midnight(first)
        price = self._prices(start, now)
        days: dict[date, list[float]] = {}
        for ts, kwh in self.ev.hours(start, now + 1).items():
            day = days.setdefault(self._day_of(ts), [0.0, 0.0])
            day[0] += kwh
            day[1] += kwh * (price(ts) or 0)
        home = sum(v["home"] or 0 for v in self.daily(first, today).values())
        used = sum(v[0] for v in days.values())
        month = [v for d, v in days.items() if (d.year, d.month) == (today.year, today.month)]
        return {
            "days": [
                {"day": d.isoformat(), "kwh": days.get(d, [0, 0])[0], "cost": days.get(d, [0, 0])[1]}
                for d in (first + timedelta(days=n) for n in range(30))
            ],
            "month": {"kwh": sum(v[0] for v in month), "cost": sum(v[1] for v in month)},
            "share": used / home if home else None,
            "sessions": self._with_cost(self.ev.sessions()[:500]),
            "events": self.ev.events(limit=500),
            "lifetime_kwh": self.ev.latest().get("total_kwh"),
            "info": self.db.get("ev_now", {}).get("info", {}),
        }

    def ev_series(self, start: int, end: int) -> dict[str, Any]:
        bucket = next((b for b in (60, 120, 300, 900, 1800) if (end - start) / b <= 500), 7200)
        rows = self.ev.series(start, end, bucket)
        return {
            "start": start,
            "end": end,
            "bucket": bucket,
            "t": [r["t"] for r in rows],
            **{k: [None if r[k] is None else round(r[k], 2) for r in rows] for k in ("kw", "amps", "temp")},
        }

    def energy(self) -> dict[str, Any]:
        today = self.today()
        midnight = self.midnight(today)
        days = self.daily(today - timedelta(days=29), today)
        by_hour: dict[int, list[float]] = {}
        for row in self.hourly(midnight - 14 * DAY, midnight):
            by_hour.setdefault(datetime.fromtimestamp(row["ts"], self.tz).hour, []).append(
                row["home"] - (row["ev"] or 0)
            )
        now_hours = {
            datetime.fromtimestamp(r["ts"], self.tz).hour: r
            for r in self.hourly(midnight, midnight + DAY + 3600)
        }
        return {
            "days": [
                {"day": d.isoformat(), **(days.get(d) or dict.fromkeys(FIELDS))}
                for d in (today - timedelta(days=n) for n in range(29, -1, -1))
            ],
            "hours": [
                {
                    "hour": h,
                    "home": now_hours[h]["home"] if h in now_hours else None,
                    "cost": now_hours[h]["cost"] if h in now_hours else None,
                    "ev": now_hours[h]["ev"] if h in now_hours else None,
                    "ev_cost": now_hours[h]["ev_cost"] if h in now_hours else None,
                    "typical": sum(by_hour[h]) / len(by_hour[h]) if h in by_hour else None,
                }
                for h in range(24)
            ],
            "typical_days": max((len(v) for v in by_hour.values()), default=0),
            "mix": self.db.get("mix", {}),
        }

    def system(self) -> dict[str, Any]:
        now = int(time.time())
        stats = self.db.one("SELECT COUNT(*) n, MIN(ts) first FROM readings")
        start = max(stats["first"] or now, now - 7 * DAY)
        info = self.info
        return {
            "readings": stats["n"],
            "first": stats["first"],
            "coverage_7d": self.db.flows(start, now)["covered"] / max(1, now - start),
            "db_bytes": sum(
                p.stat().st_size for p in self.db.path.parent.glob(self.db.path.name + "*")
            ),
            "days_kept": self.db.one("SELECT COUNT(*) n FROM days")["n"],
            "retention": self.config.history_retention_days,
            "device": self.db.get("device", {}),
            "ev": self.db.get("ev_now", {}).get("info") if self.ev else None,
            "info": {
                k: info.get(k)
                for k in ("batteries", "sku", "wifi_networks", "service_visit", "timezone", "has_solar")
            },
        }

    def report(self, period: str, anchor: date) -> dict[str, Any]:
        first, last, before, after = _span(period, anchor)
        today = self.today()
        now = int(time.time())
        start, end = self.midnight(first), self.midnight(last + timedelta(days=1))
        days = self.daily(first, last)

        if period == "day":
            rows = {datetime.fromtimestamp(r["ts"], self.tz).hour: r for r in self.hourly(start, end)}
            buckets = [{"key": str(h), **_pick(rows.get(h))} for h in range(24)]
        elif period == "year":
            buckets = []
            for month in range(1, 13):
                found = [v for d, v in days.items() if d.month == month]
                buckets.append({"key": f"{first.year}-{month:02d}", **_total(found)})
        else:
            count = (last - first).days + 1
            buckets = [
                {"key": d.isoformat(), **_pick(days.get(d))}
                for d in (first + timedelta(days=n) for n in range(count))
            ]

        total = _total(list(days.values()))
        previous = self.daily(*_span(period, before)[:2])
        full = [d for d in days if d < today]
        change = None
        if full and len(previous) >= max(1, len(full) // 2):
            mean = sum(days[d]["home"] or 0 for d in full) / len(full)
            was = _total(list(previous.values()))["home"] / len(previous)
            change = (mean / was - 1) * 100 if was else None

        incidents = self.db.incidents(start, end)
        volts = self.db.one(
            "SELECT MIN(v_min) low, MAX(v_max) high, AVG(voltage_v) mean FROM readings "
            "WHERE ts >= ? AND ts < ? AND state='onGrid'",
            (start, end),
        )
        earliest = self.db.one(
            "SELECT MIN(ts) ts FROM (SELECT MIN(ts) ts FROM days UNION SELECT MIN(ts) FROM hours)"
        )["ts"]

        def spell(kind: str) -> dict[str, int]:
            spans = [i for i in incidents if i["type"] == kind]
            return {
                "count": len(spans),
                "seconds": sum(
                    min(i["ended_at"] or now, end) - max(i["started_at"], start) for i in spans
                ),
            }

        flows = self.db.flows(start, end)
        return {
            "period": period,
            "first": first.isoformat(),
            "last": last.isoformat(),
            "previous": before.isoformat() if earliest and start > earliest else None,
            "next": after.isoformat() if after <= today else None,
            "days_with_data": len(days),
            "running": first <= today <= last,
            "buckets": buckets,
            "total": total,
            "change": change,
            "flows": flows,
            "coverage": flows["covered"] / max(1, min(end, now) - start),
            "voltage": volts,
            "ev_sessions": len(self.ev.sessions(start, end)) if self.ev else None,
            "outages": spell("outage"),
            "support": spell("grid_support"),
            "incidents": incidents,
        }


def _pick(row: dict[str, Any] | None) -> dict[str, Any]:
    return {f: (row or {}).get(f) for f in FIELDS}


def _total(rows: list[dict[str, Any]]) -> dict[str, Any]:
    out = {}
    for field in FIELDS:
        found = [r[field] for r in rows if r.get(field) is not None]
        out[field] = sum(found) if found else None
    return out


def _span(period: str, anchor: date) -> tuple[date, date, date, date]:
    """First day, last day, and an anchor inside the previous and next period."""
    if period == "day":
        first = last = anchor
    elif period == "week":
        first = anchor - timedelta(days=(anchor.weekday() + 1) % 7)
        last = first + timedelta(days=6)
    elif period == "month":
        first = anchor.replace(day=1)
        last = (first + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    elif period == "year":
        first, last = date(anchor.year, 1, 1), date(anchor.year, 12, 31)
    else:
        raise ValueError(period)
    return first, last, first - timedelta(days=1), last + timedelta(days=1)
