# Copyright 2026 Michael Hacker
# SPDX-License-Identifier: Apache-2.0

"""Test data for `test_sensor.py`."""

from typing import Final

HOUSEHOLD_MPAN: Final[str] = "AT0000000000000000000000011111112"
SNAP_STATUS_ENTITY_ID: Final[str] = f"sensor.netzooe_eservice_{HOUSEHOLD_MPAN.lower()}_snap_status"
