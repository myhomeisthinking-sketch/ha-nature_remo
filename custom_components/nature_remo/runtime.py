"""Runtime data of a Nature Remo config entry."""

from dataclasses import dataclass
from typing import Any

from homeassistant.config_entries import ConfigEntry

from .api import NatureRemoAPI
from .coordinator import AppliancesCoordinator, DevicesCoordinator


@dataclass
class NatureRemoRuntime:
    """What a loaded config entry shares between its platforms (entry.runtime_data)."""

    api: NatureRemoAPI
    appliances: AppliancesCoordinator
    # Present only while the Remo built-in sensors are enabled.
    devices: DevicesCoordinator | None
    echonet_enabled: bool
    # entry.data as the entry was set up with; a different value needs a reload.
    data_snapshot: dict[str, Any]


type NatureRemoConfigEntry = ConfigEntry[NatureRemoRuntime]
