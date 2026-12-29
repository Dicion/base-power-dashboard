from __future__ import annotations

import logging
import time
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any

import httpx

from ..auth import ClerkAuth
from ..models import Details, Reading, Usage, epoch, number

PACKAGE = "dashboard.mobile.v2"

# Every method this project may call. All are reads; the control methods
# (StartManualBackup, ResetOvercurrent, ConnectWifi, payments) stay out.
READ_ONLY = {
    "LocationsService/ListLocations",
    "LocationsService/GetLocation",
    "BatteryService/GetSnapshot",
    "BatteryService/ListWifiNetworks",
    "UsageService/GetRecentGridVoltage",
    "UsageService/GetDailyOverview",
    "UsageService/GetDailyEnergy",
    "BillingService/ListAccounts",
    "BillingService/GetAccount",
    "BillingService/GetCurrentBillingCycle",
}
STATES = (
    "onGrid",
    "offGridOutage",
    "offGridNoHomePower",
    "offGridOvercurrent",
    "offGridOvercurrentStandby",
    "telemetryUnavailable",
)
DAILY_LOOKBACK = 34 * 86400


class BasePowerProvider:
    """Read-only client for the unofficial Base mobile Connect API."""

    def __init__(
        self,
        api_url: str,
        address_id: str,
        client_token: str,
        session_id: str,
        on_client_token: Callable[[str], None] | None = None,
    ):
        if not (client_token and session_id):
            raise ValueError("Not signed in to Base. Run ./scripts/login.sh first.")
        self.api_url = api_url.rstrip("/")
        self.address_id = address_id
        self.auth = ClerkAuth(client_token, session_id, on_client_token)
        self.client = httpx.AsyncClient(timeout=20)
        self._voltage_seen = 0

    async def close(self) -> None:
        await self.client.aclose()
        await self.auth.close()

    async def _call(self, method: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        if method not in READ_ONLY:
            raise PermissionError(f"{method} is not on the read-only list")
        if payload is None:
            payload = {"addressId": await self._address()}
        for attempt in (1, 2):
            token = await self.auth.token(force=attempt == 2)
            response = await self.client.post(
                f"{self.api_url}/{PACKAGE}.{method}",
                headers={"Authorization": f"Bearer {token}"},
                json=payload,
            )
            if response.status_code != 401:
                break
        response.raise_for_status()
        body = response.json()
        return body if isinstance(body, dict) else {}

    async def _address(self) -> str:
        if not self.address_id:
            found = (await self._call("LocationsService/ListLocations", {})).get("locations")
            if not found:
                raise RuntimeError("This Base account has no locations")
            self.address_id = str(found[0]["addressId"])
        return self.address_id

    async def fetch_live(self) -> Reading:
        reading = parse_snapshot(await self._call("BatteryService/GetSnapshot"))
        try:
            volts = await self._call("UsageService/GetRecentGridVoltage")
            self._voltage_seen = apply_voltage(reading, volts, self._voltage_seen)
        except httpx.HTTPError as exc:
            logging.warning("Grid voltage unavailable: %s", type(exc).__name__)
        return reading

    async def fetch_usage(self) -> Usage:
        return parse_overview(await self._call("UsageService/GetDailyOverview"))

    async def fetch_details(self) -> Details:
        now = int(time.time())
        period = {
            "addressId": await self._address(),
            "servicePeriodStart": _iso(now - DAILY_LOOKBACK),
            "servicePeriodEnd": _iso(now),
        }
        info = parse_location(await self._call("LocationsService/GetLocation"))
        days = parse_energy((await self._call("UsageService/GetDailyEnergy", period)).get("samples"))

        # Billing and Wi-Fi are extras: an account without them is not an error.
        for name, step in (("billing", self._billing), ("wifi", self._wifi)):
            try:
                info.update(await step())
            except (httpx.HTTPError, AttributeError, TypeError, ValueError) as exc:
                logging.warning("Base %s details unavailable: %s", name, type(exc).__name__)
        return Details(days=days, info=info)

    async def _wifi(self) -> dict[str, Any]:
        data = await self._call("BatteryService/ListWifiNetworks")
        return {
            "wifi_networks": [
                {"ssid": n.get("ssid"), "signal": number(n.get("signalStrengthPercent"))}
                for n in data.get("networks") or []
            ]
        }

    async def _billing(self) -> dict[str, Any]:
        address = await self._address()
        out: dict[str, Any] = {"accounts": []}
        for raw in (await self._call("BillingService/ListAccounts")).get("accounts") or []:
            kind = str(raw.get("accountType", ""))
            ref = {"account": {"addressId": address, "accountType": kind}}
            account = (await self._call("BillingService/GetAccount", ref)).get("account") or {}
            plan = account.get("plan") or {}
            entry = parse_account(raw)
            entry["plan"] = plan.get("displayName")
            if kind == "ACCOUNT_TYPE_ENERGY":
                rate = account.get("energyRateEstimate") or {}
                out["rate_cents"] = number(rate.get("allInRateCentsPerKwh"))
                cycle = await self._call("BillingService/GetCurrentBillingCycle", ref)
                out["cycle"] = parse_cycle(cycle.get("cycle") or {})
            else:
                battery_plan = plan.get("battery") or {}
                entry["monthly"] = _dollars(battery_plan.get("monthlyPaymentCents"))
                for item in battery_plan.get("equipment") or []:
                    out["sku"] = item.get("hardwareSku") or out.get("sku")
            out["accounts"].append(entry)
        return out


def _iso(ts: int) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _dollars(cents: Any) -> float | None:
    value = number(cents)
    return None if value is None else round(value / 100, 4)


def _suffix(value: Any, prefix: str) -> str | None:
    """BATTERY_GENERATION_GEN3 -> GEN3."""
    return str(value).replace(prefix, "", 1) if value else None


def parse_snapshot(data: dict[str, Any]) -> Reading:
    snap = data.get("snapshot") if isinstance(data.get("snapshot"), dict) else data
    state = next((s for s in STATES if isinstance(snap.get(s), dict)), "unknown")
    body = snap.get(state) or {}
    reading = Reading(ts=epoch(body.get("observedAt")) or int(time.time()), state=state)

    flow = body.get("powerFlow")
    if isinstance(flow, dict):
        # proto3 JSON leaves out zeros, so inside a present powerFlow a missing
        # number is a real 0. An idle battery has no fromStorageKw at all.
        reading.home_kw = number(flow.get("toHomeKw")) or 0.0
        reading.grid_kw = number(flow.get("fromGridKw")) or 0.0
        reading.battery_kw = number(flow.get("fromStorageKw")) or 0.0
        reading.solar_kw = number(flow.get("fromSolarKw")) or 0.0
    reading.soc = number(body.get("stateOfEnergyPercent"))
    if reading.soc is None and state.startswith("offGrid"):
        reading.soc = 0.0
    reading.backup_h = number(body.get("estimatedBackupHoursAtCurrentUsage"))
    reading.essential_h = number(body.get("estimatedBackupHoursAt750Watts"))

    wifi = snap.get("wifi") or {}
    reading.wifi = {
        "ssid": wifi.get("ssid"),
        "status": _suffix(wifi.get("status"), "BATTERY_WIFI_CONNECTION_STATUS_"),
    }
    reading.generator = _suffix(
        body.get("generatorConnectionState"), "GENERATOR_CONNECTION_STATE_"
    )
    return reading


def apply_voltage(reading: Reading, data: dict[str, Any], seen: int) -> int:
    """Fold the 2-second voltage samples newer than ``seen`` into the reading.

    Keeping the low and high means a one-second sag between polls still shows.
    Returns the time of the newest sample.
    """
    samples = [
        (epoch(s.get("observedAt")) or 0, number(s.get("voltageV")) or 0.0)
        for s in data.get("samples") or []
    ]
    fresh = [v for ts, v in samples if ts > seen]
    if not fresh:
        return seen
    newest = max(samples)
    reading.voltage_v = newest[1]
    reading.v_min, reading.v_max = min(fresh), max(fresh)
    return newest[0]


def parse_energy(samples: Any) -> list[tuple]:
    """Hourly or daily energy as (ts, home, solar, export, cost)."""
    rows = []
    for sample in samples or []:
        ts = epoch(sample.get("intervalStart"))
        home = number(sample.get("energyToHomeKwh"))
        # Days before service began carry no energy field: no data, not zero.
        if ts is None or home is None:
            continue
        cents = number((sample.get("estimatedCost") or {}).get("gridEnergyCents"))
        rows.append(
            (
                ts,
                home,
                number(sample.get("solarToHomeKwh")) or 0.0,
                number(sample.get("solarExportKwh")) or 0.0,
                None if cents is None else cents / 100,
            )
        )
    return rows


def parse_overview(data: dict[str, Any]) -> Usage:
    quarters: dict[int, list] = {}
    for sample in data.get("homePower") or []:
        if ts := epoch(sample.get("intervalStart")):
            quarters[ts] = [number(sample.get("powerToHomeKw")) or 0.0, None, None]
    for sample in data.get("backupDuration") or []:
        if ts := epoch(sample.get("intervalStart")):
            row = quarters.setdefault(ts, [None, None, None])
            row[1] = number(sample.get("estimatedBackupHoursAtCurrentUsage"))
            row[2] = number(sample.get("estimatedBackupHoursAt750Watts"))

    costs = {
        epoch(c.get("intervalStart")): (number(c.get("gridEnergyCents")) or 0.0) / 100
        for c in data.get("hourlyEnergyCosts") or []
    }
    support = [
        (start, epoch(i.get("intervalEnd")))
        for i in data.get("gridSupportIntervals") or []
        if (start := epoch(i.get("intervalStart")))
    ]
    mix = data.get("energySourceMix") or {}
    return Usage(
        quarters=[(ts, *row) for ts, row in sorted(quarters.items())],
        hours=[(*r[:4], costs.get(r[0])) for r in parse_energy(data.get("hourlyEnergy"))],
        support=support,
        mix={k: number(mix.get(f"{k}ToHomeKwh")) or 0.0 for k in ("grid", "solar", "battery")},
    )


def parse_location(data: dict[str, Any]) -> dict[str, Any]:
    location = data.get("location") or data
    onsite = (location.get("battery") or {}).get("onsite") or {}
    address = (location.get("summary") or {}).get("address") or {}
    return {
        "timezone": address.get("timezone"),
        "has_solar": bool((location.get("capabilities") or {}).get("hasSolar")),
        "batteries": [
            {
                "generation": _suffix(b.get("generation"), "BATTERY_GENERATION_"),
                "variant": _suffix(b.get("variant"), "BATTERY_VARIANT_"),
            }
            for b in onsite.get("batteries") or []
        ],
        "service_visit": epoch(onsite.get("upcomingServiceAt")),
    }


def parse_account(raw: dict[str, Any]) -> dict[str, Any]:
    billed = bool(raw.get("hasBillingHistory"))
    return {
        "type": "energy" if raw.get("accountType") == "ACCOUNT_TYPE_ENERGY" else "battery",
        "last_bill": (_dollars(raw.get("lastBillAmountCents")) or 0.0) if billed else None,
        "balance": _dollars(raw.get("outstandingBalanceCents")) or 0.0,
        "past_due": _dollars(raw.get("pastDueBalanceCents")) or 0.0,
        "next_bill": epoch(raw.get("nextBillDate")),
        "autopay": epoch(raw.get("nextAutopayDate")),
    }


def parse_cycle(raw: dict[str, Any]) -> dict[str, Any] | None:
    start = epoch(raw.get("servicePeriodStart"))
    if start is None:
        return None
    return {
        "start": start,
        "through": epoch(raw.get("dataThrough")),
        "accrued": _dollars(raw.get("netAccruedAmountCents")) or 0.0,
        "projected": _dollars(raw.get("projectedGrossConsumptionChargesCents")),
    }
