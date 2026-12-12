"""Nature Remo integration."""

import hashlib
import logging
from collections.abc import Callable
from datetime import timedelta

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.const import CONF_ACCESS_TOKEN
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.typing import ConfigType

from .api import NatureRemoAPI, RateLimitPause
from .const import (
    CONF_COOL_TEMP,
    CONF_HEAT_TEMP,
    DEFAULT_COOL_TEMP,
    DEFAULT_HEAT_TEMP,
    DOMAIN,
    LEGACY_ENTITY_DOMAINS,
    PLATFORMS,
    REMO_SENSOR_SUFFIXES,
    SIGNAL_ECHONET_ENABLED,
    SIGNAL_SENSORS_CHANGED,
)
from .coordinator import AppliancesCoordinator, DevicesCoordinator
from .options import NatureRemoOptions, get_options
from .runtime import NatureRemoConfigEntry, NatureRemoRuntime

_LOGGER = logging.getLogger(__name__)

# hass.data key holding the rate-limit pause of each access token.
_RATE_LIMIT_KEY = f"{DOMAIN}_rate_limit"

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
    if DOMAIN in config:
        hass.async_create_task(
            hass.config_entries.flow.async_init(
                DOMAIN,
                context={"source": config_entries.SOURCE_IMPORT},
                data=dict(config[DOMAIN]),
            )
        )

    return True


async def async_setup_entry(hass: HomeAssistant, entry: NatureRemoConfigEntry) -> bool:
    """Set up Nature Remo from a config entry."""
    _LOGGER.debug("Setting up Nature Remo config entry.")
    access_token = entry.data[CONF_ACCESS_TOKEN]
    options = get_options(entry)
    api = NatureRemoAPI(
        access_token, async_get_clientsession(hass), _rate_limit_pause(hass, access_token)
    )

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

    entry.runtime_data = NatureRemoRuntime(
        api=api,
        appliances=appliances,
        devices=devices,
        echonet_enabled=options.echonet_enabled,
        data_snapshot=dict(entry.data),
    )

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: NatureRemoConfigEntry) -> bool:
    """Unload a Nature Remo config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        runtime = entry.runtime_data
        await runtime.appliances.async_shutdown()
        if runtime.devices is not None:
            await runtime.devices.async_shutdown()

    return unload_ok


def _rate_limit_pause(hass: HomeAssistant, access_token: str) -> RateLimitPause:
    """Return the rate-limit pause shared by every client that uses this token.

    It is kept across setup retries and reloads. It is keyed by a hash so the
    token itself is not left lying around in hass.data.
    """
    key = hashlib.sha256(access_token.encode()).hexdigest()
    return hass.data.setdefault(_RATE_LIMIT_KEY, {}).setdefault(key, RateLimitPause())


async def _async_options_updated(hass: HomeAssistant, entry: NatureRemoConfigEntry) -> None:
    """Apply changed options without reloading the entry.

    Only what changed touches the API: enabling the Remo sensors makes the
    first /1/devices request and disabling them stops it. /1/appliances is
    never fetched just because an option changed.
    """
    runtime = entry.runtime_data

    # The config flow (reauth) only updates the entry and leaves the reload to
    # this listener; Home Assistant 2026.12 no longer accepts a flow that
    # reloads an entry that has an update listener. The data is what the entry
    # was set up with (token, default temperatures), so a change needs a reload.
    if dict(entry.data) != runtime.data_snapshot:
        hass.config_entries.async_schedule_reload(entry.entry_id)
        return

    options = get_options(entry)

    # Takes effect when the next poll is scheduled.
    runtime.appliances.update_interval = timedelta(seconds=options.appliances_interval)

    if not await _async_apply_sensors_option(hass, entry, runtime, options):
        return
    _apply_echonet_option(hass, entry, runtime, options)


async def _async_apply_sensors_option(
    hass: HomeAssistant,
    entry: NatureRemoConfigEntry,
    runtime: NatureRemoRuntime,
    options: NatureRemoOptions,
) -> bool:
    """Switch the Remo sensors on or off. Return False when a reload was scheduled."""
    devices = runtime.devices
    if options.sensors_enabled and devices is None:
        devices = DevicesCoordinator(hass, entry, runtime.api, options.sensors_interval)
        await devices.async_refresh()  # first access; entities add themselves below
        if not devices.last_update_success:
            # Without data there is nothing to add, and a coordinator nobody
            # listens to never polls again. Let the setup's own retry (which also
            # honours a rate-limit pause) bring the sensors up.
            hass.config_entries.async_schedule_reload(entry.entry_id)
            return False
        runtime.devices = devices
        async_dispatcher_send(hass, SIGNAL_SENSORS_CHANGED.format(entry.entry_id))
    elif not options.sensors_enabled and devices is not None:
        runtime.devices = None
        await devices.async_shutdown()
        _remove_entities(hass, entry, _is_remo_sensor)
        async_dispatcher_send(hass, SIGNAL_SENSORS_CHANGED.format(entry.entry_id))
    elif devices is not None:
        devices.update_interval = timedelta(seconds=options.sensors_interval)
    return True


def _apply_echonet_option(
    hass: HomeAssistant,
    entry: NatureRemoConfigEntry,
    runtime: NatureRemoRuntime,
    options: NatureRemoOptions,
) -> None:
    """Switch the ECHONET Lite sensors on or off.

    Their values ride on the appliance poll, so this only adds or removes
    entities; it never causes a request of its own.
    """
    if options.echonet_enabled and not runtime.echonet_enabled:
        runtime.echonet_enabled = True
        async_dispatcher_send(hass, SIGNAL_ECHONET_ENABLED.format(entry.entry_id))
    elif not options.echonet_enabled and runtime.echonet_enabled:
        runtime.echonet_enabled = False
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
    hass: HomeAssistant,
    entry: NatureRemoConfigEntry,
    matches: Callable[[er.RegistryEntry], bool],
) -> None:
    """Delete this entry's registry entries that match."""
    registry = er.async_get(hass)
    for registry_entry in er.async_entries_for_config_entry(registry, entry.entry_id):
        if matches(registry_entry):
            _LOGGER.debug("Removing entity %s", registry_entry.entity_id)
            registry.async_remove(registry_entry.entity_id)
