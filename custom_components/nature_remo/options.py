"""Validated options of the Nature Remo integration."""

from dataclasses import dataclass
from typing import Any

from homeassistant.config_entries import ConfigEntry

from .const import (
    CONF_APPLIANCES_INTERVAL,
    CONF_ECHONET_ENABLED,
    CONF_SENSORS_ENABLED,
    CONF_SENSORS_INTERVAL,
    DEFAULT_APPLIANCES_INTERVAL,
    DEFAULT_ECHONET_ENABLED,
    DEFAULT_SENSORS_ENABLED,
    DEFAULT_SENSORS_INTERVAL,
    MAX_INTERVAL,
    MIN_INTERVAL,
)


@dataclass(frozen=True)
class NatureRemoOptions:
    """Validated integration options (intervals in seconds)."""

    appliances_interval: int
    sensors_enabled: bool
    sensors_interval: int
    echonet_enabled: bool


def _interval(value: Any, default: int) -> int:
    """Return an interval in seconds, clamped to the supported range."""
    try:
        seconds = int(float(value))
    except TypeError, ValueError, OverflowError:
        return default
    return max(MIN_INTERVAL, min(MAX_INTERVAL, seconds))


def get_options(entry: ConfigEntry) -> NatureRemoOptions:
    """Read the options of a config entry, applying defaults."""
    options = entry.options
    return NatureRemoOptions(
        appliances_interval=_interval(
            options.get(CONF_APPLIANCES_INTERVAL), DEFAULT_APPLIANCES_INTERVAL
        ),
        sensors_enabled=bool(options.get(CONF_SENSORS_ENABLED, DEFAULT_SENSORS_ENABLED)),
        sensors_interval=_interval(options.get(CONF_SENSORS_INTERVAL), DEFAULT_SENSORS_INTERVAL),
        echonet_enabled=bool(options.get(CONF_ECHONET_ENABLED, DEFAULT_ECHONET_ENABLED)),
    )
