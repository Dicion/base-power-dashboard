from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any


TEMPLATE = Path(__file__).resolve().parent.parent / "config" / "config.example.toml"
# In the image, because the config folder there is covered by the user's own.
IMAGE_TEMPLATE = TEMPLATE.parent.parent / "config.example.toml"


class ConfigError(Exception):
    """Something the user can fix. The message says how."""


def ensure_config(path: str | Path) -> None:
    """Start from the template when there is no config yet, so no script is needed."""
    config_path = Path(path)
    if config_path.is_file():
        return
    template = IMAGE_TEMPLATE if IMAGE_TEMPLATE.is_file() else TEMPLATE
    try:
        config_path.parent.mkdir(parents=True, exist_ok=True)
        # It will hold a login, so only the owner may read it.
        with open(os.open(config_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as stream:
            stream.write(template.read_bytes())
    except OSError as exc:
        raise ConfigError(
            f"Cannot create {config_path}: {exc.strerror}. "
            "Let the container write to the config and data folders."
        ) from exc
    print(f"Created {config_path} with demo data on. Sign in with: python -m app.login", flush=True)


@dataclass(frozen=True)
class Config:
    host: str = "0.0.0.0"
    port: int = 8080
    database_path: str = "data/base-power.db"
    provider: str = "mock"
    poll_interval_seconds: int = 60
    history_retention_days: int = 365
    base_api_url: str = "https://dashboard.baseapis.net"
    base_address_id: str = ""
    base_email: str = ""
    base_client_token: str = ""
    base_session_id: str = ""
    site_name: str = "My Base Power"
    timezone: str = ""
    theme: str = "auto"
    idle_return_seconds: int = 180
    capacity_kwh: float = 0
    voltage_low: float = 228
    voltage_high: float = 252
    ev_enabled: bool = False
    ev_address: str = ""
    ev_username: str = ""
    ev_password: str = ""
    ev_control: bool = False
    ev_pause_on_battery: bool = False
    ev_miles_per_kwh: tuple[float, ...] = ()
    path: Path = Path("config/config.toml")

    @classmethod
    def load(cls, path: str | Path) -> "Config":
        config_path = Path(path)
        if not config_path.exists():
            raise FileNotFoundError(
                f"Missing {config_path}. Copy config/config.example.toml to config/config.toml."
            )

        try:
            # Windows editors may add an invisible mark at the start of the file.
            values: dict[str, Any] = tomllib.loads(config_path.read_text(encoding="utf-8-sig"))
        except OSError as exc:
            raise ConfigError(f"Cannot read {config_path}: {exc.strerror}") from exc
        except (tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
            raise ConfigError(f"There is a mistake in {config_path}: {exc}") from exc

        server = values.get("server", {})
        collector = values.get("collector", {})
        base = values.get("base", {})
        display = values.get("display", {})
        battery = values.get("battery", {})
        incidents = values.get("incidents", {})
        ev = values.get("openevse", {})
        miles = ev.get("miles_per_kwh", [])
        return cls(
            host=str(server.get("host", cls.host)),
            port=int(server.get("port", cls.port)),
            database_path=str(server.get("database_path", cls.database_path)),
            provider=str(collector.get("provider", cls.provider)),
            poll_interval_seconds=max(
                30, int(collector.get("poll_interval_seconds", cls.poll_interval_seconds))
            ),
            history_retention_days=int(
                collector.get("history_retention_days", cls.history_retention_days)
            ),
            base_api_url=str(base.get("api_url", cls.base_api_url)),
            base_address_id=str(base.get("address_id", "")),
            base_email=str(base.get("email", "")),
            base_client_token=str(base.get("client_token", "")),
            base_session_id=str(base.get("session_id", "")),
            site_name=str(display.get("site_name", cls.site_name)),
            timezone=str(display.get("timezone", "")),
            theme=str(display.get("theme", cls.theme)),
            idle_return_seconds=int(
                display.get("idle_return_seconds", cls.idle_return_seconds)
            ),
            capacity_kwh=float(battery.get("capacity_kwh", cls.capacity_kwh)),
            voltage_low=float(incidents.get("voltage_low", cls.voltage_low)),
            voltage_high=float(incidents.get("voltage_high", cls.voltage_high)),
            ev_enabled=bool(ev.get("enabled", cls.ev_enabled)),
            ev_address=str(ev.get("address", "")),
            ev_username=str(ev.get("username", "")),
            ev_password=str(ev.get("password", "")),
            ev_control=bool(ev.get("allow_control", cls.ev_control)),
            ev_pause_on_battery=bool(ev.get("pause_on_battery", cls.ev_pause_on_battery)),
            ev_miles_per_kwh=tuple(
                sorted(float(m) for m in (miles if isinstance(miles, list) else [miles]) if m)
            ),
            path=config_path.resolve(),
        )

