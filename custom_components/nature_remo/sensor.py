"""Support for Nature Remo E energy sensor."""

import logging
from typing import Any

from homeassistant.components.sensor import SensorEntity, SensorEntityDescription
from homeassistant.components.sensor.const import SensorDeviceClass, SensorStateClass
from homeassistant.const import (
    LIGHT_LUX,
    UnitOfEnergy,
    UnitOfPower,
    UnitOfRatio,
    UnitOfTemperature,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from propcache.api import cached_property

from .const import ROOM_SENSOR_KINDS, SIGNAL_ECHONET_ENABLED, SIGNAL_SENSORS_CHANGED
from .echonet import (
    EPC_CUMULATIVE_CONSUMED_ENERGY,
    EPC_CUMULATIVE_RETURNED_ENERGY,
    EPC_MEASURED_INSTANTANEOUS_POWER,
    calculate_cumulative_energy,
    has_epc,
    parse_echonet_properties,
)
from .entity import NatureRemoBase, NatureRemoDeviceBase
from .runtime import NatureRemoConfigEntry

_LOGGER = logging.getLogger(__name__)

# Device class and unit of each room sensor, by key in the device's "newest_events".
# The keys are those of ROOM_SENSOR_KINDS, which also names the entity.
_ROOM_SENSORS: dict[str, tuple[SensorDeviceClass, str]] = {
    "te": (SensorDeviceClass.TEMPERATURE, UnitOfTemperature.CELSIUS),
    "hu": (SensorDeviceClass.HUMIDITY, UnitOfRatio.PERCENTAGE),
    "il": (SensorDeviceClass.ILLUMINANCE, LIGHT_LUX),
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: NatureRemoConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the Remo room sensors and the ECHONET Lite meter sensors.

    Each group has its own on/off switch. The Remo sensors have their own
    coordinator and the meters use the appliance one. When a group is turned
    on later, the entry signals and that group is added then.
    """
    _LOGGER.debug("Setting up sensor platform.")
    runtime = entry.runtime_data

    @callback
    def _add_remo_sensors() -> None:
        # Also signalled when the sensors are turned off; the entities are
        # removed through the registry then, so there is nothing to add.
        devices = runtime.devices
        if devices is not None:
            async_add_entities(_remo_sensor_entities(devices))

    @callback
    def _add_echonet_sensors() -> None:
        async_add_entities(_echonet_entities(runtime.appliances))

    entry.async_on_unload(
        async_dispatcher_connect(
            hass, SIGNAL_SENSORS_CHANGED.format(entry.entry_id), _add_remo_sensors
        )
    )
    entry.async_on_unload(
        async_dispatcher_connect(
            hass, SIGNAL_ECHONET_ENABLED.format(entry.entry_id), _add_echonet_sensors
        )
    )
    _add_remo_sensors()
    if runtime.echonet_enabled:
        _add_echonet_sensors()


def _echonet_entities(coordinator: DataUpdateCoordinator) -> list[SensorEntity]:
    """ECHONET Lite smart-meter sensors (served by /1/appliances)."""
    entities: list[SensorEntity] = []
    for appliance in coordinator.data["appliances"].values():
        if appliance["type"] == "EL_SMART_METER":
            entities.append(NatureRemoE(coordinator, appliance))
            properties = _smart_meter_properties(appliance)
            if has_epc(properties, EPC_CUMULATIVE_CONSUMED_ENERGY):
                entities.append(NatureRemoEnergySensor(coordinator, appliance))
            if has_epc(properties, EPC_CUMULATIVE_RETURNED_ENERGY):
                entities.append(NatureRemoReturnedEnergySensor(coordinator, appliance))
    return entities


def _remo_sensor_entities(coordinator: DataUpdateCoordinator) -> list[SensorEntity]:
    """Temperature, humidity and illuminance sensors (served by /1/devices)."""
    entities: list[SensorEntity] = []
    for device in coordinator.data["devices"].values():
        entities.extend(
            NatureRemoRoomSensor(coordinator, device, event)
            for event in device.get("newest_events") or {}
            if event in ROOM_SENSOR_KINDS
        )
    return entities


def _smart_meter_properties(appliance: dict[str, Any]) -> dict[int, float]:
    """Return parsed ECHONET Lite properties for a smart meter appliance."""
    try:
        properties = appliance["smart_meter"]["echonetlite_properties"]
    except KeyError, TypeError:
        return {}
    return parse_echonet_properties(properties or [])


def _appliance_or_none(entity: NatureRemoBase) -> dict[str, Any] | None:
    """Return the appliance payload, or None when this poll no longer includes it."""
    appliance = (entity.coordinator.data.get("appliances") or {}).get(entity._appliance_id)
    if isinstance(appliance, dict):
        return appliance
    return None


def _device_event_value(entity: NatureRemoDeviceBase, event: str) -> float | None:
    """Return one newest-event value, or None when the device or event is gone."""
    device = (entity.coordinator.data.get("devices") or {}).get(entity._device["id"])
    if not isinstance(device, dict):
        return None
    try:
        return device["newest_events"][event]["val"]
    except KeyError, TypeError:
        return None


class NatureRemoE(NatureRemoBase, SensorEntity):
    """Implementation of a Nature Remo E sensor."""

    def __init__(self, coordinator: DataUpdateCoordinator, appliance: dict[str, Any]) -> None:
        super().__init__(coordinator, appliance)
        self._name = self._name.strip() + " Power"
        self.entity_description = SensorEntityDescription(
            key="power",
            name=self._name,
            device_class=SensorDeviceClass.POWER,
            state_class=SensorStateClass.MEASUREMENT,
            native_unit_of_measurement=UnitOfPower.WATT,
        )

    @property
    def native_value(self) -> float | None:
        """Return the state of the sensor."""
        appliance = _appliance_or_none(self)
        if appliance is None:
            return None
        measured_instantaneous = _smart_meter_properties(appliance).get(
            EPC_MEASURED_INSTANTANEOUS_POWER
        )
        _LOGGER.debug("Current state: %sW", measured_instantaneous)
        return measured_instantaneous


class NatureRemoCumulativeEnergySensorBase(NatureRemoBase, SensorEntity):
    """Cumulative energy sensor base for Nature Remo E."""

    _epc: int
    _sensor_type: str

    def __init__(self, coordinator: DataUpdateCoordinator, appliance: dict[str, Any]) -> None:
        super().__init__(coordinator, appliance)
        self._name = self._name.strip() + f" Energy ({self._sensor_type})"
        self._attr_native_unit_of_measurement = UnitOfEnergy.KILO_WATT_HOUR
        self._attr_device_class = SensorDeviceClass.ENERGY
        self._attr_state_class = SensorStateClass.TOTAL_INCREASING

    @property
    def native_value(self) -> float | None:
        appliance = _appliance_or_none(self)
        if appliance is None:
            return None
        try:
            return calculate_cumulative_energy(_smart_meter_properties(appliance), self._epc)
        except (KeyError, TypeError, ValueError) as err:
            _LOGGER.warning("Energy calculation error for EPC %s: %s", self._epc, err)
            return None

    @property
    def available(self) -> bool:
        if not super().available:
            return False
        appliance = _appliance_or_none(self)
        if appliance is None:
            return False
        try:
            return has_epc(_smart_meter_properties(appliance), self._epc)
        except KeyError, TypeError, ValueError:
            return False

    @cached_property
    def unique_id(self) -> str | None:
        return f"{self._appliance_id}-cumulative-energy-{self._sensor_type.lower()}"


class NatureRemoEnergySensor(NatureRemoCumulativeEnergySensorBase):
    """Cumulative energy consumed."""

    _epc = EPC_CUMULATIVE_CONSUMED_ENERGY
    _sensor_type = "Consumed"


class NatureRemoReturnedEnergySensor(NatureRemoCumulativeEnergySensorBase):
    """Cumulative energy returned (sold back) to the grid."""

    _epc = EPC_CUMULATIVE_RETURNED_ENERGY
    _sensor_type = "Returned"


class NatureRemoRoomSensor(NatureRemoDeviceBase, SensorEntity):
    """Temperature, humidity or illuminance measured by a Remo."""

    def __init__(
        self, coordinator: DataUpdateCoordinator, device: dict[str, Any], event: str
    ) -> None:
        super().__init__(coordinator, device)
        self._event = event
        self._kind = ROOM_SENSOR_KINDS[event]
        self._name = f"{self._name.strip()} {self._kind.capitalize()}"
        self._attr_device_class, self._attr_native_unit_of_measurement = _ROOM_SENSORS[event]

    @cached_property
    def unique_id(self) -> str | None:
        """Return a unique ID."""
        return f"{self._device['id']}-{self._kind}"

    @property
    def native_value(self) -> float | None:
        """Return the state of the sensor."""
        return _device_event_value(self, self._event)
