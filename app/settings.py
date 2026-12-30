"""Settings changed on the System page: what is allowed, and what the page may see."""

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel

from .config import ENVIRONMENT, Config
from .ifttt import clean_key

# What the page calls each setting: its name in Config, and its place in the file.
CAR = {
    "enabled": ("ev_enabled", ("openevse", "enabled")),
    "address": ("ev_address", ("openevse", "address")),
    "username": ("ev_username", ("openevse", "username")),
    "password": ("ev_password", ("openevse", "password")),
    "allow_control": ("ev_control", ("openevse", "allow_control")),
    "miles_per_kwh": ("ev_miles_per_kwh", ("openevse", "miles_per_kwh")),
}
IFTTT = {
    "enabled": ("ifttt_enabled", ("ifttt", "enabled")),
    "key": ("ifttt_key", ("ifttt", "key")),
}


class CarSettings(BaseModel):
    """Whatever is left out stays as it is. An empty password removes it."""

    enabled: bool | None = None
    address: str | None = None
    username: str | None = None
    password: str | None = None
    allow_control: bool | None = None
    miles_per_kwh: str | None = None


class IftttSettings(BaseModel):
    enabled: bool | None = None
    key: str | None = None


class SettingsError(ValueError):
    """Something the person at the page can put right."""


def locked(config: Config, table: dict[str, Any]) -> list[str]:
    """Settings that come from outside the file. A change to the file would not beat them."""
    outside = {ENVIRONMENT[name][:2] for name in config.from_environment}
    return [name for name, (_, place) in table.items() if place in outside]


def public(config: Config) -> dict[str, Any]:
    """For the page. Says that a password or key is saved, never what it is."""
    return {
        "ev": {
            "enabled": config.ev_enabled,
            "address": config.ev_address,
            "username": config.ev_username,
            "has_password": bool(config.ev_password),
            "allow_control": config.ev_control,
            "miles_per_kwh": ", ".join(f"{m:g}" for m in config.ev_miles_per_kwh),
            "locked": locked(config, CAR),
        },
        "ifttt": {
            "enabled": config.ifttt_enabled,
            "has_key": bool(config.ifttt_key),
            "locked": locked(config, IFTTT),
        },
    }


def _plain(text: str, what: str, most: int = 200) -> str:
    if len(text) > most or not text.isprintable():
        raise SettingsError(f"The {what} is too long or has characters that cannot be used")
    return text


def _address(text: str) -> str:
    text = _plain(text.strip(), "address").rstrip("/")
    if text and not re.fullmatch(r"(https?://)?[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?(:\d{1,5})?", text):
        raise SettingsError("Enter the charger's address only, such as 192.168.1.50")
    return text


def _miles(text: str) -> tuple[float, ...]:
    try:
        numbers = sorted(float(part) for part in text.split(",") if part.strip())
    except ValueError:
        numbers = [0.0]
    if len(numbers) > 2 or not all(0.5 <= n <= 20 for n in numbers):
        raise SettingsError("Miles per kWh is one number, or a low and a high such as 2.5, 3.5")
    return tuple(numbers)


def _changes(config: Config, table: dict[str, Any], given: dict[str, Any]) -> dict[str, Any]:
    for name in given:
        if name in locked(config, table):
            raise SettingsError("That is set in the compose file. Change it there")
    return given


def car_changes(config: Config, asked: CarSettings) -> dict[str, Any]:
    """The settings to save, by the name the page uses. Raises SettingsError."""
    new = _changes(config, CAR, asked.model_dump(exclude_none=True))
    if "address" in new:
        new["address"] = _address(new["address"])
    if "username" in new:
        new["username"] = _plain(new["username"].strip(), "user name")
    if "password" in new:
        new["password"] = _plain(new["password"], "password")
    elif config.ev_password and new.get("address", config.ev_address) != config.ev_address:
        # Never hand the old charger's password to whatever is at the new address.
        if "password" in locked(config, CAR):
            raise SettingsError("The password is set in the compose file, so change the address there too")
        new["password"] = ""
    if "miles_per_kwh" in new:
        new["miles_per_kwh"] = _miles(new["miles_per_kwh"])
    if new.get("enabled", config.ev_enabled) and not new.get("address", config.ev_address) \
            and config.provider != "mock":
        raise SettingsError("Enter the charger's address first")
    return new


def ifttt_changes(config: Config, asked: IftttSettings) -> dict[str, Any]:
    new = _changes(config, IFTTT, asked.model_dump(exclude_none=True))
    if new.get("key"):
        try:
            new["key"] = clean_key(new["key"])
        except ValueError as exc:
            raise SettingsError(str(exc)) from None
    elif "key" in new and "enabled" not in locked(config, IFTTT):
        new["enabled"] = False
    if new.get("enabled", config.ifttt_enabled) and not new.get("key", config.ifttt_key):
        raise SettingsError("Enter your Webhooks key first")
    return new
