"""Update coordinators for the Nature Remo integration."""

import logging
from datetime import timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .api import NatureRemoAPI

_LOGGER = logging.getLogger(__name__)

type NatureRemoData = dict[str, dict[str, dict[str, Any]]]


class _NatureRemoCoordinator(DataUpdateCoordinator[NatureRemoData]):
    """Shared set-up of the two polls; each subclass fetches one API."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        api: NatureRemoAPI,
        seconds: int,
        name: str,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=name,
            update_interval=timedelta(seconds=seconds),
        )
        self._api = api


class AppliancesCoordinator(_NatureRemoCoordinator):
    """Polls /1/appliances: air conditioners and ECHONET Lite meters share this one poll."""

    def __init__(
        self, hass: HomeAssistant, entry: ConfigEntry, api: NatureRemoAPI, seconds: int
    ) -> None:
        super().__init__(hass, entry, api, seconds, "Nature Remo appliances")

    async def _async_update_data(self) -> NatureRemoData:
        return await self._api.get_appliances()


class DevicesCoordinator(_NatureRemoCoordinator):
    """Polls /1/devices (Remo sensors). Exists only while sensors are enabled."""

    def __init__(
        self, hass: HomeAssistant, entry: ConfigEntry, api: NatureRemoAPI, seconds: int
    ) -> None:
        super().__init__(hass, entry, api, seconds, "Nature Remo devices")

    async def _async_update_data(self) -> NatureRemoData:
        return await self._api.get_devices()
