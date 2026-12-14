# Copyright 2026 Michael Hacker
# SPDX-License-Identifier: Apache-2.0
"""Diagnostics for the Netz OÖ eService integration."""

from __future__ import annotations

from typing import TYPE_CHECKING
from typing import Any

from homeassistant.components.diagnostics import async_redact_data

from .const import DIAGNOSTICS_METER_POINT_FIELDS
from .const import TO_REDACT

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

    from .coordinator import NetzOOEeServiceConfigEntry
    from .coordinator import NetzOOEeServiceDataUpdateCoordinator


def _meter_point(pod: dict[str, Any], /) -> dict[str, Any]:
    """Return the listed values of a meter point of the portal and the names of all its fields.

    Skipped meter points are not processed by the coordinator, so every field can be missing.
    """
    return {field: pod[field] for field in DIAGNOSTICS_METER_POINT_FIELDS if field in pod} | {
        "fields": sorted(pod),
        "contracts": [
            {
                "fields": sorted(contract),
                "referenceNumbers": [
                    reading.get("referenceNumber")
                    for reading in (contract.get("lastReadingsResult") or {}).get("values") or []
                ],
            }
            for contract in pod.get("contracts") or []
        ],
    }


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant,  # noqa: ARG001
    entry: NetzOOEeServiceConfigEntry,
) -> dict[str, Any]:
    """Return the diagnostics of a config entry."""
    coordinator: NetzOOEeServiceDataUpdateCoordinator = entry.runtime_data

    return {
        "entry": async_redact_data(entry.as_dict(), TO_REDACT),
        # The device identifiers contain the meter point number, so the devices are listed without them.
        "devices": async_redact_data(list(coordinator.data.values()), TO_REDACT),
        # All electricity meter points as returned by the portal, also those without a device.
        "meter_points": async_redact_data([_meter_point(pod) for pod in coordinator.pods], TO_REDACT),
    }
