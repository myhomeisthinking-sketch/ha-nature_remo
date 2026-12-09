"""Nature Remo integration."""

import logging
from collections.abc import Callable
from datetime import timedelta

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_ACCESS_TOKEN
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.typing import ConfigType

from .api import NatureRemoAPI
from .const import (
    CONF_APPLIANCES_INTERVAL,
    CONF_COOL_TEMP,
    CONF_ECHONET_ENABLED,
    CONF_HEAT_TEMP,
    CONF_SENSORS_ENABLED,
    CONF_SENSORS_INTERVAL,
    DEFAULT_COOL_TEMP,
    DEFAULT_HEAT_TEMP,
    DOMAIN,
    LEGACY_ENTITY_DOMAINS,
    MAX_INTERVAL,
    MIN_INTERVAL,
    PLATFORMS,
    REMO_SENSOR_SUFFIXES,
    SIGNAL_ECHONET_ENABLED,
    SIGNAL_SENSORS_CHANGED,
)
from .coordinator import AppliancesCoordinator, DevicesCoordinator
from .entity import NatureRemoBase, NatureRemoDeviceBase
from .options import NatureRemoOptions, get_options

__all__ = [
    "CONF_APPLIANCES_INTERVAL",
    "CONF_COOL_TEMP",
    "CONF_ECHONET_ENABLED",
    "CONF_HEAT_TEMP",
    "CONF_SENSORS_ENABLED",
    "CONF_SENSORS_INTERVAL",
    "DEFAULT_COOL_TEMP",
    "DEFAULT_HEAT_TEMP",
    "DOMAIN",
    "MAX_INTERVAL",
    "MIN_INTERVAL",
    "AppliancesCoordinator",
    "DevicesCoordinator",
    "NatureRemoAPI",
    "NatureRemoBase",
    "NatureRemoDeviceBase",
    "NatureRemoOptions",
    "async_setup",
    "async_setup_entry",
    "async_unload_entry",
    "get_options",
]

_LOGGER = logging.getLogger(__name__)

CONFIG_SCHEMA = vol.Schema(
    {
        DOMAIN: vol.Schema(
            {
                vol.Required(CONF_ACCESS_TOKEN): cv.string,
                vol.Optional(CONF_COOL_TEMP, default=DEFAULT_COOL_TEMP): vol.Coerce(int),
                vol.Optional(CONF_HEAT_TEMP, default=DEFAULT_HEAT_TEMP): vol.Coerce(int),
            }
        )
    },
    extra=vol.ALLOW_EXTRA,
)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up Nature Remo component from YAML."""
    hass.data.setdefault(DOMAIN, {})

    if DOMAIN in config:
        hass.async_create_task(
            hass.config_entries.flow.async_init(
                DOMAIN,
                context={"source": config_entries.SOURCE_IMPORT},
                data=dict(config[DOMAIN]),
            )
        )

    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Nature Remo from a config entry."""
    _LOGGER.debug("Setting up Nature Remo config entry.")
    access_token = entry.data[CONF_ACCESS_TOKEN]
    options = get_options(entry)
    api = NatureRemoAPI(access_token, async_get_clientsession(hass))

    appliances = AppliancesCoordinator(hass, entry, api, options.appliances_interval)
    await appliances.async_config_entry_first_refresh()

    devices: DevicesCoordinator | None = None
    if options.sensors_enabled:
        devices = DevicesCoordinator(hass, entry, api, options.sensors_interval)
        await devices.async_config_entry_first_refresh()
    else:
        _remove_entities(hass, entry, _is_remo_sensor)

    if not options.echonet_enabled:
        _remove_entities(hass, entry, _is_echonet_sensor)
    _remove_entities(hass, entry, _is_legacy_entity)

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = {
        "api": api,
        "coordinator": appliances,
        "devices_coordinator": devices,
        "echonet_enabled": options.echonet_enabled,
        "config": entry.data,
    }

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a Nature Remo config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        runtime = hass.data[DOMAIN].pop(entry.entry_id)
        for key in ("coordinator", "devices_coordinator"):
            if runtime[key] is not None:
                await runtime[key].async_shutdown()

    return unload_ok


async def _async_options_updated(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Apply changed options without reloading the entry.

    Only what changed touches the API: enabling the Remo sensors makes the
    first /1/devices request and disabling them stops it. /1/appliances is
    never fetched just because an option changed.
    """
    runtime = hass.data[DOMAIN][entry.entry_id]
    options = get_options(entry)
    api = runtime["api"]

    # Takes effect when the next poll is scheduled.
    runtime["coordinator"].update_interval = timedelta(seconds=options.appliances_interval)

    devices: DevicesCoordinator | None = runtime["devices_coordinator"]
    if options.sensors_enabled and devices is None:
        devices = DevicesCoordinator(hass, entry, api, options.sensors_interval)
        await devices.async_refresh()  # first access; entities add themselves below
        runtime["devices_coordinator"] = devices
        async_dispatcher_send(hass, SIGNAL_SENSORS_CHANGED.format(entry.entry_id))
    elif not options.sensors_enabled and devices is not None:
        runtime["devices_coordinator"] = None
        await devices.async_shutdown()
        _remove_entities(hass, entry, _is_remo_sensor)
        async_dispatcher_send(hass, SIGNAL_SENSORS_CHANGED.format(entry.entry_id))
    elif devices is not None:
        devices.update_interval = timedelta(seconds=options.sensors_interval)

    # ECHONET Lite values ride on the appliance poll, so switching it on or off
    # only adds or removes entities; it never causes a request of its own.
    if options.echonet_enabled and not runtime["echonet_enabled"]:
        runtime["echonet_enabled"] = True
        async_dispatcher_send(hass, SIGNAL_ECHONET_ENABLED.format(entry.entry_id))
    elif not options.echonet_enabled and runtime["echonet_enabled"]:
        runtime["echonet_enabled"] = False
        _remove_entities(hass, entry, _is_echonet_sensor)


def _is_remo_sensor(registry_entry: er.RegistryEntry) -> bool:
    """Room sensors of the Remo itself (served by /1/devices)."""
    return registry_entry.domain == "sensor" and registry_entry.unique_id.endswith(
        REMO_SENSOR_SUFFIXES
    )


def _is_echonet_sensor(registry_entry: er.RegistryEntry) -> bool:
    """Smart-meter sensors (every other sensor of this integration)."""
    return registry_entry.domain == "sensor" and not _is_remo_sensor(registry_entry)


def _is_legacy_entity(registry_entry: er.RegistryEntry) -> bool:
    """Entities of the removed switch / light / media_player platforms."""
    return registry_entry.domain in LEGACY_ENTITY_DOMAINS


@callback
def _remove_entities(
    hass: HomeAssistant, entry: ConfigEntry, matches: Callable[[er.RegistryEntry], bool]
) -> None:
    """Delete this entry's registry entries that match."""
    registry = er.async_get(hass)
    for registry_entry in er.async_entries_for_config_entry(registry, entry.entry_id):
        if matches(registry_entry):
            _LOGGER.debug("Removing entity %s", registry_entry.entity_id)
            registry.async_remove(registry_entry.entity_id)
