# Copyright 2026 Michael Hacker
# SPDX-License-Identifier: Apache-2.0

"""Test data for `test_coordinator.py`."""

from datetime import datetime
from typing import Any
from typing import Final
from zoneinfo import ZoneInfo

from custom_components.netzooe_eservice.const import CONF_FREQUENT_UPDATES
from tests.const import SEVEN_ENERGY
from tests.const import ProfileRequestKey

VIENNA: Final[ZoneInfo] = ZoneInfo("Europe/Vienna")

STATUS_ENTITY_ID: Final[str] = "sensor.netzooe_eservice_at0000000000000000000000011111111_cc100087_status"
ENERGY_COMMUNITY_EXPORT_ENTITY_ID: Final[str] = (
    "sensor.netzooe_eservice_at0000000000000000000000011111111_cc100087_energy_community_export_l3"
)
OTHER_ENERGY_COMMUNITY_EXPORT_ENTITY_ID: Final[str] = (
    "sensor.netzooe_eservice_at0000000000000000000000011111111_rc103550_energy_community_export_l3"
)
TOTAL_EXPORT_ENTITY_ID: Final[str] = (
    "sensor.netzooe_eservice_at0000000000000000000000011111111_energy_community_export_l3"
)
SUPPLIER_ENTITY_ID: Final[str] = "sensor.netzooe_eservice_at0000000000000000000000011111112_supplier"
PROFILE_DATA_AVAILABLE_TO_ENTITY_ID: Final[str] = (
    "sensor.netzooe_eservice_at0000000000000000000000011111111_profile_data_available_to"
)
HOUSEHOLD_METER_POINT: Final[str] = "AT0000000000000000000000011111112"
INACTIVE_METER_POINT: Final[str] = "AT0000000000000000000000011111113"

FREQUENT_UPDATES_ENABLED: Final[dict[str, Any]] = {CONF_FREQUENT_UPDATES: True}
FREQUENT_UPDATES_DISABLED: Final[dict[str, Any]] = {CONF_FREQUENT_UPDATES: False}

# Start of the tests with several full updates, so that they all run on the day of `tests.const.NOW`.
MORNING: Final[datetime] = datetime(2026, 6, 28, 9, 0, tzinfo=VIENNA)
# One hour before DST ends at 03:00.
DST_END: Final[datetime] = datetime(2026, 10, 25, 1, 0, tzinfo=VIENNA)

LAST_MONTH_ENTITY_ID: Final[str] = "sensor.netzooe_eservice_at0000000000000000000000011111111_cc100087_last_month_{}"


def _profile(date_from: str, date_to: str, generation: float, over_coverage: float) -> list[dict[str, Any]]:
    """Return the export profile of 7Energy at the first meter point for a time range."""
    return [
        {
            "meterPointAdministrationNumber": "AT0000000000000000000000011111111",
            "from": f"{date_from}T00:00:00",
            "to": f"{date_to}T23:59:59",
            "type": profile_type,
            "energyDirection": "GENERATION",
            "sum": {"value": value, "unit": "KWH"},
        }
        for profile_type, value in (
            ("ENERGY_COMMUNITY_GENERATION_PER_CONTRIBUTION_FACTOR", generation),
            ("ENERGY_COMMUNITY_OVER_COVERAGE_PER_CONTRIBUTION_FACTOR", over_coverage),
        )
    ]


# On 2026-07-05 the cutoff is 2026-06-19, so the L1/L2 profile of June ends there and the complete one does not.
LAST_MONTH_CUTOFF_NOW: Final[datetime] = datetime(2026, 7, 5, 12, 0, tzinfo=VIENNA)
LAST_MONTH_PROFILE_RESPONSES: Final[dict[ProfileRequestKey, list[dict[str, Any]]]] = {
    ("001", SEVEN_ENERGY, "2026-06-01", "2026-06-19"): _profile("2026-06-01", "2026-06-19", 300.0, 200.0),
    ("001", SEVEN_ENERGY, "2026-06-01", "2026-06-28"): _profile("2026-06-01", "2026-06-28", 450.0, 280.0),
}

# Profiles of the household meter point that are only requested without the data of inactive contract accounts,
# they start with the active contract on 2026-06-17.
# Statistics of the first meter point: the daily values of the last 30 days and the quarter-hour values of the first
# 10 days, the requests are shared by all meter points.
STATISTICS_PROFILE_KEYS: Final[list[ProfileRequestKey]] = [
    ("001", "", "2026-05-29", "2026-06-27"),
    *(("001", "", f"2026-05-{day}", f"2026-05-{day}") for day in range(29, 32)),
    *(("001", "", f"2026-06-{day:02d}", f"2026-06-{day:02d}") for day in range(1, 8)),
]
# The statistics request the same time range as the L1 sensors of the inactive household meter point.
REPEATED_PROFILE_KEYS: Final[list[ProfileRequestKey]] = [
    ("005", "", "2026-05-16", "2026-06-10"),
    ("005", SEVEN_ENERGY, "2026-05-16", "2026-06-10"),
]
ACTIVE_CONTRACT_PROFILE_KEYS: Final[set[ProfileRequestKey]] = {
    ("002", "", "2026-06-17", "2026-06-27"),
    ("002", SEVEN_ENERGY, "2026-06-17", "2026-06-28"),
    ("002", "AT00300000000RC103550000000985681", "2026-06-17", "2026-06-28"),
    # The statistics of the energy communities end yesterday.
    ("002", SEVEN_ENERGY, "2026-06-17", "2026-06-27"),
    ("002", "AT00300000000RC103550000000985681", "2026-06-17", "2026-06-27"),
}
