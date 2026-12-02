"""CPU temperature reading with an optional Supervisor API fallback."""

from __future__ import annotations

import json
import logging
import urllib.request
from pathlib import Path

_LOGGER = logging.getLogger(__name__)

DEFAULT_TEMPERATURE_PATH = "/sys/class/thermal/thermal_zone0/temp"
SUPERVISOR_STATE_URL = "http://supervisor/core/api/states/{entity_id}"


def read_cpu_temperature(
    path: str = DEFAULT_TEMPERATURE_PATH,
    *,
    fallback_entity: str | None = None,
    supervisor_token: str | None = None,
    timeout: float = 2.0,
) -> float | None:
    """Return the CPU temperature in degrees Celsius, or None.

    The primary source is the Raspberry Pi thermal zone.  If that file is not
    available, and the caller supplied a Supervisor token, the last resort is
    the Home Assistant state of the configured entity.
    """
    try:
        raw = Path(path).read_text(encoding="utf-8").strip()
        return round(float(raw) / 1000.0, 1)
    except (OSError, ValueError) as err:
        _LOGGER.debug("Could not read CPU temperature from %s: %s", path, err)

    if not fallback_entity or not supervisor_token:
        return None

    request = urllib.request.Request(
        SUPERVISOR_STATE_URL.format(entity_id=fallback_entity),
        headers={"Authorization": f"Bearer {supervisor_token}"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310
            data = json.load(response)
        state = data.get("state")
        if state in (None, "unknown", "unavailable"):
            return None
        return round(float(state), 1)
    except (OSError, ValueError, TypeError) as err:
        _LOGGER.debug("Supervisor temperature fallback failed: %s", err)
        return None
