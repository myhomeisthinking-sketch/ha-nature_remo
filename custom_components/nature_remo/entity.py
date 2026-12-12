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


class _NatureRemoEntity(CoordinatorEntity):
    """What every Nature Remo entity shares; subclasses say which poll they read."""

    _data_key: str  # key of the coordinator data that holds this entity's item
    _item_id: str  # id of that item

    def __init__(
        self, coordinator: DataUpdateCoordinator, name: str, device: dict[str, Any]
    ) -> None:
        super().__init__(coordinator)
        self._name = name
        self._device = device

    @cached_property
    def name(self) -> str | None:
        """Return the name of the entity."""
        return self._name

    @cached_property
    def should_poll(self) -> bool:
        """Return the polling requirement of the entity."""
        return False

    @property
    def available(self) -> bool:
        """Return whether the item is still present in the latest poll."""
        return super().available and self._item_id in (
            self.coordinator.data.get(self._data_key) or {}
        )

    @cached_property
    def device_info(self) -> DeviceInfo | None:
        """Return the device info for the entity."""
        return _device_info(self._device)


class NatureRemoBase(_NatureRemoEntity):
    """Entity of an appliance (/1/appliances): air conditioner, smart meter."""

    _data_key = "appliances"

    def __init__(self, coordinator: DataUpdateCoordinator, appliance: dict[str, Any]) -> None:
        super().__init__(coordinator, f"Nature Remo {appliance['nickname']}", appliance["device"])
        self._appliance_id = appliance["id"]
        self._item_id = self._appliance_id

    @cached_property
    def unique_id(self) -> str | None:
        """Return a unique ID."""
        return self._appliance_id


class NatureRemoDeviceBase(_NatureRemoEntity):
    """Entity of a Remo device (/1/devices): its built-in sensors."""

    _data_key = "devices"

    def __init__(self, coordinator: DataUpdateCoordinator, device: dict[str, Any]) -> None:
        super().__init__(coordinator, f"Nature Remo {device['name']}", device)
        self._item_id = device["id"]

    @cached_property
    def unique_id(self) -> str | None:
        """Return a unique ID."""
        return self._device["id"]
