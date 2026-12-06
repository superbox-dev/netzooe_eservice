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
from tests.const import WSEG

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
# Days with quarter-hour values of the portal that the first full update loads, the requests of the other days of the
# last 30 days return no values. The meter points have the last day from the last day profile.
EXPORT_HOURLY_DAYS: Final[list[date]] = [date(2026, 6, day) for day in range(18, 28)]
IMPORT_HOURLY_DAYS: Final[list[date]] = [date(2026, 6, 20), *(date(2026, 6, day) for day in range(22, 28))]
# The export with the day before the last day without quarter-hour values.
EXPORT_HOURLY_DAYS_WITHOUT_QUARTER_HOURS_DAY: Final[list[date]] = [
    *(date(2026, 6, day) for day in range(18, 26)),
    date(2026, 6, 27),
]
LAST_DAY_START: Final[datetime] = datetime(2026, 6, 27, tzinfo=VIENNA)
# The quarter-hour request of the export of the day before the last day.
NO_QUARTER_HOURS_DAY_KEY: Final[ProfileRequestKey] = ("001", "", "2026-06-26", "2026-06-26")
# Without data from before the current contract, the daily values of the import start with the contract on 2026-06-17.
CONTRACT_WINDOW_KEY: Final[ProfileRequestKey] = ("002", "", "2026-06-17", "2026-06-27")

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
# Last day of the membership in the revoked energy community of the photovoltaics meter point.
REVOKED_DAY_KEY: Final[ProfileRequestKey] = ("001", WSEG, "2025-09-30", "2025-09-30")
GENERATION: Final[str] = "ENERGY_COMMUNITY_GENERATION_PER_CONTRIBUTION_FACTOR"
OVER_COVERAGE: Final[str] = "ENERGY_COMMUNITY_OVER_COVERAGE_PER_CONTRIBUTION_FACTOR"
OWN_COVERAGE: Final[str] = "ENERGY_COMMUNITY_OWN_COVERAGE"
# Days with quarter-hour values of the energy communities and so of the suppliers.
ENERGY_COMMUNITY_EXPORT_HOURLY_DAYS: Final[list[date]] = [date(2026, 6, day) for day in range(24, 28)]
ENERGY_COMMUNITY_IMPORT_HOURLY_DAYS: Final[list[date]] = [date(2026, 6, day) for day in range(22, 28)]
# Last day of the statistics while the energy community share of the last day of the portal is not complete.
LAST_COMPLETE_DAY: Final[date] = date(2026, 6, 26)
# Last day with profile data of the meter points.
LAST_DAY: Final[date] = date(2026, 6, 27)
# Names of the devices of the energy community 7Energy, the names of their statistics start with them.
SEVEN_EXPORT_DEVICE_NAME: Final[str] = (
    "Photovoltaik: 7Energy - Bürgerenergiegemeinschaft für erneuerbaren Strom (11111111)"
)
SEVEN_IMPORT_DEVICE_NAME: Final[str] = "Haushalt: 7Energy - Bürgerenergiegemeinschaft für erneuerbaren Strom (11111112)"
# With the history and hourly statistics of the last 30 days, the first full update adds the quarter-hour values of the
# newest days before them, each day of all statistics of a meter point together.
HISTORY_START: Final[datetime] = datetime(2026, 5, 27, tzinfo=VIENNA)
HISTORY_HOURLY_DAYS: Final[list[date]] = [date(2026, 5, 27), date(2026, 5, 28)]
EXPORT_HISTORY_KEYS: Final[list[ProfileRequestKey]] = [
    ("001", "", "2026-05-27", "2026-05-27"),
    ("001", "", "2026-05-28", "2026-05-28"),
]
IMPORT_HISTORY_KEYS: Final[list[ProfileRequestKey]] = [
    ("002", "", "2026-05-27", "2026-05-27"),
    ("002", "", "2026-05-28", "2026-05-28"),
]
# The quarter-hour requests of the export energy community 7Energy before the last 30 days.
SEVEN_EXPORT_HISTORY_KEYS: Final[list[ProfileRequestKey]] = [
    ("001", SEVEN_ENERGY, "2026-05-27", "2026-05-27"),
    ("001", SEVEN_ENERGY, "2026-05-28", "2026-05-28"),
]
# The quarter-hour requests of both export energy communities before the last 30 days.
SHARE_EXPORT_HISTORY_KEYS: Final[list[ProfileRequestKey]] = [
    *SEVEN_EXPORT_HISTORY_KEYS,
    ("001", SECOND_ENERGY_COMMUNITY, "2026-05-27", "2026-05-27"),
    ("001", SECOND_ENERGY_COMMUNITY, "2026-05-28", "2026-05-28"),
]
# The quarter-hour requests of the next full update, answered without values, so the history of every statistic ends.
ENDED_HISTORY_KEYS: Final[list[ProfileRequestKey]] = [
    *(
        (number, energy_community_id, day, day)
        for number in ("001", "002")
        for energy_community_id in ("", SEVEN_ENERGY, SECOND_ENERGY_COMMUNITY)
        for day in ("2026-05-25", "2026-05-26")
    ),
    ("002", SEVEN_ENERGY, "2026-05-27", "2026-05-27"),
    ("002", SECOND_ENERGY_COMMUNITY, "2026-05-27", "2026-05-27"),
]
# Rows of the 10 days before the last 30 days, so the history of the statistic is older than the one of the others.
OLDER_ROWS_START: Final[datetime] = datetime(2026, 5, 19, tzinfo=VIENNA)
OLDER_ROWS_DAYS: Final[int] = 10
# Day of the supplier after the history of the shares ended, the requests of the update do not load the shares on it.
SUPPLIER_AFTER_ENDED_SHARES_DAY: Final[date] = date(2026, 5, 26)
# Daily profiles of the last days of the membership in the revoked energy community, answered without values in the
# tests of the history of the others.
REVOKED_WINDOW_KEYS: Final[list[ProfileRequestKey]] = [
    ("001", WSEG, "2025-09-01", "2025-09-30"),
    ("002", WSEG, "2025-09-01", "2025-09-30"),
]
# The day before the first day of the import, its first request of the history.
IMPORT_OLDER_DAY_KEY: Final[ProfileRequestKey] = ("002", "", "2026-05-18", "2026-05-18")
# Rows of the export and of its supplier before the last 30 days, the supplier starts after the first of the last days
# of the membership in the revoked energy community.
EXPORT_ROWS_START: Final[datetime] = datetime(2025, 8, 1, tzinfo=VIENNA)
SUPPLIER_EXPORT_ROWS_START: Final[datetime] = datetime(2025, 9, 6, tzinfo=VIENNA)
REVOKED_LAST_DAYS_START: Final[datetime] = datetime(2025, 9, 1, tzinfo=VIENNA)
# Statistic of the revoked energy community of the photovoltaics meter point, its last day is loaded in the same update
# in which the supplier that starts the day after it gets the day.
REVOKED_EXPORT_STATISTIC_ID: Final[str] = (
    "netzooe_eservice:at0000000000000000000000011111111_rc100930_energy_community_export"
)
REVOKED_LAST_DAY_START: Final[datetime] = datetime(2025, 9, 30, tzinfo=VIENNA)
SUPPLIER_AFTER_REVOKED_START: Final[datetime] = datetime(2025, 10, 1, tzinfo=VIENNA)
# Seconds the recorder is blocked, so the next full update runs before it writes the statistics of the first one.
RECORDER_BLOCK_SECONDS: Final[float] = 2.0
# Seconds the recorder is blocked during the setup, longer than the setup takes also in parallel test runs.
SETUP_RECORDER_BLOCK_SECONDS: Final[float] = 10.0
# Entity of another integration whose state is in the queue of the recorder during the start.
QUEUED_ENTITY_ID: Final[str] = "switch.other_integration"
# Row of the supplier statistic before the added days, its days before it are only added after those of the meter point
# and the shares.
SUPPLIER_ROW_BEFORE: Final[datetime] = datetime(2026, 4, 1, tzinfo=VIENNA)
SECOND_EXPORT_WINDOW_KEY: Final[ProfileRequestKey] = ("001", SECOND_ENERGY_COMMUNITY, "2026-05-29", "2026-06-27")
SECOND_IMPORT_WINDOW_KEY: Final[ProfileRequestKey] = ("002", SECOND_ENERGY_COMMUNITY, "2026-05-29", "2026-06-27")
