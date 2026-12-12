"""Support for Nature Remo AC."""

import logging
from collections.abc import Callable, Mapping
from typing import Any
from urllib.parse import quote

from homeassistant.components.climate import ClimateEntity
from homeassistant.components.climate.const import ClimateEntityFeature, HVACMode
from homeassistant.const import ATTR_TEMPERATURE, UnitOfTemperature
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from propcache.api import cached_property

from .api import NatureRemoAPI
from .const import (
    CONF_COOL_TEMP,
    CONF_HEAT_TEMP,
    DEFAULT_COOL_TEMP,
    DEFAULT_HEAT_TEMP,
    SIGNAL_SENSORS_CHANGED,
)
from .coordinator import AppliancesCoordinator, DevicesCoordinator
from .entity import NatureRemoBase
from .runtime import NatureRemoConfigEntry

_LOGGER = logging.getLogger(__name__)

SUPPORT_FLAGS = (
    ClimateEntityFeature.TARGET_TEMPERATURE
    | ClimateEntityFeature.FAN_MODE
    | ClimateEntityFeature.SWING_MODE
    | ClimateEntityFeature.TURN_ON
    | ClimateEntityFeature.TURN_OFF
)

MODE_HA_TO_REMO = {
    HVACMode.AUTO: "auto",
    HVACMode.FAN_ONLY: "blow",
    HVACMode.COOL: "cool",
    HVACMode.DRY: "dry",
    HVACMode.HEAT: "warm",
    HVACMode.OFF: "power-off",
}

MODE_REMO_TO_HA: dict[str, HVACMode] = {
    "auto": HVACMode.AUTO,
    "blow": HVACMode.FAN_ONLY,
    "cool": HVACMode.COOL,
    "dry": HVACMode.DRY,
    "warm": HVACMode.HEAT,
    "power-off": HVACMode.OFF,
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: NatureRemoConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the Nature Remo AC."""
    _LOGGER.debug("Setting up climate platform.")
    runtime = entry.runtime_data
    async_add_entities(
        [
            NatureRemoAC(runtime.appliances, runtime.api, appliance, entry.data, runtime.devices)
            for appliance in runtime.appliances.data["appliances"].values()
            if appliance["type"] == "AC"
        ]
    )


def _format_temperature(value: float) -> str:
    """Format a temperature for the API: a whole number has no decimal point.

    The API rejects "28.0". Values read back from the config entry are floats
    (the number selector returns one), so they need this as well.
    """
    number = float(value)
    return str(int(number)) if number.is_integer() else str(number)


class NatureRemoAC(NatureRemoBase, ClimateEntity):
    """Implementation of a Nature Remo E sensor."""

    _attr_translation_key = "ac"

    def __init__(
        self,
        coordinator: AppliancesCoordinator,
        api: NatureRemoAPI,
        appliance: dict[str, Any],
        config: Mapping[str, Any],
        devices_coordinator: DevicesCoordinator | None = None,
    ) -> None:
        super().__init__(coordinator, appliance)
        self._api: NatureRemoAPI = api
        # Present only while Remo sensors are enabled; the current temperature
        # comes from /1/devices and is left empty without it.
        self._devices_coordinator = devices_coordinator
        self._devices_unsub: Callable[[], None] | None = None
        self._default_temp: dict[HVACMode, float] = {
            HVACMode.COOL: config.get(CONF_COOL_TEMP, DEFAULT_COOL_TEMP),
            HVACMode.HEAT: config.get(CONF_HEAT_TEMP, DEFAULT_HEAT_TEMP),
        }
        self._modes = appliance["aircon"]["range"]["modes"]
        self._hvac_mode: HVACMode | None = None
        self._current_temperature: float | None = None
        self._target_temperature: float | None = None
        self._remo_mode: str | None = None
        self._fan_mode: str | None = None
        self._swing_mode: str | None = None
        self._last_target_temperature: dict[str, float | None] = {v: None for v in MODE_REMO_TO_HA}
        self._update(appliance["settings"])
        self._refresh_current_temperature()

    @cached_property
    def supported_features(self) -> ClimateEntityFeature:
        """Return the list of supported features."""
        return SUPPORT_FLAGS

    @property
    def native_current_temperature(self) -> float | None:
        """Return the current temperature in the unit of this thermostat."""
        return self._current_temperature

    @cached_property
    def native_temperature_unit(self) -> str:
        """Return the unit of measurement which this thermostat uses."""
        return UnitOfTemperature.CELSIUS

    @property
    def min_temp(self) -> float:
        """Return the minimum temperature."""
        temp_range = self._current_mode_temp_range()
        if len(temp_range) == 0:
            return 0
        return min(temp_range)

    @property
    def max_temp(self) -> float:
        """Return the maximum temperature."""
        temp_range = self._current_mode_temp_range()
        if len(temp_range) == 0:
            return 0
        return max(temp_range)

    @property
    def native_target_temperature(self) -> float | None:
        """Return the temperature we try to reach, in the unit of this thermostat."""
        _LOGGER.debug("Current target temperature: %s", self._target_temperature)
        return self._target_temperature

    @property
    def target_temperature_step(self) -> float:
        """Return the supported step of target temperature."""
        temp_range = self._current_mode_temp_range()
        if len(temp_range) >= 2:
            # determine step from the gap of first and second temperature
            step = round(temp_range[1] - temp_range[0], 1)
            if step in [1.0, 0.5]:  # valid steps
                return step
        return 1

    @property
    def hvac_mode(self) -> HVACMode | None:
        """Return hvac operation ie. heat, cool mode."""
        return self._hvac_mode

    @cached_property
    def hvac_modes(self) -> list[HVACMode]:
        """Return the list of available operation modes."""
        remo_modes = list(self._modes.keys())
        ha_modes = [MODE_REMO_TO_HA[mode] for mode in remo_modes]
        ha_modes.append(HVACMode.OFF)
        return ha_modes

    @property
    def fan_mode(self) -> str | None:
        """Return the fan setting."""
        return self._fan_mode

    @property
    def fan_modes(self) -> list[str]:
        """List of available fan modes."""
        return self._modes[self._remo_mode]["vol"]

    @property
    def swing_mode(self) -> str | None:
        """Return the swing setting."""
        return self._swing_mode

    @property
    def swing_modes(self) -> list[str]:
        """List of available swing modes."""
        return self._modes[self._remo_mode]["dir"]

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return device specific state attributes."""
        return {
            "previous_target_temperature": self._last_target_temperature,
        }

    async def async_turn_off(self) -> None:
        """Turn the entity off."""
        await self.async_set_hvac_mode(HVACMode.OFF)

    async def async_turn_on(self) -> None:
        """Turn the entity on."""
        if self._remo_mode is None:
            # if the mode is unknown, set to the default mode
            await self.async_set_hvac_mode(HVACMode.COOL)
        else:
            await self.async_set_hvac_mode(MODE_REMO_TO_HA[self._remo_mode])

    async def async_set_temperature(self, **kwargs: Any) -> None:
        """Set new target temperature."""
        target_temp = kwargs.get(ATTR_TEMPERATURE)
        if target_temp is None:
            return
        _LOGGER.debug("Set temperature: %s", target_temp)
        await self._post({"temperature": _format_temperature(target_temp)})

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        """Set new target hvac mode."""
        _LOGGER.debug("Set hvac mode: %s", hvac_mode)
        mode = MODE_HA_TO_REMO[hvac_mode]
        if mode == MODE_HA_TO_REMO[HVACMode.OFF]:
            await self._post({"button": mode})
        else:
            data: dict[str, Any] = {"operation_mode": mode}
            last_temp = self._last_target_temperature.get(mode)
            if last_temp is not None:
                data["temperature"] = last_temp
            elif self._default_temp.get(hvac_mode):
                data["temperature"] = _format_temperature(self._default_temp[hvac_mode])
            await self._post(data)

    async def async_set_fan_mode(self, fan_mode: str) -> None:
        """Set new target fan mode."""
        _LOGGER.debug("Set fan mode: %s", fan_mode)
        await self._post({"air_volume": fan_mode})

    async def async_set_swing_mode(self, swing_mode: str) -> None:
        """Set new target swing operation."""
        _LOGGER.debug("Set swing mode: %s", swing_mode)
        await self._post({"air_direction": swing_mode})

    def _update(self, ac_settings: dict[str, Any]) -> None:
        # hold this to determin the ac mode while it's turned-off
        self._remo_mode = ac_settings["mode"]
        try:
            self._target_temperature = float(ac_settings["temp"])
            self._last_target_temperature[self._remo_mode] = ac_settings["temp"]  # type: ignore[assignment]
        except KeyError, ValueError:
            self._target_temperature = None

        if ac_settings["button"] == MODE_HA_TO_REMO[HVACMode.OFF]:
            self._hvac_mode = HVACMode.OFF
        else:
            self._hvac_mode = MODE_REMO_TO_HA[self._remo_mode]  # type: ignore[index]

        self._fan_mode = ac_settings["vol"] or None
        self._swing_mode = ac_settings["dir"] or None

    def _refresh_current_temperature(self) -> None:
        """Take the room temperature from /1/devices; None while sensors are off."""
        self._current_temperature = None
        if self._devices_coordinator is None:
            return
        device = (self._devices_coordinator.data.get("devices") or {}).get(self._device["id"])
        try:
            self._current_temperature = float(device["newest_events"]["te"]["val"])  # type: ignore[index]
        except KeyError, TypeError, ValueError:
            self._current_temperature = None

    async def async_added_to_hass(self) -> None:
        """Follow the sensor on/off switch and the devices coordinator."""
        await super().async_added_to_hass()
        entry_id = self.coordinator.config_entry.entry_id  # type: ignore[union-attr]
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, SIGNAL_SENSORS_CHANGED.format(entry_id), self._handle_sensors_changed
            )
        )
        self.async_on_remove(self._unsubscribe_devices)
        self._subscribe_devices()

    def _subscribe_devices(self) -> None:
        self._unsubscribe_devices()
        if self._devices_coordinator is not None:
            self._devices_unsub = self._devices_coordinator.async_add_listener(
                self._handle_devices_update
            )

    @callback
    def _unsubscribe_devices(self) -> None:
        if self._devices_unsub is not None:
            self._devices_unsub()
            self._devices_unsub = None

    @callback
    def _handle_sensors_changed(self) -> None:
        """Sensors were turned on or off: switch coordinator and update the temperature."""
        runtime = getattr(self.coordinator.config_entry, "runtime_data", None)
        self._devices_coordinator = runtime.devices if runtime else None
        self._subscribe_devices()
        self._refresh_current_temperature()
        self.async_write_ha_state()

    @callback
    def _handle_devices_update(self) -> None:
        self._refresh_current_temperature()
        self.async_write_ha_state()

    @callback
    def _handle_coordinator_update(self) -> None:
        """Handle updated appliance data from the coordinator."""
        appliance = (self.coordinator.data.get("appliances") or {}).get(self._appliance_id)
        if appliance is not None:
            self._update(appliance["settings"])
        self.async_write_ha_state()

    async def _post(self, data: dict[str, Any]) -> None:
        """Send a command and show the settings the API returns for it."""
        appliance_id = quote(self._appliance_id, safe="")
        response = await self._api.post(f"/appliances/{appliance_id}/aircon_settings", data)
        self._update(response)
        self.async_write_ha_state()

    def _current_mode_temp_range(self) -> list[float]:
        temp_range = self._modes[self._remo_mode]["temp"]
        return list(map(float, filter(None, temp_range)))  # type: ignore[arg-type]
