"""Update coordinators for the Nature Remo integration."""

import logging
from datetime import timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .api import NatureRemoAPI

_LOGGER = logging.getLogger(__name__)


class AppliancesCoordinator(DataUpdateCoordinator[dict[str, dict[str, Any]]]):
    """Polls /1/appliances: air conditioners and ECHONET Lite meters share this one poll."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        api: NatureRemoAPI,
        seconds: int,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name="Nature Remo appliances",
            update_interval=timedelta(seconds=seconds),
        )
        self._api = api

    async def _async_update_data(self) -> dict[str, dict[str, Any]]:
        return await self._api.get_appliances()


class DevicesCoordinator(DataUpdateCoordinator[dict[str, dict[str, Any]]]):
    """Polls /1/devices (Remo sensors). Exists only while sensors are enabled."""

    def __init__(
        self, hass: HomeAssistant, entry: ConfigEntry, api: NatureRemoAPI, seconds: int
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name="Nature Remo devices",
            update_interval=timedelta(seconds=seconds),
        )
        self._api = api

    async def _async_update_data(self) -> dict[str, dict[str, Any]]:
        return await self._api.get_devices()
