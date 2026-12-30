"""Car chargers. One file per model, and a line in MODELS. See docs/CHARGERS.md."""

from __future__ import annotations

from typing import Any

from .base import Charger, Login
from .demo import MockCharger
from .emporia import Emporia
from .grizzl_e import GrizzlE
from .openevse import OpenEVSE
from .tesla import TeslaWallConnector
from .wallbox import Wallbox

# In the order the Settings page lists them.
MODELS: dict[str, type[Charger]] = {
    kind.id: kind for kind in (OpenEVSE, TeslaWallConnector, GrizzlE, Emporia, Wallbox)
}

__all__ = ["MODELS", "MockCharger", "can_control", "login_of", "make_charger", "missing"]


def missing(model: str, login: Any) -> str | None:
    """The first thing this model needs that is not filled in, by its name on the page."""
    return next((box.label.lower() for name, box in MODELS[model].boxes.items()
                 if box.required and not getattr(login, name)), None)


def login_of(config: Any) -> Login:
    return Login(config.ev_address, config.ev_username, config.ev_password, config.ev_serial)


def make_charger(config: Any) -> Charger:
    if needs := missing(config.ev_model, login_of(config)):
        raise ValueError(f"The car charger is turned on but its {needs} is missing. "
                         "Set it under [charger] in the config file, or turn the charger off.")
    return MODELS[config.ev_model](login_of(config))


def can_control(config: Any) -> bool:
    """Whether the buttons are allowed, and the model has something for them to do."""
    return config.ev_control and bool(MODELS[config.ev_model].controls)
