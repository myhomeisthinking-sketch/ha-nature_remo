"""Config flow for the Nature Remo integration."""

from collections.abc import Mapping
from typing import Any

import probatio
from homeassistant import config_entries
from homeassistant.config_entries import ConfigEntry, ConfigFlowResult, OptionsFlow
from homeassistant.const import CONF_ACCESS_TOKEN
from homeassistant.core import callback
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    BooleanSelector,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)
from homeassistant.helpers.update_coordinator import UpdateFailed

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
    MAX_INTERVAL,
    MIN_INTERVAL,
)
from .options import get_options


class NatureRemoConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Nature Remo."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(_config_entry: ConfigEntry) -> "NatureRemoOptionsFlow":
        """Return the options flow."""
        return NatureRemoOptionsFlow()

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Handle the initial step."""
        errors: dict[str, str] = {}

        if user_input is not None:
            user_input = _clean_token(user_input)
            errors = await self._validate_input(user_input)
            if not errors:
                await self.async_set_unique_id(DOMAIN)
                self._abort_if_unique_id_configured(reload_on_update=False)
                return self.async_create_entry(title="Nature Remo", data=user_input)

        return self.async_show_form(
            step_id="user",
            data_schema=self._schema(user_input),
            errors=errors,
        )

    async def async_step_import(self, import_input: dict[str, Any]) -> ConfigFlowResult:
        """Import a YAML configuration."""
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured(reload_on_update=False)

        import_input = _clean_token(import_input)
        errors = await self._validate_input(import_input)
        if errors:
            return self.async_abort(reason=next(iter(errors.values())))

        return self.async_create_entry(title="Nature Remo", data=import_input)

    async def async_step_reauth(self, _entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        """Start reauthentication after Nature Remo rejects the token."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for a new access token and reload the entry.

        Only the token is asked for; the default temperatures stay as they are.
        The entry is updated without async_update_reload_and_abort: Home
        Assistant 2026.12 rejects that for an entry that has an update
        listener. A loaded entry's listener sees the changed data and reloads
        it; an entry whose setup failed never registered a listener, so it is
        reloaded here.
        """
        errors: dict[str, str] = {}
        if user_input is not None:
            user_input = _clean_token(user_input)
            errors = await self._validate_input(user_input)
            if not errors:
                entry = self._get_reauth_entry()
                has_listener = bool(entry.update_listeners)
                self.hass.config_entries.async_update_entry(
                    entry, data={**entry.data, CONF_ACCESS_TOKEN: user_input[CONF_ACCESS_TOKEN]}
                )
                if not has_listener:
                    self.hass.config_entries.async_schedule_reload(entry.entry_id)
                return self.async_abort(reason="reauth_successful")

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=probatio.Schema({probatio.Required(CONF_ACCESS_TOKEN): _token_selector()}),
            errors=errors,
        )

    async def _validate_input(self, user_input: dict[str, Any]) -> dict[str, str]:
        """Validate the user input allows us to connect."""
        if not _is_plausible_token(user_input[CONF_ACCESS_TOKEN]):
            # Never send it: a stray space or control character inside the token
            # is not something to put in an HTTP header.
            return {"base": "invalid_auth"}
        session = async_get_clientsession(self.hass)
        api = NatureRemoAPI(user_input[CONF_ACCESS_TOKEN], session)
        try:
            await api.get_appliances()
        except ConfigEntryAuthFailed:
            return {"base": "invalid_auth"}
        except UpdateFailed:
            return {"base": "cannot_connect"}
        except Exception:  # noqa: BLE001 - unknown failures stay on the form
            return {"base": "unknown"}
        return {}

    def _schema(self, user_input: dict[str, Any] | None = None) -> probatio.Schema:
        """Return the config flow schema."""
        user_input = user_input or {}
        return probatio.Schema(
            {
                probatio.Required(CONF_ACCESS_TOKEN): _token_selector(),
                probatio.Optional(
                    CONF_COOL_TEMP, default=user_input.get(CONF_COOL_TEMP, DEFAULT_COOL_TEMP)
                ): _temperature_selector(),
                probatio.Optional(
                    CONF_HEAT_TEMP, default=user_input.get(CONF_HEAT_TEMP, DEFAULT_HEAT_TEMP)
                ): _temperature_selector(),
            }
        )


def _clean_token(user_input: dict[str, Any]) -> dict[str, Any]:
    """Trim whitespace pasted around the token and store the temperatures as whole numbers.

    A newline would break the header. The number selector hands back floats
    (28.0), which the API does not accept as a temperature.
    """
    cleaned = {**user_input, CONF_ACCESS_TOKEN: str(user_input[CONF_ACCESS_TOKEN]).strip()}
    for key in (CONF_COOL_TEMP, CONF_HEAT_TEMP):
        if key in cleaned:
            cleaned[key] = int(cleaned[key])
    return cleaned


def _is_plausible_token(token: str) -> bool:
    """Return whether the token is non-empty printable ASCII without any whitespace."""
    return bool(token) and token.isascii() and token.isprintable() and not any(
        char.isspace() for char in token
    )


def _token_selector() -> TextSelector:
    return TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD, autocomplete="off"))


def _temperature_selector() -> NumberSelector:
    return NumberSelector(NumberSelectorConfig(min=16, max=30, mode=NumberSelectorMode.BOX))


def _interval_selector() -> NumberSelector:
    return NumberSelector(
        NumberSelectorConfig(
            min=MIN_INTERVAL,
            max=MAX_INTERVAL,
            step=1,
            mode=NumberSelectorMode.BOX,
            unit_of_measurement="s",
        )
    )


class NatureRemoOptionsFlow(OptionsFlow):
    """Polling options for appliances (incl. ECHONET Lite) and the Remo sensors.

    Everything is asked on a single screen. The sensor interval is kept (and
    simply unused) while the Remo sensors are disabled.
    """

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Intervals and the two on/off switches."""
        current = get_options(self.config_entry)
        if user_input is not None:
            return self.async_create_entry(
                data={
                    CONF_APPLIANCES_INTERVAL: int(user_input[CONF_APPLIANCES_INTERVAL]),
                    CONF_SENSORS_ENABLED: user_input[CONF_SENSORS_ENABLED],
                    CONF_SENSORS_INTERVAL: int(user_input[CONF_SENSORS_INTERVAL]),
                    CONF_ECHONET_ENABLED: user_input[CONF_ECHONET_ENABLED],
                }
            )

        return self.async_show_form(
            step_id="init",
            data_schema=probatio.Schema(
                {
                    probatio.Required(
                        CONF_APPLIANCES_INTERVAL, default=current.appliances_interval
                    ): _interval_selector(),
                    probatio.Required(
                        CONF_ECHONET_ENABLED, default=current.echonet_enabled
                    ): BooleanSelector(),
                    probatio.Required(
                        CONF_SENSORS_ENABLED, default=current.sensors_enabled
                    ): BooleanSelector(),
                    probatio.Required(
                        CONF_SENSORS_INTERVAL, default=current.sensors_interval
                    ): _interval_selector(),
                }
            ),
        )
