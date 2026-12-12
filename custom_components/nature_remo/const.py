"""Constants for the Nature Remo integration."""

from homeassistant.const import Platform

RESOURCE = "https://api.nature.global/1"

DOMAIN = "nature_remo"
PLATFORMS: list[Platform] = [Platform.CLIMATE, Platform.SENSOR]
# Platforms that older versions registered; their entities are removed on setup.
LEGACY_ENTITY_DOMAINS = {"switch", "light", "media_player"}

CONF_COOL_TEMP = "cool_temperature"
CONF_HEAT_TEMP = "heat_temperature"
DEFAULT_COOL_TEMP = 28
DEFAULT_HEAT_TEMP = 20

# Options (entry.options). All intervals are seconds.
CONF_APPLIANCES_INTERVAL = "appliances_interval"
CONF_SENSORS_ENABLED = "sensors_enabled"
CONF_SENSORS_INTERVAL = "sensors_interval"
CONF_ECHONET_ENABLED = "echonet_enabled"
DEFAULT_APPLIANCES_INTERVAL = 600
DEFAULT_SENSORS_ENABLED = True
DEFAULT_SENSORS_INTERVAL = 60
DEFAULT_ECHONET_ENABLED = True
MIN_INTERVAL = 60
MAX_INTERVAL = 3600

# Dispatcher signals (formatted with the config entry id).
SIGNAL_SENSORS_CHANGED = f"{DOMAIN}_sensors_changed_{{}}"
SIGNAL_ECHONET_ENABLED = f"{DOMAIN}_echonet_enabled_{{}}"

# Room sensors served by /1/devices: key in "newest_events" -> name. The name is
# also the suffix of the entity's unique id (device id + "-" + name).
ROOM_SENSOR_KINDS = {"te": "temperature", "hu": "humidity", "il": "illuminance"}
REMO_SENSOR_SUFFIXES = tuple(f"-{kind}" for kind in ROOM_SENSOR_KINDS.values())
