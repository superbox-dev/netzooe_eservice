# Copyright 2026 Michael Hacker
# SPDX-License-Identifier: Apache-2.0

"""Test data for `test_statistics.py`."""

from __future__ import annotations

from datetime import date
from datetime import datetime
from typing import TYPE_CHECKING
from typing import Final
from zoneinfo import ZoneInfo

if TYPE_CHECKING:
    from tests.const import ProfileRequestKey

VIENNA: Final[ZoneInfo] = ZoneInfo("Europe/Vienna")

# Hours of a day without a change of the daylight saving time.
HOURS_PER_DAY: Final[int] = 24

EXPORT_STATISTIC_ID: Final[str] = "netzooe_eservice:at0000000000000000000000011111111_export"
IMPORT_STATISTIC_ID: Final[str] = "netzooe_eservice:at0000000000000000000000011111112_import"
SUPPLIER_EXPORT_STATISTIC_ID: Final[str] = "netzooe_eservice:at0000000000000000000000011111111_supplier_export"
SUPPLIER_IMPORT_STATISTIC_ID: Final[str] = "netzooe_eservice:at0000000000000000000000011111112_supplier_import"

# The last 30 days up to the last day with profile data (2026-06-27).
WINDOW_START: Final[datetime] = datetime(2026, 5, 29, tzinfo=VIENNA)
WINDOW_END: Final[datetime] = datetime(2026, 6, 28, tzinfo=VIENNA)
# Days of the export whose quarter-hour values the first full update loads, the newest from the last day profile.
FIRST_UPDATE_HOURLY_DAYS: Final[list[date]] = [
    *(date(2026, 5, day) for day in range(29, 32)),
    *(date(2026, 6, day) for day in range(1, 8)),
    date(2026, 6, 27),
]
# Days of the export whose quarter-hour values the second full update loads.
SECOND_UPDATE_HOURLY_DAYS: Final[list[date]] = [date(2026, 6, day) for day in range(8, 18)]
# Without data from before the current contract, the import starts with the contract on 2026-06-17.
CONTRACT_START: Final[datetime] = datetime(2026, 6, 17, tzinfo=VIENNA)

# Daily profile of the export window, the value of 2026-05-30 is changed after the first update.
EXPORT_WINDOW_KEY: Final[ProfileRequestKey] = ("001", "", "2026-05-29", "2026-06-27")
IMPORT_WINDOW_KEY: Final[ProfileRequestKey] = ("002", "", "2026-05-29", "2026-06-27")
CHANGED_DAY: Final[date] = date(2026, 5, 30)
CHANGED_DAY_KEY: Final[ProfileRequestKey] = ("001", "", "2026-05-30", "2026-05-30")

# Sum of the import statistics before the window, shortly before and long before it.
SUM_BEFORE: Final[float] = 100.0

HOUSEHOLD_MPAN: Final[str] = "AT0000000000000000000000011111112"
# Sensor whose new value shows that the sensors are updated although the statistics fail.
SNAP_STATUS_ENTITY_ID: Final[str] = "sensor.netzooe_eservice_at0000000000000000000000011111112_snap_status"

MPAN_1: Final[str] = "AT0000000000000000000000011111111"
SEVEN_ENERGY: Final[str] = "ATCC9999DYNAMCC100087000000000002"
# Daily profiles of the last 30 days of the energy community 7Energy of the photovoltaics and household meter point.
SEVEN_EXPORT_WINDOW_KEY: Final[ProfileRequestKey] = ("001", SEVEN_ENERGY, "2026-05-29", "2026-06-27")
SEVEN_IMPORT_WINDOW_KEY: Final[ProfileRequestKey] = ("002", SEVEN_ENERGY, "2026-05-29", "2026-06-27")
SEVEN_STATISTIC_ID: Final[str] = "netzooe_eservice:at0000000000000000000000011111111_cc100087_{}"
SEVEN_IMPORT_STATISTIC_ID: Final[str] = "netzooe_eservice:at0000000000000000000000011111112_cc100087_{}"
# Second active energy community of the photovoltaics and household meter point.
SECOND_ENERGY_COMMUNITY_CODE: Final[str] = "RC103550"
SECOND_EXPORT_STATISTIC_ID: Final[str] = (
    "netzooe_eservice:at0000000000000000000000011111111_rc103550_energy_community_export"
)
SECOND_IMPORT_STATISTIC_ID: Final[str] = (
    "netzooe_eservice:at0000000000000000000000011111112_rc103550_energy_community_import"
)
# Revoked energy community of the photovoltaics meter point.
REVOKED_STATISTIC_ID: Final[str] = "netzooe_eservice:at0000000000000000000000011111111_rc100930_energy_community_export"
GENERATION: Final[str] = "ENERGY_COMMUNITY_GENERATION_PER_CONTRIBUTION_FACTOR"
OVER_COVERAGE: Final[str] = "ENERGY_COMMUNITY_OVER_COVERAGE_PER_CONTRIBUTION_FACTOR"
OWN_COVERAGE: Final[str] = "ENERGY_COMMUNITY_OWN_COVERAGE"
# Days whose quarter-hour values of the energy community are loaded when the meter points have no profile data.
ENERGY_COMMUNITY_HOURLY_DAYS: Final[list[date]] = [
    *(date(2026, 5, day) for day in range(29, 32)),
    *(date(2026, 6, day) for day in range(1, 8)),
]
# Last day of the statistics while the energy community share of the last day of the portal is not complete.
LAST_COMPLETE_DAY: Final[datetime] = datetime(2026, 6, 26, tzinfo=VIENNA)
# Names of the devices of the energy community 7Energy, the names of their statistics start with them.
SEVEN_EXPORT_DEVICE_NAME: Final[str] = (
    "Photovoltaik: 7Energy - Bürgerenergiegemeinschaft für erneuerbaren Strom (11111111)"
)
SEVEN_IMPORT_DEVICE_NAME: Final[str] = "Haushalt: 7Energy - Bürgerenergiegemeinschaft für erneuerbaren Strom (11111112)"
