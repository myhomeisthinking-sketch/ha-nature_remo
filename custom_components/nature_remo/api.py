"""Nature Remo cloud API client."""

import asyncio
import logging
import math
import time
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from aiohttp import ClientError, ClientResponseError, ClientSession, ClientTimeout
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers.update_coordinator import UpdateFailed

from .const import RESOURCE

_LOGGER = logging.getLogger(__name__)

# A request that hangs must not hold a poll (or a command) for the session's
# default of several minutes.
_REQUEST_TIMEOUT = ClientTimeout(total=30)
_GET_ATTEMPTS = 3
_GET_RETRY_DELAYS = (0.5, 1.0)
# After an HTTP 429 no request of any kind is sent until the time the API
# reports in X-Rate-Limit-Reset. These apply when that header is missing or
# unusable (the default pause) and bound it (the maximum pause), in seconds.
_RATE_LIMIT_DEFAULT_PAUSE = 300.0
_RATE_LIMIT_MAX_PAUSE = 3600.0
_RATE_LIMIT_RESET_HEADER = "X-Rate-Limit-Reset"


@dataclass
class RateLimitPause:
    """Rate-limit pause shared by every client that uses the same access token.

    A failed setup is retried by Home Assistant with a brand-new client each
    time; keeping the pause outside the client stops those retries from
    sending requests (and hitting HTTP 429 again) while the pause is running.
    """

    until: float = 0.0  # time.monotonic() until which requests are held back


class NatureRemoAPI:
    """Nature Remo API client"""

    def __init__(
        self,
        access_token: str,
        session: ClientSession,
        pause: RateLimitPause | None = None,
    ) -> None:
        """Init API client"""
        self._access_token = access_token
        self._session = session
        self._pause = pause or RateLimitPause()

    async def get_appliances(self) -> dict[str, dict[str, Any]]:
        """Get the appliance list (/1/appliances)."""
        return {"appliances": await self._get_by_id("/appliances")}

    async def get_devices(self) -> dict[str, dict[str, Any]]:
        """Get the device list with sensor events (/1/devices)."""
        return {"devices": await self._get_by_id("/devices")}

    async def _get_by_id(self, path: str) -> dict[str, dict[str, Any]]:
        _LOGGER.debug("Trying to fetch %s from API.", path)
        try:
            response = await self._request_json("GET", path)
        except ConfigEntryAuthFailed:
            raise
        except HomeAssistantError as err:
            raise UpdateFailed(f"Error communicating with Nature Remo API: {err}") from err
        # An unexpected body (an error object, a non-list) is a failed poll,
        # not a crash further down in the entities.
        if not isinstance(response, list) or not all(
            isinstance(item, dict) and isinstance(item.get("id"), str) for item in response
        ):
            raise UpdateFailed(f"Unexpected response from Nature Remo API for {path}")
        return {item["id"]: item for item in response}

    async def post(self, path: str, data: dict[str, Any]) -> Any:
        """Post any request."""
        _LOGGER.debug("Trying to request post:%s, data:%s", path, data)
        return await self._request_json("POST", path, data=data)

    async def _request_json(self, method: str, path: str, **kwargs: Any) -> Any:
        """Request JSON from the Nature Remo API.

        GET polls are retried on a dropped connection or HTTP 5xx. POST is not
        retried: an air-conditioner command may already have been accepted when
        the response is lost.

        HTTP 429 (rate limit) is never retried. It pauses every request, GET and
        POST alike, until the reset time the API reports (X-Rate-Limit-Reset,
        a UNIX timestamp); during the pause nothing is sent and the call fails
        at once.
        """
        remaining = self._pause.until - time.monotonic()
        if remaining > 0:
            raise HomeAssistantError(
                f"Nature Remo API rate limit reached; requests are paused for {remaining:.0f} more seconds"
            )
        headers = {"Authorization": f"Bearer {self._access_token}"}
        attempts = _GET_ATTEMPTS if method == "GET" else 1
        for attempt in range(attempts):
            try:
                async with self._session.request(
                    method,
                    f"{RESOURCE}{path}",
                    headers=headers,
                    timeout=_REQUEST_TIMEOUT,
                    # The API never redirects; following one would carry the token along.
                    allow_redirects=False,
                    **kwargs,
                ) as response:
                    response.raise_for_status()
                    return await response.json()
            except (ClientError, TimeoutError, ValueError) as err:
                if isinstance(err, ClientResponseError) and err.status == 401:
                    raise ConfigEntryAuthFailed("Nature Remo rejected the access token") from err
                if isinstance(err, ClientResponseError) and err.status == 429:
                    pause = _rate_limit_pause(err.headers)
                    self._pause.until = time.monotonic() + pause
                    _LOGGER.warning(
                        "Nature Remo API rate limit reached (HTTP 429); "
                        "pausing all requests for %.0f seconds",
                        pause,
                    )
                    raise HomeAssistantError(
                        f"{method} {path} failed: rate limit reached, "
                        f"requests paused for {pause:.0f} seconds"
                    ) from err
                if attempt + 1 >= attempts or not _retryable_get_error(err):
                    raise HomeAssistantError(
                        f"{method} {path} failed: {str(err) or type(err).__name__}"
                    ) from err
                delay = _GET_RETRY_DELAYS[attempt]
                _LOGGER.debug(
                    "Retrying Nature Remo %s %s in %ss after %s",
                    method,
                    path,
                    delay,
                    err,
                )
                await asyncio.sleep(delay)
        raise HomeAssistantError(f"{method} {path} failed")


def _rate_limit_pause(headers: Mapping[str, str] | None) -> float:
    """Seconds to pause after a 429, from the API's X-Rate-Limit-Reset header.

    The header is the UNIX time at which the limit resets. A missing, invalid
    or already-past value falls back to the default pause, and the result is
    capped so a bad value cannot stall the integration for long.
    """
    try:
        reset = float(headers[_RATE_LIMIT_RESET_HEADER])  # type: ignore[index]
    except KeyError, TypeError, ValueError:
        return _RATE_LIMIT_DEFAULT_PAUSE
    remaining = reset - time.time()
    if not math.isfinite(remaining) or remaining <= 0:
        return _RATE_LIMIT_DEFAULT_PAUSE
    # One extra second so the first request lands after the reset.
    return min(remaining + 1.0, _RATE_LIMIT_MAX_PAUSE)


def _retryable_get_error(err: ClientError | TimeoutError | ValueError) -> bool:
    """Return true when a GET failure is worth another attempt.

    Dropped connections and timeouts are; an HTTP status below 500 and a body
    that is not valid JSON (ValueError) are not.
    """
    if isinstance(err, ClientResponseError):
        return err.status >= 500
    return not isinstance(err, ValueError)
