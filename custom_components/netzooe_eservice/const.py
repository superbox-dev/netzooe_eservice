# Copyright 2026 Michael Hacker
# SPDX-License-Identifier: Apache-2.0
"""Constants for the Netz OÖ eService integration."""

from __future__ import annotations

import re
from datetime import timedelta
from enum import Enum
from typing import Final

from homeassistant.const import CONF_PASSWORD
from homeassistant.const import CONF_USERNAME
from homeassistant.const import Platform
from netzooe_eservice_api.constants import ConsentStatus
from netzooe_eservice_api.constants import ProfileType
from netzooe_eservice_api.constants import SnapStatus
from netzooe_eservice_api.constants import SynthProfile

CONFIG_ENTRY_VERSION: Final[int] = 1
CONF_FREQUENT_UPDATES: Final[str] = "frequent_updates"
CONF_INCLUDE_INACTIVE_CONTRACT_ACCOUNT_DATA: Final[str] = "include_inactive_contract_account_data"
CONF_SHOW_REVOKED_ENERGY_COMMUNITIES: Final[str] = "show_revoked_energy_communities"
CONF_SHOW_INACTIVE_METER_POINTS: Final[str] = "show_inactive_meter_points"
CONF_STATISTICS_COMPLETE_DAYS_ONLY: Final[str] = "statistics_complete_days_only"
DEFAULT_FREQUENT_UPDATES: Final[bool] = False
DEFAULT_INCLUDE_INACTIVE_CONTRACT_ACCOUNT_DATA: Final[bool] = True
DEFAULT_SHOW_REVOKED_ENERGY_COMMUNITIES: Final[bool] = False
DEFAULT_SHOW_INACTIVE_METER_POINTS: Final[bool] = False
DEFAULT_STATISTICS_COMPLETE_DAYS_ONLY: Final[bool] = True
DOMAIN: Final[str] = "netzooe_eservice"
MANUFACTURER: Final[str] = "Netz OÖ"
NAME: Final[str] = "eService"
SCAN_INTERVAL: Final[timedelta] = timedelta(minutes=15)
SCAN_INTERVAL_FULL: Final[timedelta] = timedelta(hours=3)

# The portal provides the L1/L2 profile data of the energy communities with a delay of about 16 days.
PROFILE_DATA_DELAY: Final[timedelta] = timedelta(days=16)
# Maximum number of consumption profile requests that are sent to the portal at the same time.
MAX_PARALLEL_REQUESTS: Final[int] = 4
# Converts the energy of a quarter of an hour in kWh to the average power in kW.
QUARTER_HOURS_PER_HOUR: Final[int] = 4
# Decimal places of the numbers in the extra state attributes.
ATTRIBUTE_PRECISION: Final[int] = 2
# Days up to the last day with profile data whose statistics are rewritten on every full update.
STATISTICS_DAYS: Final[int] = 30
# Maximum number of quarter-hour profile requests of single days for the statistics per full update, also for the
# older days. The portal only returns quarter-hour values for a single day, a longer time range gets daily values.
MAX_STATISTICS_REQUESTS: Final[int] = 100
# Days of the statistics rows that are read from the recorder at once to find the days of the history.
STATISTICS_HISTORY_PAGE_DAYS: Final[int] = 90
# Maximum difference in kWh between the statistics of a day and the daily value of the portal.
STATISTICS_TOLERANCE: Final[float] = 0.001


class DeviceType(Enum):
    """All device types."""

    ENERGY_COMMUNITY_IMPORT = "ENERGY_COMMUNITY_IMPORT"
    ENERGY_COMMUNITY_EXPORT = "ENERGY_COMMUNITY_EXPORT"
    HOUSEHOLD = "HOUSEHOLD"
    PHOTOVOLTAICS = "PHOTOVOLTAICS"


PLATFORMS: Final[list[Platform]] = [
    Platform.SENSOR,
]

# Sections of the options form with their options and defaults, in the order of the form. The options are stored
# without their sections.
OPTION_SECTIONS: Final[dict[str, dict[str, bool]]] = {
    "devices": {
        CONF_SHOW_REVOKED_ENERGY_COMMUNITIES: DEFAULT_SHOW_REVOKED_ENERGY_COMMUNITIES,
        CONF_INCLUDE_INACTIVE_CONTRACT_ACCOUNT_DATA: DEFAULT_INCLUDE_INACTIVE_CONTRACT_ACCOUNT_DATA,
        CONF_SHOW_INACTIVE_METER_POINTS: DEFAULT_SHOW_INACTIVE_METER_POINTS,
    },
    "updates": {
        CONF_FREQUENT_UPDATES: DEFAULT_FREQUENT_UPDATES,
    },
    "statistics": {
        CONF_STATISTICS_COMPLETE_DAYS_ONLY: DEFAULT_STATISTICS_COMPLETE_DAYS_ONLY,
    },
}
DESCRIPTION_PLACEHOLDERS: Final[dict[str, str]] = {
    "name": f"{MANUFACTURER} {NAME}",
}

# Device type of a meter point by its synthetic load profile.
METER_POINT_DEVICE_TYPES: Final[dict[str, str]] = {
    SynthProfile.HOUSEHOLD.value: DeviceType.HOUSEHOLD.value,
    SynthProfile.PHOTOVOLTAICS.value: DeviceType.PHOTOVOLTAICS.value,
}
# Direction of the energy of a meter point in the ID of its statistics.
STATISTICS_DIRECTIONS: Final[dict[str, str]] = {
    DeviceType.HOUSEHOLD.value: "import",
    DeviceType.PHOTOVOLTAICS.value: "export",
}
# Profile type whose values are added and profile type whose values are subtracted, if any.
type ProfileTypes = tuple[ProfileType, ProfileType | None]
# Profile types of the energy of the energy community and of the supplier by the direction of the meter point.
ENERGY_COMMUNITY_PROFILE_TYPES: Final[dict[str, dict[str, ProfileTypes]]] = {
    "import": {
        "energy_community": (ProfileType.ENERGY_COMMUNITY_OWN_COVERAGE, None),
        "supplier": (
            ProfileType.ENERGY_COMMUNITY_CONSUMPTION_PER_CONTRIBUTION_FACTOR,
            ProfileType.ENERGY_COMMUNITY_OWN_COVERAGE,
        ),
    },
    "export": {
        "energy_community": (
            ProfileType.ENERGY_COMMUNITY_GENERATION_PER_CONTRIBUTION_FACTOR,
            ProfileType.ENERGY_COMMUNITY_OVER_COVERAGE_PER_CONTRIBUTION_FACTOR,
        ),
        "supplier": (ProfileType.ENERGY_COMMUNITY_OVER_COVERAGE_PER_CONTRIBUTION_FACTOR, None),
    },
}
# Device type of an energy community by the device type of its meter point.
ENERGY_COMMUNITY_DEVICE_TYPES: Final[dict[str, str]] = {
    DeviceType.HOUSEHOLD.value: DeviceType.ENERGY_COMMUNITY_IMPORT.value,
    DeviceType.PHOTOVOLTAICS.value: DeviceType.ENERGY_COMMUNITY_EXPORT.value,
}
METER_READING_REFERENCE_NUMBERS: Final[set[str]] = {"1.8.1", "2.8.1"}
PEAK_POWER_REFERENCE_NUMBERS: Final[set[str]] = {"1.6.0", "2.6.0"}
ENERGY_COMMUNITY_ID_SERVICE_PROVIDER: Final[slice] = slice(13, 21)

TO_REDACT: Final[set[str]] = {
    CONF_PASSWORD,
    CONF_USERNAME,
    "businessPartnerNumber",
    "contractAccountNumber",
    "deviceId",
    "deviceName",
    "energyCommunityId",
    "energyCommunityName",
    "equipmentnumber",
    "meterNumber",
    "meternumber",
    "meterPointAdministrationNumber",
    "pod",
    "registernumber",
    "title",
    "unique_id",
}

# Fields of a meter point of the portal whose values are in the diagnostics. The other fields can contain customer data,
# e.g. `description` the name of a company, so only their names are included.
DIAGNOSTICS_METER_POINT_FIELDS: Final[tuple[str, ...]] = (
    "active",
    "availableProfileTypes",
    "availableTimeRange",
    "generation",
    "loadProfileActive",
    "scaleType",
    "synthProfile",
)

# Matches IDs like "AT0031000000000000000000000012345" and captures the number without leading zeros, e.g. "12345".
SHORT_DEVICE_ID_PATTERN: Final[re.Pattern[str]] = re.compile(r"^[A-Z]{2}\d{4}0*([1-9][0-9]*)$")

STATUS_OPTIONS: Final[list[str]] = [status.value.lower() for status in ConsentStatus]
SNAP_STATUS_OPTIONS: Final[list[str]] = [status.value.lower() for status in SnapStatus]
