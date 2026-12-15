# Copyright 2026 Michael Hacker
# SPDX-License-Identifier: Apache-2.0
"""Tests for the statistics of the meter points for the energy dashboard."""

from __future__ import annotations

import copy
import json
from collections import Counter
from collections import defaultdict
from datetime import date
from datetime import datetime
from datetime import timedelta
from functools import partial
from http import HTTPStatus
from typing import TYPE_CHECKING
from typing import Any
from typing import Final

import pytest
from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.history import get_significant_states
from homeassistant.components.recorder.models import StatisticData
from homeassistant.components.recorder.models import StatisticMeanType
from homeassistant.components.recorder.models import StatisticMetaData
from homeassistant.components.recorder.statistics import async_add_external_statistics
from homeassistant.components.recorder.statistics import get_metadata
from homeassistant.components.recorder.statistics import statistics_during_period
from homeassistant.config_entries import SOURCE_REAUTH
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import UnitOfEnergy
from homeassistant.util import dt as dt_util
from pytest_homeassistant.components.recorder.common import async_block_recorder
from pytest_homeassistant.components.recorder.common import async_wait_recording_done
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMockResponse

from custom_components.netzooe_eservice.const import CONF_INCLUDE_INACTIVE_CONTRACT_ACCOUNT_DATA
from custom_components.netzooe_eservice.const import CONF_SHOW_REVOKED_ENERGY_COMMUNITIES
from custom_components.netzooe_eservice.const import CONF_STATISTICS_COMPLETE_DAYS_ONLY
from custom_components.netzooe_eservice.const import DOMAIN
from tests import measured_pod_detail
from tests import next_update
from tests import setup_integration
from tests.conftest import profile_request_key
from tests.conftest import profile_request_keys
from tests.const import NOW
from tests.const import PROFILE_URL
from tests.const import SECOND_UPDATE_STATISTICS_PROFILE_KEYS
from tests.test_statistics_data import CHANGED_DAY
from tests.test_statistics_data import CHANGED_DAY_KEY
from tests.test_statistics_data import CONTRACT_WINDOW_KEY
from tests.test_statistics_data import ENDED_HISTORY_KEYS
from tests.test_statistics_data import ENERGY_COMMUNITY_EXPORT_HOURLY_DAYS
from tests.test_statistics_data import ENERGY_COMMUNITY_IMPORT_HOURLY_DAYS
from tests.test_statistics_data import EXPORT_HISTORY_KEYS
from tests.test_statistics_data import EXPORT_HOURLY_DAYS
from tests.test_statistics_data import EXPORT_HOURLY_DAYS_WITHOUT_QUARTER_HOURS_DAY
from tests.test_statistics_data import EXPORT_ROWS_START
from tests.test_statistics_data import EXPORT_STATISTIC_ID
from tests.test_statistics_data import EXPORT_WINDOW_KEY
from tests.test_statistics_data import GENERATION
from tests.test_statistics_data import HISTORY_HOURLY_DAYS
from tests.test_statistics_data import HISTORY_START
from tests.test_statistics_data import HOURS_PER_DAY
from tests.test_statistics_data import HOUSEHOLD_MPAN
from tests.test_statistics_data import IMPORT_HISTORY_KEYS
from tests.test_statistics_data import IMPORT_HOURLY_DAYS
from tests.test_statistics_data import IMPORT_OLDER_DAY_KEY
from tests.test_statistics_data import IMPORT_STATISTIC_ID
from tests.test_statistics_data import IMPORT_WINDOW_KEY
from tests.test_statistics_data import LAST_COMPLETE_DAY
from tests.test_statistics_data import LAST_DAY
from tests.test_statistics_data import LAST_DAY_START
from tests.test_statistics_data import MPAN_1
from tests.test_statistics_data import NO_QUARTER_HOURS_DAY_KEY
from tests.test_statistics_data import OLDER_ROWS_DAYS
from tests.test_statistics_data import OLDER_ROWS_START
from tests.test_statistics_data import OVER_COVERAGE
from tests.test_statistics_data import OWN_COVERAGE
from tests.test_statistics_data import QUEUED_ENTITY_ID
from tests.test_statistics_data import RECORDER_BLOCK_SECONDS
from tests.test_statistics_data import REVOKED_DAY_KEY
from tests.test_statistics_data import REVOKED_EXPORT_STATISTIC_ID
from tests.test_statistics_data import REVOKED_LAST_DAY_START
from tests.test_statistics_data import REVOKED_LAST_DAYS_START
from tests.test_statistics_data import REVOKED_WINDOW_KEYS
from tests.test_statistics_data import SECOND_EXPORT_STATISTIC_ID
from tests.test_statistics_data import SECOND_EXPORT_WINDOW_KEY
from tests.test_statistics_data import SECOND_IMPORT_STATISTIC_ID
from tests.test_statistics_data import SECOND_IMPORT_WINDOW_KEY
from tests.test_statistics_data import SETUP_RECORDER_BLOCK_SECONDS
from tests.test_statistics_data import SEVEN_EXPORT_DEVICE_NAME
from tests.test_statistics_data import SEVEN_EXPORT_HISTORY_KEYS
from tests.test_statistics_data import SEVEN_EXPORT_WINDOW_KEY
from tests.test_statistics_data import SEVEN_IMPORT_DEVICE_NAME
from tests.test_statistics_data import SEVEN_IMPORT_STATISTIC_ID
from tests.test_statistics_data import SEVEN_IMPORT_WINDOW_KEY
from tests.test_statistics_data import SEVEN_STATISTIC_ID
from tests.test_statistics_data import SHARE_EXPORT_HISTORY_KEYS
from tests.test_statistics_data import SNAP_STATUS_ENTITY_ID
from tests.test_statistics_data import SUM_BEFORE
from tests.test_statistics_data import SUPPLIER_AFTER_ENDED_SHARES_DAY
from tests.test_statistics_data import SUPPLIER_AFTER_REVOKED_START
from tests.test_statistics_data import SUPPLIER_EXPORT_ROWS_START
from tests.test_statistics_data import SUPPLIER_EXPORT_STATISTIC_ID
from tests.test_statistics_data import SUPPLIER_IMPORT_STATISTIC_ID
from tests.test_statistics_data import SUPPLIER_ROW_BEFORE
from tests.test_statistics_data import VIENNA
from tests.test_statistics_data import WINDOW_END
from tests.test_statistics_data import WINDOW_START

if TYPE_CHECKING:
    from freezegun.api import FrozenDateTimeFactory
    from homeassistant.components.recorder.statistics import StatisticsRow
    from homeassistant.core import HomeAssistant
    from homeassistant.core import State
    from pytest_homeassistant.common import MockConfigEntry
    from yarl import URL

    from tests.conftest import FakeNetzOOEeServiceAPI
    from tests.const import ProfileRequestKey

pytestmark: Final = pytest.mark.freeze_time(NOW)


async def _setup(hass: HomeAssistant, mock_config_entry: MockConfigEntry, /) -> None:
    """Set up the integration in the time zone of the portal and wait until the statistics are written."""
    await hass.config.async_set_time_zone("Europe/Vienna")
    await setup_integration(hass, mock_config_entry)
    await async_wait_recording_done(hass)


async def _next_update(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, fake_api: FakeNetzOOEeServiceAPI, /
) -> None:
    """Run the next full update with the responses of the account and wait until the statistics are written."""
    fake_api.aioclient_mock.clear_requests()
    fake_api.register_auth_request()
    fake_api.register_requests()
    await next_update(hass, freezer)
    await async_wait_recording_done(hass)


def _register_failing_update(
    fake_api: FakeNetzOOEeServiceAPI,
    status: HTTPStatus,
    /,
    *,
    credentials_rejected: bool = False,
    pod_details: dict[str, dict[str, Any]] | None = None,
) -> None:
    """Register a full update whose request of the daily values of the export statistics fails."""

    async def profile_side_effect(method: str, url: URL, data: dict[str, Any]) -> AiohttpClientMockResponse:
        """Fail the request of the daily values, return the responses of the account for the others."""
        if profile_request_key(data) == EXPORT_WINDOW_KEY:
            return AiohttpClientMockResponse(method, url=url, status=status)

        return await fake_api.profile_data_side_effect(method, url, data)

    fake_api.aioclient_mock.clear_requests()
    fake_api.register_auth_request(credentials_rejected=credentials_rejected)
    # Registered first, so it takes precedence over the profile response of register_requests().
    fake_api.aioclient_mock.post(PROFILE_URL, side_effect=profile_side_effect)
    fake_api.register_requests(pod_details=pod_details)


async def _statistics(
    hass: HomeAssistant,
    statistic_id: str,
    /,
    *,
    start: datetime = WINDOW_START,
) -> list[StatisticsRow]:
    """Return the hourly statistics rows from the start, by default of the last 30 days."""
    rows: dict[str, list[StatisticsRow]] = await get_instance(hass).async_add_executor_job(
        statistics_during_period,
        hass,
        start,
        WINDOW_END,
        {statistic_id},
        "hour",
        None,
        {"change", "sum"},
    )
    return rows.get(statistic_id, [])


def _last_sum(rows: list[StatisticsRow], /) -> float:
    """Return the sum of the last statistics row."""
    total: float | None = rows[-1]["sum"]
    assert total is not None
    return total


def _days_sum(rows: list[StatisticsRow], days: list[date], /) -> float:
    """Return the energy of the statistics rows on the local days."""
    total: float = sum(
        row.get("change") or 0.0
        for row in rows
        if dt_util.utc_from_timestamp(row["start"]).astimezone(VIENNA).date() in days
    )
    return total


def _rows_per_day(rows: list[StatisticsRow], /) -> Counter[date]:
    """Return the number of statistics rows of every local day."""
    return Counter(dt_util.utc_from_timestamp(row["start"]).astimezone(VIENNA).date() for row in rows)


def _type_sum(
    fake_api: FakeNetzOOEeServiceAPI, key: ProfileRequestKey, profile_type: str | None, days: list[date], /
) -> float:
    """Return the sum of the values of a profile type of a profile response on the local days, 0 without a type."""
    total: float = sum(
        value["value"]
        for item in fake_api.profile_responses[key]
        if item["type"] == profile_type
        for value in item["profileValues"]
        if _local_day(value) in days
    )
    return total


def _daily_sum(fake_api: FakeNetzOOEeServiceAPI, key: ProfileRequestKey, days: list[date], /) -> float:
    """Return the sum of the daily values of a profile response on the local days."""
    total: float = sum(
        value["value"]
        for item in fake_api.profile_responses[key]
        for value in item["profileValues"]
        if _local_day(value) in days
    )
    return total


def _quarter_hour_sum(fake_api: FakeNetzOOEeServiceAPI, keys: list[ProfileRequestKey], /) -> float:
    """Return the sum of all values of the profile responses."""
    total: float = sum(
        value["value"] for key in keys for item in fake_api.profile_responses[key] for value in item["profileValues"]
    )
    return total


def _local_day(value: dict[str, Any], /) -> date:
    """Return the local day of a value of a profile response."""
    return dt_util.parse_datetime(value["datetime"], raise_on_error=True).astimezone(VIENNA).date()


@pytest.mark.parametrize(
    ("statistic_id", "window_key", "hourly_days", "name"),
    [
        (
            EXPORT_STATISTIC_ID,
            EXPORT_WINDOW_KEY,
            EXPORT_HOURLY_DAYS,
            "Statistic grid export - Generation (11111111)",
        ),
        (
            IMPORT_STATISTIC_ID,
            IMPORT_WINDOW_KEY,
            IMPORT_HOURLY_DAYS,
            "Statistic grid import - Wohnung (11111112)",
        ),
    ],
    ids=["export", "import"],
)
@pytest.mark.usefixtures("mock_portal")
async def test_statistics_first_import(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_api: FakeNetzOOEeServiceAPI,
    statistic_id: str,
    window_key: ProfileRequestKey,
    hourly_days: list[date],
    name: str,
) -> None:
    """Test that the first import writes the hourly values of the days with quarter-hour values of the portal.

    The other days have no statistics rows until their quarter-hour values are loaded.
    """
    await _setup(hass, mock_config_entry)

    rows: list[StatisticsRow] = await _statistics(hass, statistic_id)

    assert _rows_per_day(rows) == Counter(dict.fromkeys(hourly_days, HOURS_PER_DAY))
    assert rows[-1]["sum"] == pytest.approx(_daily_sum(fake_api, window_key, hourly_days))

    metadata: dict[str, tuple[int, StatisticMetaData]] = await get_instance(hass).async_add_executor_job(
        lambda: get_metadata(hass, statistic_ids={statistic_id}),
    )
    assert metadata[statistic_id][1]["name"] == name
    assert metadata[statistic_id][1]["source"] == DOMAIN
    assert metadata[statistic_id][1]["unit_of_measurement"] == UnitOfEnergy.KILO_WATT_HOUR
    assert metadata[statistic_id][1]["has_sum"] is True


@pytest.mark.parametrize(
    ("mpan", "statistic_id", "energy_community_statistic_id", "name"),
    [
        (
            HOUSEHOLD_MPAN,
            IMPORT_STATISTIC_ID,
            SEVEN_IMPORT_STATISTIC_ID.format("energy_community_import"),
            "Statistic grid import - Wohnung (11111112)",
        ),
        (
            MPAN_1,
            EXPORT_STATISTIC_ID,
            SEVEN_STATISTIC_ID.format("energy_community_export"),
            "Statistic grid export - Generation (11111111)",
        ),
    ],
    ids=["import", "export"],
)
async def test_statistics_measured_meter_point(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_api: FakeNetzOOEeServiceAPI,
    mpan: str,
    statistic_id: str,
    energy_community_statistic_id: str,
    name: str,
) -> None:
    """Test the statistics of a meter point without a synthetic load profile, named like its device."""
    pod_detail: dict[str, Any] = measured_pod_detail(
        fake_api.account.pod_details[mpan],
        {"scaleType": "Lastprofilgemessen"},
    )
    fake_api.register_auth_request()
    fake_api.register_requests(pod_details={mpan: pod_detail})

    await _setup(hass, mock_config_entry)

    assert await _statistics(hass, statistic_id)
    assert await _statistics(hass, energy_community_statistic_id)

    metadata: dict[str, tuple[int, StatisticMetaData]] = await get_instance(hass).async_add_executor_job(
        lambda: get_metadata(hass, statistic_ids={statistic_id}),
    )
    assert metadata[statistic_id][1]["name"] == name


@pytest.mark.usefixtures("mock_portal")
async def test_statistics_next_update_loads_next_days(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_api: FakeNetzOOEeServiceAPI,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Test that the next full update loads the days the requests of the first one left and keeps the loaded ones."""
    await _setup(hass, mock_config_entry)
    await _next_update(hass, freezer, fake_api)

    assert set(profile_request_keys(fake_api.aioclient_mock)) >= SECOND_UPDATE_STATISTICS_PROFILE_KEYS

    rows: list[StatisticsRow] = await _statistics(hass, EXPORT_STATISTIC_ID)

    assert _rows_per_day(rows) == Counter(dict.fromkeys(EXPORT_HOURLY_DAYS, HOURS_PER_DAY))
    assert rows[-1]["sum"] == pytest.approx(_daily_sum(fake_api, EXPORT_WINDOW_KEY, EXPORT_HOURLY_DAYS))


@pytest.mark.usefixtures("mock_portal")
async def test_statistics_changed_daily_value_loaded_again(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_api: FakeNetzOOEeServiceAPI,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Test that a day with hourly statistics is loaded again when its daily value of the portal changes."""
    await _setup(hass, mock_config_entry)

    window: list[dict[str, Any]] = copy.deepcopy(fake_api.profile_responses[EXPORT_WINDOW_KEY])
    # The second to last daily value of the window is the changed day.
    assert (
        dt_util.parse_datetime(window[0]["profileValues"][-2]["datetime"], raise_on_error=True)
        .astimezone(
            VIENNA,
        )
        .date()
        == CHANGED_DAY
    )
    window[0]["profileValues"][-2]["value"] += 1
    fake_api.profile_responses[EXPORT_WINDOW_KEY] = window

    await _next_update(hass, freezer, fake_api)

    assert CHANGED_DAY_KEY in profile_request_keys(fake_api.aioclient_mock)


@pytest.mark.usefixtures("mock_portal")
async def test_statistics_day_without_quarter_hours(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_api: FakeNetzOOEeServiceAPI,
) -> None:
    """Test that a day without quarter-hour values of the portal gets no statistics rows, not its daily value."""
    fake_api.profile_responses[NO_QUARTER_HOURS_DAY_KEY] = [
        {**item, "profileValues": []} for item in fake_api.profile_responses[NO_QUARTER_HOURS_DAY_KEY]
    ]

    await _setup(hass, mock_config_entry)

    assert _rows_per_day(await _statistics(hass, EXPORT_STATISTIC_ID)) == Counter(
        dict.fromkeys(EXPORT_HOURLY_DAYS_WITHOUT_QUARTER_HOURS_DAY, HOURS_PER_DAY),
    )


@pytest.mark.parametrize(
    "entry_options",
    [{CONF_INCLUDE_INACTIVE_CONTRACT_ACCOUNT_DATA: False}],
    ids=["without_data_before_contract"],
)
@pytest.mark.usefixtures("mock_portal")
async def test_statistics_without_data_before_contract(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_api: FakeNetzOOEeServiceAPI,
) -> None:
    """Test that without data from before the current contract the statistics start with the contract."""
    await _setup(hass, mock_config_entry)

    assert CONTRACT_WINDOW_KEY in profile_request_keys(fake_api.aioclient_mock)


@pytest.mark.parametrize(
    "previous_row",
    [
        datetime(2026, 5, 28, 23, 0, tzinfo=VIENNA),
        datetime(2026, 4, 1, 0, 0, tzinfo=VIENNA),
    ],
    ids=["shortly_before", "long_before"],
)
@pytest.mark.usefixtures("mock_portal")
async def test_statistics_sum_continued(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_api: FakeNetzOOEeServiceAPI,
    previous_row: datetime,
) -> None:
    """Test that the sum continues from the last row before the 30 days, also after a long gap."""
    async_add_external_statistics(
        hass,
        _external_metadata(IMPORT_STATISTIC_ID),
        [StatisticData(start=previous_row, sum=SUM_BEFORE)],
    )

    await _setup(hass, mock_config_entry)

    rows: list[StatisticsRow] = await _statistics(hass, IMPORT_STATISTIC_ID)

    assert rows[-1]["sum"] == pytest.approx(
        SUM_BEFORE + _daily_sum(fake_api, IMPORT_WINDOW_KEY, IMPORT_HOURLY_DAYS),
    )


@pytest.mark.usefixtures("mock_portal")
async def test_statistics_portal_error_keeps_sensor_data(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_api: FakeNetzOOEeServiceAPI,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Test that a failed request of the statistics updates the sensors and logs the failure and the recovery once."""
    await _setup(hass, mock_config_entry)
    pod_details: dict[str, dict[str, Any]] = {
        HOUSEHOLD_MPAN: fake_api.account.pod_details[HOUSEHOLD_MPAN] | {"snapStatus": "HIDE"},
    }

    _register_failing_update(fake_api, HTTPStatus.INTERNAL_SERVER_ERROR, pod_details=pod_details)
    await next_update(hass, freezer)
    _register_failing_update(fake_api, HTTPStatus.INTERNAL_SERVER_ERROR, pod_details=pod_details)
    await next_update(hass, freezer)

    state: State | None = hass.states.get(SNAP_STATUS_ENTITY_ID)
    assert state is not None
    assert state.state == "hide"
    assert caplog.text.count("Importing the statistics failed") == 1
    assert "Update failed, using cached data" not in caplog.text
    assert "Importing the statistics works again" not in caplog.text

    await _next_update(hass, freezer, fake_api)

    assert "Importing the statistics works again" in caplog.text


@pytest.mark.usefixtures("mock_portal")
async def test_statistics_authentication_error_starts_reauth(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_api: FakeNetzOOEeServiceAPI,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Test that an authentication error during the import of the statistics starts the reauth flow."""
    await _setup(hass, mock_config_entry)

    _register_failing_update(fake_api, HTTPStatus.UNAUTHORIZED, credentials_rejected=True)
    await next_update(hass, freezer)

    assert [(flow["handler"], flow["context"].get("source")) for flow in hass.config_entries.flow.async_progress()] == [
        (DOMAIN, SOURCE_REAUTH)
    ]


@pytest.mark.parametrize(
    ("statistic_id", "window_key", "hourly_days", "added", "subtracted", "name"),
    [
        (
            SEVEN_STATISTIC_ID.format("energy_community_export"),
            SEVEN_EXPORT_WINDOW_KEY,
            ENERGY_COMMUNITY_EXPORT_HOURLY_DAYS,
            GENERATION,
            OVER_COVERAGE,
            f"Statistic energy community export - {SEVEN_EXPORT_DEVICE_NAME}",
        ),
        (
            SEVEN_IMPORT_STATISTIC_ID.format("energy_community_import"),
            SEVEN_IMPORT_WINDOW_KEY,
            ENERGY_COMMUNITY_IMPORT_HOURLY_DAYS,
            OWN_COVERAGE,
            None,
            f"Statistic energy community import - {SEVEN_IMPORT_DEVICE_NAME}",
        ),
    ],
    ids=["export", "import"],
)
@pytest.mark.usefixtures("mock_portal")
async def test_statistics_energy_community_first_import(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_api: FakeNetzOOEeServiceAPI,
    statistic_id: str,
    window_key: ProfileRequestKey,
    hourly_days: list[date],
    added: str,
    subtracted: str | None,
    name: str,
) -> None:
    """Test that the energy community statistics have the hourly values of the days with quarter-hour values."""
    await _setup(hass, mock_config_entry)

    rows: list[StatisticsRow] = await _statistics(hass, statistic_id)
    metadata: dict[str, tuple[int, StatisticMetaData]] = await get_instance(hass).async_add_executor_job(
        lambda: get_metadata(hass, statistic_ids={statistic_id}),
    )

    assert _rows_per_day(rows) == Counter(dict.fromkeys(hourly_days, HOURS_PER_DAY))
    assert rows[-1]["sum"] == pytest.approx(
        _type_sum(fake_api, window_key, added, hourly_days) - _type_sum(fake_api, window_key, subtracted, hourly_days),
    )
    assert metadata[statistic_id][1]["name"] == name


@pytest.mark.usefixtures("mock_portal")
async def test_statistics_energy_community_hourly_values(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_api: FakeNetzOOEeServiceAPI,
) -> None:
    """Test that the energy communities get hourly values from the requests of single days the meter points leave."""
    fake_api.aioclient_mock.clear_requests()
    fake_api.register_auth_request()
    fake_api.register_requests(
        pod_details={
            mpan: {
                key: value for key, value in fake_api.account.pod_details[mpan].items() if key != "availableTimeRange"
            }
            for mpan in (MPAN_1, HOUSEHOLD_MPAN)
        },
    )

    await _setup(hass, mock_config_entry)

    rows: list[StatisticsRow] = await _statistics(hass, SEVEN_STATISTIC_ID.format("energy_community_export"))

    assert _rows_per_day(rows) == Counter(dict.fromkeys(ENERGY_COMMUNITY_EXPORT_HOURLY_DAYS, HOURS_PER_DAY))
    assert rows[-1]["sum"] == pytest.approx(
        _type_sum(fake_api, SEVEN_EXPORT_WINDOW_KEY, GENERATION, ENERGY_COMMUNITY_EXPORT_HOURLY_DAYS)
        - _type_sum(fake_api, SEVEN_EXPORT_WINDOW_KEY, OVER_COVERAGE, ENERGY_COMMUNITY_EXPORT_HOURLY_DAYS),
    )


@pytest.mark.parametrize(
    "last_value",
    [{"status": "MISSING"}, None],
    ids=["not_complete", "missing"],
)
@pytest.mark.parametrize(
    "statistic_id",
    [SEVEN_IMPORT_STATISTIC_ID.format("energy_community_import"), SUPPLIER_IMPORT_STATISTIC_ID],
    ids=["energy_community", "supplier"],
)
@pytest.mark.usefixtures("mock_portal")
async def test_statistics_energy_community_incomplete_last_day(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_api: FakeNetzOOEeServiceAPI,
    last_value: dict[str, Any] | None,
    statistic_id: str,
) -> None:
    """Test that the statistics end before the last day while its energy community share is not complete."""
    window: list[dict[str, Any]] = copy.deepcopy(fake_api.profile_responses[SEVEN_IMPORT_WINDOW_KEY])
    own_coverage: dict[str, Any] = next(item for item in window if item["type"] == OWN_COVERAGE)
    own_coverage["profileValues"] = [
        *own_coverage["profileValues"][:-1],
        *([own_coverage["profileValues"][-1] | last_value] if last_value else []),
    ]
    fake_api.profile_responses[SEVEN_IMPORT_WINDOW_KEY] = window

    await _setup(hass, mock_config_entry)

    rows: list[StatisticsRow] = await _statistics(hass, statistic_id)

    assert max(_rows_per_day(rows)) == LAST_COMPLETE_DAY


@pytest.mark.parametrize(
    ("entry_options", "last_day"),
    [
        ({CONF_STATISTICS_COMPLETE_DAYS_ONLY: True}, LAST_COMPLETE_DAY),
        ({CONF_STATISTICS_COMPLETE_DAYS_ONLY: False}, LAST_DAY),
    ],
    ids=["complete_days_only", "own_last_day"],
)
@pytest.mark.parametrize(
    "statistic_id",
    [EXPORT_STATISTIC_ID, IMPORT_STATISTIC_ID, SUPPLIER_EXPORT_STATISTIC_ID],
    ids=["export", "import", "supplier_export"],
)
@pytest.mark.usefixtures("mock_portal")
async def test_statistics_complete_days_only(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_api: FakeNetzOOEeServiceAPI,
    statistic_id: str,
    last_day: date,
) -> None:
    """Test that with complete days only all statistics wait for the last day of an energy community share.

    The share of the household meter point is not complete on the last day, the statistics of the other meter point
    wait for it too.
    """
    window: list[dict[str, Any]] = copy.deepcopy(fake_api.profile_responses[SEVEN_IMPORT_WINDOW_KEY])
    own_coverage: dict[str, Any] = next(item for item in window if item["type"] == OWN_COVERAGE)
    own_coverage["profileValues"] = [
        *own_coverage["profileValues"][:-1],
        own_coverage["profileValues"][-1] | {"status": "MISSING"},
    ]
    fake_api.profile_responses[SEVEN_IMPORT_WINDOW_KEY] = window

    await _setup(hass, mock_config_entry)

    assert max(_rows_per_day(await _statistics(hass, statistic_id))) == last_day


@pytest.mark.parametrize(
    ("statistic_id", "total_statistic_id", "share_statistic_ids", "hourly_days", "name"),
    [
        (
            SUPPLIER_EXPORT_STATISTIC_ID,
            EXPORT_STATISTIC_ID,
            [SEVEN_STATISTIC_ID.format("energy_community_export"), SECOND_EXPORT_STATISTIC_ID],
            ENERGY_COMMUNITY_EXPORT_HOURLY_DAYS,
            "Statistic supplier export - Generation (11111111)",
        ),
        (
            SUPPLIER_IMPORT_STATISTIC_ID,
            IMPORT_STATISTIC_ID,
            [SEVEN_IMPORT_STATISTIC_ID.format("energy_community_import"), SECOND_IMPORT_STATISTIC_ID],
            ENERGY_COMMUNITY_IMPORT_HOURLY_DAYS,
            "Statistic supplier import - Wohnung (11111112)",
        ),
    ],
    ids=["export", "import"],
)
@pytest.mark.usefixtures("mock_portal")
async def test_statistics_supplier(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    statistic_id: str,
    total_statistic_id: str,
    share_statistic_ids: list[str],
    hourly_days: list[date],
    name: str,
) -> None:
    """Test that the supplier statistic of a meter point is its energy minus the energy community shares.

    The supplier has the days that the meter point and all shares have.
    """
    await _setup(hass, mock_config_entry)

    rows: list[StatisticsRow] = await _statistics(hass, statistic_id)
    total: list[StatisticsRow] = await _statistics(hass, total_statistic_id)
    shares: list[list[StatisticsRow]] = [
        await _statistics(hass, share_statistic_id) for share_statistic_id in share_statistic_ids
    ]
    metadata: dict[str, tuple[int, StatisticMetaData]] = await get_instance(hass).async_add_executor_job(
        lambda: get_metadata(hass, statistic_ids={statistic_id}),
    )

    assert _rows_per_day(rows) == Counter(dict.fromkeys(hourly_days, HOURS_PER_DAY))
    assert rows[-1]["sum"] == pytest.approx(
        _days_sum(total, hourly_days) - sum(_days_sum(share, hourly_days) for share in shares),
    )
    assert metadata[statistic_id][1]["name"] == name


@pytest.mark.parametrize(
    "entry_options",
    [{CONF_STATISTICS_COMPLETE_DAYS_ONLY: False}],
    ids=["own_last_day"],
)
@pytest.mark.usefixtures("mock_portal")
async def test_statistics_supplier_keeps_rows_of_incomplete_share(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_api: FakeNetzOOEeServiceAPI,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Test that the supplier keeps the energy of a day whose share is not complete anymore.

    E.g. the portal marks the last value of an energy community as missing again after the first update. Otherwise the
    sums of the day stay lower than the raised sums of the days before. With complete days only, the meter point waits
    for the share too.
    """
    await _setup(hass, mock_config_entry)
    energy: float = _energy(await _statistics(hass, SUPPLIER_IMPORT_STATISTIC_ID, start=LAST_DAY_START))

    window: list[dict[str, Any]] = copy.deepcopy(fake_api.profile_responses[SEVEN_IMPORT_WINDOW_KEY])
    own_coverage: dict[str, Any] = next(item for item in window if item["type"] == OWN_COVERAGE)
    own_coverage["profileValues"][-1] |= {"status": "MISSING"}
    fake_api.profile_responses[SEVEN_IMPORT_WINDOW_KEY] = window

    await _next_update(hass, freezer, fake_api)

    rows: list[StatisticsRow] = await _statistics(hass, SUPPLIER_IMPORT_STATISTIC_ID, start=LAST_DAY_START)

    assert len(rows) == HOURS_PER_DAY
    assert _energy(rows) == pytest.approx(energy)


def _energy(rows: list[StatisticsRow], /) -> float:
    """Return the energy of the statistics rows."""
    return sum(row["change"] or 0.0 for row in rows)


@pytest.mark.usefixtures("mock_portal")
async def test_statistics_supplier_without_energy_community_values(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_api: FakeNetzOOEeServiceAPI,
) -> None:
    """Test that the supplier has no statistics while the energy community share has no values."""
    window: list[dict[str, Any]] = copy.deepcopy(fake_api.profile_responses[SEVEN_IMPORT_WINDOW_KEY])

    for item in window:
        item["profileValues"] = []

    fake_api.profile_responses[SEVEN_IMPORT_WINDOW_KEY] = window

    await _setup(hass, mock_config_entry)

    assert await _statistics(hass, SUPPLIER_IMPORT_STATISTIC_ID) == []


@pytest.mark.parametrize(
    "entry_options",
    [{CONF_SHOW_REVOKED_ENERGY_COMMUNITIES: True}, {CONF_SHOW_REVOKED_ENERGY_COMMUNITIES: False}],
    ids=["revoked_shown", "revoked_hidden"],
)
@pytest.mark.usefixtures("mock_portal")
async def test_statistics_revoked_energy_community(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_api: FakeNetzOOEeServiceAPI,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Test that a revoked energy community has statistics, also if revoked energy communities are hidden.

    The first two updates load the history of the others until it ends, the third one the last days of its
    membership.
    """
    fake_api.allow_unknown_profile_requests = True
    _preload_all_hourly_statistics(hass, fake_api)
    await async_wait_recording_done(hass)
    await _setup(hass, mock_config_entry)
    await _next_update(hass, freezer, fake_api)

    await _next_update(hass, freezer, fake_api)

    assert REVOKED_DAY_KEY in profile_request_keys(fake_api.aioclient_mock)


def _preload_hourly_statistics(
    hass: HomeAssistant,
    fake_api: FakeNetzOOEeServiceAPI,
    statistic_id: str,
    window_key: ProfileRequestKey,
    signs: dict[str, int],
    /,
) -> None:
    """Write hourly statistics of the last 30 days with the complete daily values of the portal.

    The signs of the profile types give the daily value of the statistic, e.g. the generation minus the over coverage.
    """
    daily: dict[str, float] = defaultdict(float)

    for item in fake_api.profile_responses[window_key]:
        for value in item["profileValues"]:
            if value["status"] != "MISSING":
                daily[value["datetime"]] += signs.get(item["type"], 0) * value["value"]

    statistics: list[StatisticData] = []
    total: float = 0.0

    for day_start, value in sorted(daily.items()):
        for hour in range(HOURS_PER_DAY):
            total += value / HOURS_PER_DAY
            statistics.append(
                StatisticData(
                    start=dt_util.parse_datetime(day_start, raise_on_error=True) + timedelta(hours=hour),
                    sum=total,
                ),
            )

    async_add_external_statistics(
        hass,
        _external_metadata(statistic_id),
        statistics,
    )


@pytest.mark.parametrize(
    ("statistic_id", "hourly_days"),
    [
        (EXPORT_STATISTIC_ID, HISTORY_HOURLY_DAYS),
        (IMPORT_STATISTIC_ID, HISTORY_HOURLY_DAYS),
        (SUPPLIER_EXPORT_STATISTIC_ID, HISTORY_HOURLY_DAYS),
        (SUPPLIER_IMPORT_STATISTIC_ID, HISTORY_HOURLY_DAYS),
    ],
    ids=["export", "import", "supplier_export", "supplier_import"],
)
@pytest.mark.usefixtures("mock_portal")
async def test_statistics_history_first_update(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_api: FakeNetzOOEeServiceAPI,
    statistic_id: str,
    hourly_days: list[date],
) -> None:
    """Test that with the history the days before the last 30 days get hourly values, the newest days first.

    The requests the last 30 days do not need load the older days, each day of all statistics of a meter point
    together. The supplier gets a day when the meter point and all shares have it.
    """
    _preload_all_hourly_statistics(hass, fake_api)
    _without_revoked_last_days(fake_api)
    await async_wait_recording_done(hass)

    await _setup(hass, mock_config_entry)

    assert _rows_per_day(await _history_rows(hass, statistic_id)) == Counter(
        dict.fromkeys(hourly_days, HOURS_PER_DAY),
    )


@pytest.mark.parametrize(
    ("statistic_id", "history_keys"),
    [(EXPORT_STATISTIC_ID, EXPORT_HISTORY_KEYS), (IMPORT_STATISTIC_ID, IMPORT_HISTORY_KEYS)],
    ids=["export", "import"],
)
@pytest.mark.usefixtures("mock_portal")
async def test_statistics_history_raises_later_sums(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_api: FakeNetzOOEeServiceAPI,
    statistic_id: str,
    history_keys: list[ProfileRequestKey],
) -> None:
    """Test that the added days start with the sum 0 and the sums of the later rows are raised by their energy."""
    _preload_all_hourly_statistics(hass, fake_api)
    _without_revoked_last_days(fake_api)
    await async_wait_recording_done(hass)

    await _setup(hass, mock_config_entry)

    rows: list[StatisticsRow] = await _statistics(hass, statistic_id, start=HISTORY_START)

    assert _last_sum(await _history_rows(hass, statistic_id)) == pytest.approx(
        _quarter_hour_sum(fake_api, history_keys),
    )
    assert min(row["change"] or 0.0 for row in rows) >= 0


@pytest.mark.parametrize(
    ("no_quarter_hours_keys", "share_ids"),
    [
        ([], [SEVEN_STATISTIC_ID.format("energy_community_export"), SECOND_EXPORT_STATISTIC_ID]),
        (SEVEN_EXPORT_HISTORY_KEYS, [SECOND_EXPORT_STATISTIC_ID]),
    ],
    ids=["all_shares", "share_without_quarter_hours"],
)
@pytest.mark.usefixtures("mock_portal")
async def test_statistics_history_supplier(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_api: FakeNetzOOEeServiceAPI,
    no_quarter_hours_keys: list[ProfileRequestKey],
    share_ids: list[str],
) -> None:
    """Test that the supplier gets the energy of the meter point minus the shares on the added days.

    A share whose history ended at a day without quarter-hour values has no energy before it.
    """
    _preload_all_hourly_statistics(hass, fake_api)
    _without_revoked_last_days(fake_api)
    await async_wait_recording_done(hass)

    for key in no_quarter_hours_keys:
        fake_api.profile_responses[key] = [{**item, "profileValues": []} for item in fake_api.profile_responses[key]]

    await _setup(hass, mock_config_entry)

    assert _last_sum(await _history_rows(hass, SUPPLIER_EXPORT_STATISTIC_ID)) == pytest.approx(
        _last_sum(await _history_rows(hass, EXPORT_STATISTIC_ID))
        - sum([_last_sum(await _history_rows(hass, share_id)) for share_id in share_ids]),
    )


@pytest.mark.parametrize(
    "entry_options",
    [{CONF_STATISTICS_COMPLETE_DAYS_ONLY: False}],
    ids=["own_last_day"],
)
@pytest.mark.usefixtures("mock_portal")
async def test_statistics_history_supplier_without_share_history(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_api: FakeNetzOOEeServiceAPI,
) -> None:
    """Test that the supplier gets no days before the last 30 days while a share has no history yet.

    E.g. the portal has no daily values of the last 30 days of the energy community. With complete days only, the meter
    point waits for the share too.
    """
    _preload_all_hourly_statistics(hass, fake_api)
    _without_revoked_last_days(fake_api)
    await async_wait_recording_done(hass)
    fake_api.profile_responses[SEVEN_IMPORT_WINDOW_KEY] = [
        {**item, "profileValues": []} for item in fake_api.profile_responses[SEVEN_IMPORT_WINDOW_KEY]
    ]
    _end_histories(fake_api)

    await _setup(hass, mock_config_entry)

    assert await _history_rows(hass, SUPPLIER_IMPORT_STATISTIC_ID) == []


@pytest.mark.usefixtures("mock_portal")
async def test_statistics_history_older_first_day(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_api: FakeNetzOOEeServiceAPI,
) -> None:
    """Test that a statistic with an older first day gets requests, the older days are ranked by their distance to it.

    The newer days before the first day of the others do not take all requests.
    """
    fake_api.allow_unknown_profile_requests = True
    _preload_all_hourly_statistics(hass, fake_api)
    _without_revoked_last_days(fake_api)
    _preload_zero_rows(hass, IMPORT_STATISTIC_ID, OLDER_ROWS_START, OLDER_ROWS_START + timedelta(days=OLDER_ROWS_DAYS))
    await async_wait_recording_done(hass)

    await _setup(hass, mock_config_entry)

    assert IMPORT_OLDER_DAY_KEY in profile_request_keys(fake_api.aioclient_mock)


def _without_revoked_last_days(fake_api: FakeNetzOOEeServiceAPI, /) -> None:
    """Answer the daily values of the revoked energy community without values, so it has no days to load."""
    for key in REVOKED_WINDOW_KEYS:
        fake_api.profile_responses[key] = [{**item, "profileValues": []} for item in fake_api.profile_responses[key]]


def _external_metadata(statistic_id: str, /) -> StatisticMetaData:
    """Return the metadata of a statistic of the integration that is written before the setup."""
    return StatisticMetaData(
        mean_type=StatisticMeanType.NONE,
        has_sum=True,
        name=None,
        source=DOMAIN,
        statistic_id=statistic_id,
        unit_class=None,
        unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
    )


@pytest.mark.usefixtures("mock_portal")
async def test_statistics_history_supplier_waits_for_last_days_of_share(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_api: FakeNetzOOEeServiceAPI,
) -> None:
    """Test that the supplier waits for the last days of a share that ended, until they are loaded.

    The last days of the revoked energy community are older than the first day of the supplier, the update loads only
    the newest of them.
    """
    fake_api.allow_unknown_profile_requests = True
    _preload_all_hourly_statistics(hass, fake_api)
    _preload_zero_rows(hass, EXPORT_STATISTIC_ID, EXPORT_ROWS_START, WINDOW_START)
    _preload_zero_rows(hass, SUPPLIER_EXPORT_STATISTIC_ID, SUPPLIER_EXPORT_ROWS_START, WINDOW_START)
    await async_wait_recording_done(hass)

    await _setup(hass, mock_config_entry)

    rows: list[StatisticsRow] = await _statistics(hass, SUPPLIER_EXPORT_STATISTIC_ID, start=REVOKED_LAST_DAYS_START)

    assert [row for row in rows if row["start"] < SUPPLIER_EXPORT_ROWS_START.timestamp()] == []


@pytest.mark.usefixtures("mock_portal")
async def test_statistics_history_supplier_after_ended_share_history(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_api: FakeNetzOOEeServiceAPI,
) -> None:
    """Test that the supplier does not wait for the days of a share before its history ended in the same update.

    The export has older rows, the histories of the shares end at their first older day, their older days are not
    loaded in this update.
    """
    fake_api.allow_unknown_profile_requests = True
    _preload_all_hourly_statistics(hass, fake_api)
    _without_revoked_last_days(fake_api)
    _preload_zero_rows(hass, EXPORT_STATISTIC_ID, OLDER_ROWS_START, WINDOW_START)
    await async_wait_recording_done(hass)

    for key in SHARE_EXPORT_HISTORY_KEYS:
        fake_api.profile_responses[key] = [{**item, "profileValues": []} for item in fake_api.profile_responses[key]]

    await _setup(hass, mock_config_entry)

    assert SUPPLIER_AFTER_ENDED_SHARES_DAY in _rows_per_day(
        await _statistics(hass, SUPPLIER_EXPORT_STATISTIC_ID, start=OLDER_ROWS_START),
    )


@pytest.mark.usefixtures("mock_portal")
async def test_statistics_history_supplier_with_last_day_of_share_of_same_update(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_api: FakeNetzOOEeServiceAPI,
) -> None:
    """Test that the supplier subtracts a day of a share that is written in the same update.

    The update loads the last day of the revoked energy community, the day before the first day of the supplier. The
    export has no energy on it, so the supplier has the negative energy of the share.
    """
    fake_api.allow_unknown_profile_requests = True
    fake_api.profile_responses[REVOKED_DAY_KEY] = _moved_response(
        fake_api.profile_responses[SEVEN_EXPORT_HISTORY_KEYS[0]],
        SEVEN_EXPORT_HISTORY_KEYS[0][2],
        REVOKED_DAY_KEY[2],
    )
    _preload_all_hourly_statistics(hass, fake_api)
    _preload_zero_rows(hass, EXPORT_STATISTIC_ID, EXPORT_ROWS_START, WINDOW_START)
    _preload_zero_rows(hass, SUPPLIER_EXPORT_STATISTIC_ID, SUPPLIER_AFTER_REVOKED_START, WINDOW_START)
    await async_wait_recording_done(hass)
    await hass.config.async_set_time_zone("Europe/Vienna")
    # The update does not wait for the blocked recorder, so it reads before the rows of the update are written.
    get_instance(hass).async_recorder_ready.clear()
    await async_block_recorder(hass, RECORDER_BLOCK_SECONDS)

    await setup_integration(hass, mock_config_entry)
    get_instance(hass).async_recorder_ready.set()
    await async_wait_recording_done(hass)

    supplier: list[StatisticsRow] = await _statistics(
        hass,
        SUPPLIER_EXPORT_STATISTIC_ID,
        start=REVOKED_LAST_DAY_START,
    )
    share: list[StatisticsRow] = await _statistics(hass, REVOKED_EXPORT_STATISTIC_ID, start=REVOKED_LAST_DAY_START)
    end: float = SUPPLIER_AFTER_REVOKED_START.timestamp()

    assert _energy([row for row in share if row["start"] < end]) != pytest.approx(0.0)
    assert _energy([row for row in supplier if row["start"] < end]) == pytest.approx(
        -_energy([row for row in share if row["start"] < end]),
    )


def _moved_response(items: list[dict[str, Any]], day: str, new_day: str, /) -> list[dict[str, Any]]:
    """Return the items of a profile response of a day with all dates on another day."""
    response: list[dict[str, Any]] = json.loads(json.dumps(items).replace(day, new_day))
    return response


def _preload_zero_rows(hass: HomeAssistant, statistic_id: str, start: datetime, end: datetime, /) -> None:
    """Write hourly statistics rows without energy from the start up to the end."""
    async_add_external_statistics(
        hass,
        _external_metadata(statistic_id),
        [
            StatisticData(start=start + timedelta(hours=hour), sum=0.0)
            for hour in range(int((end - start).total_seconds()) // 3600)
        ],
    )


async def _history_rows(hass: HomeAssistant, statistic_id: str, /) -> list[StatisticsRow]:
    """Return the statistics rows of the days before the last 30 days."""
    rows: list[StatisticsRow] = await _statistics(hass, statistic_id, start=HISTORY_START)
    return [row for row in rows if row["start"] < WINDOW_START.timestamp()]


def _preload_all_hourly_statistics(hass: HomeAssistant, fake_api: FakeNetzOOEeServiceAPI, /) -> None:
    """Write hourly statistics of the last 30 days of all meter points and energy community shares."""
    _preload_hourly_statistics(hass, fake_api, EXPORT_STATISTIC_ID, EXPORT_WINDOW_KEY, {"ACTIVE_CURRENT": 1})
    _preload_hourly_statistics(hass, fake_api, IMPORT_STATISTIC_ID, IMPORT_WINDOW_KEY, {"ACTIVE_CURRENT": 1})
    _preload_hourly_statistics(
        hass,
        fake_api,
        SEVEN_STATISTIC_ID.format("energy_community_export"),
        SEVEN_EXPORT_WINDOW_KEY,
        {GENERATION: 1, OVER_COVERAGE: -1},
    )
    _preload_hourly_statistics(
        hass,
        fake_api,
        SEVEN_IMPORT_STATISTIC_ID.format("energy_community_import"),
        SEVEN_IMPORT_WINDOW_KEY,
        {OWN_COVERAGE: 1},
    )
    _preload_hourly_statistics(
        hass,
        fake_api,
        SECOND_EXPORT_STATISTIC_ID,
        SECOND_EXPORT_WINDOW_KEY,
        {GENERATION: 1, OVER_COVERAGE: -1},
    )
    _preload_hourly_statistics(
        hass,
        fake_api,
        SECOND_IMPORT_STATISTIC_ID,
        SECOND_IMPORT_WINDOW_KEY,
        {OWN_COVERAGE: 1},
    )


@pytest.mark.usefixtures("mock_portal")
async def test_statistics_history_supplier_waits_for_older_days(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Test that the supplier only gets days before its first day when the meter point and the shares have them."""
    async_add_external_statistics(
        hass,
        _external_metadata(SUPPLIER_EXPORT_STATISTIC_ID),
        [StatisticData(start=SUPPLIER_ROW_BEFORE, sum=SUM_BEFORE)],
    )

    await _setup(hass, mock_config_entry)

    rows: list[StatisticsRow] = await _statistics(hass, SUPPLIER_EXPORT_STATISTIC_ID, start=SUPPLIER_ROW_BEFORE)

    assert [row["start"] for row in rows if row["start"] < WINDOW_START.timestamp()] == [
        SUPPLIER_ROW_BEFORE.timestamp(),
    ]


@pytest.mark.usefixtures("mock_portal")
async def test_statistics_history_waits_for_previous_writes(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_api: FakeNetzOOEeServiceAPI,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Test that an update reads the statistics after the writes of the previous one, e.g. after a quick reload.

    Otherwise it reads the sums before they are raised and the energy of a day gets negative.
    """
    _preload_all_hourly_statistics(hass, fake_api)
    _without_revoked_last_days(fake_api)
    await async_wait_recording_done(hass)
    _end_histories(fake_api)
    await hass.config.async_set_time_zone("Europe/Vienna")
    await async_block_recorder(hass, RECORDER_BLOCK_SECONDS)

    await setup_integration(hass, mock_config_entry)
    await _start_update(hass, freezer, fake_api)
    await async_wait_recording_done(hass)

    rows: list[StatisticsRow] = await _statistics(hass, EXPORT_STATISTIC_ID, start=HISTORY_START)

    assert min(row["change"] or 0.0 for row in rows) >= 0


async def _start_update(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, fake_api: FakeNetzOOEeServiceAPI, /
) -> None:
    """Run the next full update with the responses of the account, without waiting for the statistics."""
    fake_api.aioclient_mock.clear_requests()
    fake_api.register_auth_request()
    fake_api.register_requests()
    await next_update(hass, freezer)


@pytest.mark.usefixtures("mock_portal")
async def test_statistics_setup_before_recorder_ready(hass: HomeAssistant, mock_config_entry: MockConfigEntry) -> None:
    """Test that the setup does not wait for the recorder before it is ready.

    The recorder writes only after Home Assistant has started, which waits for the setup.
    """
    await hass.config.async_set_time_zone("Europe/Vienna")
    get_instance(hass).async_recorder_ready.clear()
    await async_block_recorder(hass, SETUP_RECORDER_BLOCK_SECONDS)
    # During the start, the recorder has the events of the other integrations in its queue.
    hass.states.async_set(QUEUED_ENTITY_ID, "on")

    await setup_integration(hass, mock_config_entry)
    states: dict[str, list[State | dict[str, Any]]] = await get_instance(hass).async_add_executor_job(
        partial(get_significant_states, hass, dt_util.utcnow() - timedelta(hours=1), entity_ids=[QUEUED_ENTITY_ID])
    )

    assert mock_config_entry.state is ConfigEntryState.LOADED
    assert not states


@pytest.mark.usefixtures("mock_portal")
async def test_statistics_history_without_quarter_hours(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_api: FakeNetzOOEeServiceAPI,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Test that the history ends at a day without quarter-hour values of the portal and only has hourly values.

    E.g. the first months of a meter point only have daily values, its days are not imported and not requested again.
    """
    _preload_all_hourly_statistics(hass, fake_api)
    _without_revoked_last_days(fake_api)
    await async_wait_recording_done(hass)

    for key in EXPORT_HISTORY_KEYS:
        fake_api.profile_responses[key] = [{**item, "profileValues": []} for item in fake_api.profile_responses[key]]

    _end_histories(fake_api)
    await _setup(hass, mock_config_entry)
    await _next_update(hass, freezer, fake_api)

    assert await _history_rows(hass, EXPORT_STATISTIC_ID) == []
    assert not set(profile_request_keys(fake_api.aioclient_mock)) & set(EXPORT_HISTORY_KEYS)


def _end_histories(fake_api: FakeNetzOOEeServiceAPI, /) -> None:
    """Answer the quarter-hour requests of the next full update without values, so every history ends."""
    for key in ENDED_HISTORY_KEYS:
        fake_api.profile_responses[key] = []


@pytest.mark.usefixtures("mock_portal")
async def test_statistics_history_supplier_last_days_with_older_days(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_api: FakeNetzOOEeServiceAPI,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Test that the supplier gets the last 30 days also when an older day of a share is not loaded yet."""
    _preload_all_hourly_statistics(hass, fake_api)
    _without_revoked_last_days(fake_api)
    await async_wait_recording_done(hass)
    _end_histories(fake_api)
    await _setup(hass, mock_config_entry)
    get_instance(hass).async_clear_statistics([SUPPLIER_IMPORT_STATISTIC_ID])
    await async_wait_recording_done(hass)
    await _next_update(hass, freezer, fake_api)

    rows: list[StatisticsRow] = await _statistics(hass, SUPPLIER_IMPORT_STATISTIC_ID)

    assert set(_rows_per_day(rows)) >= set(_rows_per_day(await _statistics(hass, IMPORT_STATISTIC_ID)))
