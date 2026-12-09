"""Base entities for the Nature Remo integration."""

from typing import Any

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity, DataUpdateCoordinator
from propcache.api import cached_property

from .const import DOMAIN


def _device_info(device: dict[str, Any]) -> DeviceInfo:
    """Return registry info with the product name and the hardware serial separated."""
    firmware = device.get("firmware_version") or ""
    model = firmware.split("/", 1)[0] if firmware else "Nature Remo"
    return {
        "identifiers": {(DOMAIN, device["id"])},
        "name": device["name"] or "Unknown Device",
        "manufacturer": "Nature Remo",
        "model": model,
        "serial_number": device.get("serial_number"),
        "sw_version": firmware or "Unknown Version",
    }


class NatureRemoBase(CoordinatorEntity):
    """Nature Remo entity base class."""

    def __init__(self, coordinator: DataUpdateCoordinator, appliance: dict[str, Any]) -> None:
        super().__init__(coordinator)
        self._name = f"Nature Remo {appliance['nickname']}"
        self._appliance_id = appliance["id"]
        self._device = appliance["device"]

    @cached_property
    def name(self) -> str | None:
        """Return the name of the sensor."""
        return self._name

    @cached_property
    def unique_id(self) -> str | None:
        """Return a unique ID."""
        return self._appliance_id

    @cached_property
    def should_poll(self) -> bool:
        """Return the polling requirement of the entity."""
        return False

    @property
    def available(self) -> bool:
        """Return whether the appliance is still present in the latest poll."""
        return super().available and self._appliance_id in (
            self.coordinator.data.get("appliances") or {}
        )

    @cached_property
    def device_info(self) -> DeviceInfo | None:
        """Return the device info for the sensor."""
        return _device_info(self._device)


class NatureRemoDeviceBase(CoordinatorEntity):
    """Nature Remo Device entity base class."""

    def __init__(self, coordinator: DataUpdateCoordinator, device: dict[str, Any]) -> None:
        super().__init__(coordinator)
        self._name = f"Nature Remo {device['name']}"
        self._device = device

    @cached_property
    def name(self) -> str | None:
        """Return the name of the sensor."""
        return self._name

    @cached_property
    def unique_id(self) -> str | None:
        """Return a unique ID."""
        return self._device["id"]

    @cached_property
    def should_poll(self) -> bool:
        """Return the polling requirement of the entity."""
        return False

    @property
    def available(self) -> bool:
        """Return whether the device is still present in the latest poll."""
        return super().available and self._device["id"] in (
            self.coordinator.data.get("devices") or {}
        )

    @cached_property
    def device_info(self) -> DeviceInfo | None:
        """Return the device info for the sensor."""
        return _device_info(self._device)
