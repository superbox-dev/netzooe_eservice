# Copyright 2026 Michael Hacker
# SPDX-License-Identifier: Apache-2.0

"""Test data for `test_statistics.py`."""

from __future__ import annotations

from datetime import date
from datetime import datetime
from typing import TYPE_CHECKING
from typing import Final
from zoneinfo import ZoneInfo

from tests.const import SECOND_ENERGY_COMMUNITY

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
# Days whose quarter-hour values the first full update loads for all statistics of a meter point, the newest days
# first. The meter points have the last day from the last day profile.
FIRST_UPDATE_HOURLY_DAYS: Final[list[date]] = [date(2026, 6, 26), date(2026, 6, 27)]
# Days of the export whose quarter-hour values the second full update loads.
SECOND_UPDATE_HOURLY_DAYS: Final[list[date]] = [date(2026, 6, 24), date(2026, 6, 25)]
# Without data from before the current contract, the import starts with the contract on 2026-06-17.
CONTRACT_START: Final[datetime] = datetime(2026, 6, 17, tzinfo=VIENNA)

# Daily profile of the export window, the value of 2026-05-30 is changed after the first update.
EXPORT_WINDOW_KEY: Final[ProfileRequestKey] = ("001", "", "2026-05-29", "2026-06-27")
IMPORT_WINDOW_KEY: Final[ProfileRequestKey] = ("002", "", "2026-05-29", "2026-06-27")
CHANGED_DAY: Final[date] = date(2026, 6, 26)
CHANGED_DAY_KEY: Final[ProfileRequestKey] = ("001", "", "2026-06-26", "2026-06-26")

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
ENERGY_COMMUNITY_HOURLY_DAYS: Final[list[date]] = [date(2026, 6, 25), date(2026, 6, 26), date(2026, 6, 27)]
# Last day of the statistics while the energy community share of the last day of the portal is not complete.
LAST_COMPLETE_DAY: Final[date] = date(2026, 6, 26)
# Names of the devices of the energy community 7Energy, the names of their statistics start with them.
SEVEN_EXPORT_DEVICE_NAME: Final[str] = (
    "Photovoltaik: 7Energy - Bürgerenergiegemeinschaft für erneuerbaren Strom (11111111)"
)
SEVEN_IMPORT_DEVICE_NAME: Final[str] = "Haushalt: 7Energy - Bürgerenergiegemeinschaft für erneuerbaren Strom (11111112)"
# With the history, the first full update adds the daily values of the 30 days before the last 30 days, the second
# full update those of the 30 days before them.
HISTORY_START: Final[datetime] = datetime(2026, 4, 29, tzinfo=VIENNA)
SECOND_HISTORY_START: Final[datetime] = datetime(2026, 3, 30, tzinfo=VIENNA)
# The third full update adds the 30 days before them.
THIRD_HISTORY_START: Final[datetime] = datetime(2026, 2, 28, tzinfo=VIENNA)
# Seconds the recorder is blocked, so two full updates run before it writes the statistics of the first one.
RECORDER_BLOCK_SECONDS: Final[float] = 2.0
# Entity of another integration whose state is in the queue of the recorder during the start.
QUEUED_ENTITY_ID: Final[str] = "switch.other_integration"
EXPORT_HISTORY_KEY: Final[ProfileRequestKey] = ("001", "", "2026-04-29", "2026-05-28")
IMPORT_HISTORY_KEY: Final[ProfileRequestKey] = ("002", "", "2026-04-29", "2026-05-28")
SECOND_EXPORT_HISTORY_KEY: Final[ProfileRequestKey] = ("001", "", "2026-03-30", "2026-04-28")
SECOND_IMPORT_HISTORY_KEY: Final[ProfileRequestKey] = ("002", "", "2026-03-30", "2026-04-28")
# The photovoltaics meter point and its share of 7Energy miss the value of 2026-05-01 in the first added days.
EXPORT_HISTORY_DAYS: Final[int] = 2 * 30 - 1
IMPORT_HISTORY_DAYS: Final[int] = 2 * 30
# Row of the supplier statistic before the added days, its days before it are only added after those of the meter point
# and the shares.
SUPPLIER_ROW_BEFORE: Final[datetime] = datetime(2026, 4, 1, tzinfo=VIENNA)
SECOND_EXPORT_WINDOW_KEY: Final[ProfileRequestKey] = ("001", SECOND_ENERGY_COMMUNITY, "2026-05-29", "2026-06-27")
SECOND_IMPORT_WINDOW_KEY: Final[ProfileRequestKey] = ("002", SECOND_ENERGY_COMMUNITY, "2026-05-29", "2026-06-27")
# Older days whose quarter-hour values the second full update loads when the last 30 days have hourly values: the
# newest days first, each day of all statistics of a meter point together, 10 requests.
HISTORY_HOURLY_DAYS: Final[list[date]] = [date(2026, 5, 27), date(2026, 5, 28)]
# The quarter-hour requests of the added days of the export, answered without values.
NO_QUARTER_HOURS_KEYS: Final[list[ProfileRequestKey]] = [
    ("001", "", "2026-05-27", "2026-05-27"),
    ("001", "", "2026-05-28", "2026-05-28"),
]
# The household meter point only gets the meter point of 2026-05-27, so its supplier keeps the daily value.
HISTORY_HOURLY_SUPPLIER_IMPORT_DAYS: Final[list[date]] = [date(2026, 5, 28)]
