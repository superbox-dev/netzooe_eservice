# Copyright 2026 Michael Hacker
# SPDX-License-Identifier: Apache-2.0

"""Test data for `test_sensor.py`."""

from typing import Final

HOUSEHOLD_MPAN: Final[str] = "AT0000000000000000000000011111112"
PHOTOVOLTAICS_MPAN: Final[str] = "AT0000000000000000000000011111111"
SNAP_STATUS_ENTITY_ID: Final[str] = f"sensor.netzooe_eservice_{HOUSEHOLD_MPAN.lower()}_snap_status"
PERMITTED_IMPORT_POWER_ENTITY_ID: Final[str] = (
    f"sensor.netzooe_eservice_{HOUSEHOLD_MPAN.lower()}_permitted_import_power"
)
PERMITTED_EXPORT_POWER_ENTITY_ID: Final[str] = (
    f"sensor.netzooe_eservice_{PHOTOVOLTAICS_MPAN.lower()}_permitted_export_power"
)
LAST_BILLING_PERIOD_ENTITY_ID: Final[str] = (
    f"sensor.netzooe_eservice_{HOUSEHOLD_MPAN.lower()}_last_billing_period_import"
)
MONTHLY_TREND_ENTITY_IDS: Final[list[str]] = [
    f"sensor.netzooe_eservice_{HOUSEHOLD_MPAN.lower()}_monthly_trend{suffix}" for suffix in ("", "_new", "_old")
]
YEARLY_TREND_ENTITY_IDS: Final[list[str]] = [
    f"sensor.netzooe_eservice_{HOUSEHOLD_MPAN.lower()}_yearly_trend{suffix}" for suffix in ("", "_new", "_old")
]
