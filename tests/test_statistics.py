# Copyright 2026 Michael Hacker
# SPDX-License-Identifier: Apache-2.0
"""Tests for the statistics of the meter points for the energy dashboard."""

from __future__ import annotations

import copy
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

from custom_components.netzooe_eservice.const import CONF_IMPORT_STATISTICS_HISTORY
from custom_components.netzooe_eservice.const import CONF_INCLUDE_INACTIVE_CONTRACT_ACCOUNT_DATA
from custom_components.netzooe_eservice.const import CONF_SHOW_REVOKED_ENERGY_COMMUNITIES
from custom_components.netzooe_eservice.const import DOMAIN
from custom_components.netzooe_eservice.const import STATISTICS_DAYS
from tests import next_update
from tests import setup_integration
from tests.conftest import profile_request_key
from tests.conftest import profile_request_keys
from tests.const import NOW
from tests.const import PROFILE_URL
from tests.const import SECOND_UPDATE_STATISTICS_PROFILE_KEYS
from tests.test_statistics_data import CHANGED_DAY
from tests.test_statistics_data import CHANGED_DAY_KEY
from tests.test_statistics_data import CONTRACT_START
from tests.test_statistics_data import ENERGY_COMMUNITY_HOURLY_DAYS
from tests.test_statistics_data import EXPORT_HISTORY_DAYS
from tests.test_statistics_data import EXPORT_HISTORY_KEY
from tests.test_statistics_data import EXPORT_STATISTIC_ID
from tests.test_statistics_data import EXPORT_WINDOW_KEY
from tests.test_statistics_data import FIRST_UPDATE_HOURLY_DAYS
from tests.test_statistics_data import GENERATION
from tests.test_statistics_data import HISTORY_HOURLY_DAYS
from tests.test_statistics_data import HISTORY_HOURLY_SUPPLIER_IMPORT_DAYS
from tests.test_statistics_data import HISTORY_START
from tests.test_statistics_data import HOURS_PER_DAY
from tests.test_statistics_data import HOUSEHOLD_MPAN
from tests.test_statistics_data import IMPORT_HISTORY_DAYS
from tests.test_statistics_data import IMPORT_HISTORY_KEY
from tests.test_statistics_data import IMPORT_STATISTIC_ID
from tests.test_statistics_data import IMPORT_WINDOW_KEY
from tests.test_statistics_data import LAST_COMPLETE_DAY
from tests.test_statistics_data import MPAN_1
from tests.test_statistics_data import NO_QUARTER_HOURS_KEYS
from tests.test_statistics_data import OVER_COVERAGE
from tests.test_statistics_data import OWN_COVERAGE
from tests.test_statistics_data import QUEUED_ENTITY_ID
from tests.test_statistics_data import RECORDER_BLOCK_SECONDS
from tests.test_statistics_data import REVOKED_STATISTIC_ID
from tests.test_statistics_data import SECOND_EXPORT_HISTORY_KEY
from tests.test_statistics_data import SECOND_EXPORT_STATISTIC_ID
from tests.test_statistics_data import SECOND_EXPORT_WINDOW_KEY
from tests.test_statistics_data import SECOND_HISTORY_START
from tests.test_statistics_data import SECOND_IMPORT_HISTORY_KEY
from tests.test_statistics_data import SECOND_IMPORT_STATISTIC_ID
from tests.test_statistics_data import SECOND_IMPORT_WINDOW_KEY
from tests.test_statistics_data import SECOND_UPDATE_HOURLY_DAYS
from tests.test_statistics_data import SEVEN_EXPORT_DEVICE_NAME
from tests.test_statistics_data import SEVEN_EXPORT_WINDOW_KEY
from tests.test_statistics_data import SEVEN_IMPORT_DEVICE_NAME
from tests.test_statistics_data import SEVEN_IMPORT_STATISTIC_ID
from tests.test_statistics_data import SEVEN_IMPORT_WINDOW_KEY
from tests.test_statistics_data import SEVEN_STATISTIC_ID
from tests.test_statistics_data import SNAP_STATUS_ENTITY_ID
from tests.test_statistics_data import SUM_BEFORE
from tests.test_statistics_data import SUPPLIER_EXPORT_STATISTIC_ID
from tests.test_statistics_data import SUPPLIER_IMPORT_STATISTIC_ID
from tests.test_statistics_data import SUPPLIER_ROW_BEFORE
from tests.test_statistics_data import THIRD_HISTORY_START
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


def _rows_per_day(rows: list[StatisticsRow], /) -> Counter[date]:
    """Return the number of statistics rows of every local day."""
    return Counter(dt_util.utc_from_timestamp(row["start"]).astimezone(VIENNA).date() for row in rows)


def _type_sum(fake_api: FakeNetzOOEeServiceAPI, key: ProfileRequestKey, profile_type: str, /) -> float:
    """Return the sum of the values of a profile type of a profile response."""
    total: float = sum(
        value["value"]
        for item in fake_api.profile_responses[key]
        if item["type"] == profile_type
        for value in item["profileValues"]
    )
    return total


def _daily_sum(fake_api: FakeNetzOOEeServiceAPI, key: ProfileRequestKey, /) -> float:
    """Return the sum of the daily values of a profile response."""
    total: float = sum(value["value"] for item in fake_api.profile_responses[key] for value in item["profileValues"])
    return total


@pytest.mark.parametrize(
    ("statistic_id", "window_key", "hourly_days", "name"),
    [
        (
            EXPORT_STATISTIC_ID,
            EXPORT_WINDOW_KEY,
            FIRST_UPDATE_HOURLY_DAYS,
            "Statistic grid export - Photovoltaik (11111111)",
        ),
        (
            IMPORT_STATISTIC_ID,
            IMPORT_WINDOW_KEY,
            FIRST_UPDATE_HOURLY_DAYS,
            "Statistic grid import - Haushalt (11111112)",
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
    """Test that the first import writes all 30 days, the newest days with hourly values.

    The other days have their daily value at midnight, all statistics share the 10 requests of an update.
    """
    await _setup(hass, mock_config_entry)

    rows: list[StatisticsRow] = await _statistics(hass, statistic_id)
    rows_per_day: Counter[date] = _rows_per_day(rows)

    assert len(rows_per_day) == STATISTICS_DAYS
    assert {day for day, count in rows_per_day.items() if count == HOURS_PER_DAY} == set(hourly_days)
    assert {count for day, count in rows_per_day.items() if day not in hourly_days} == {1}
    assert rows[-1]["sum"] == pytest.approx(_daily_sum(fake_api, window_key))

    metadata: dict[str, tuple[int, StatisticMetaData]] = await get_instance(hass).async_add_executor_job(
        lambda: get_metadata(hass, statistic_ids={statistic_id}),
    )
    assert metadata[statistic_id][1]["name"] == name
    assert metadata[statistic_id][1]["source"] == DOMAIN
    assert metadata[statistic_id][1]["unit_of_measurement"] == UnitOfEnergy.KILO_WATT_HOUR
    assert metadata[statistic_id][1]["has_sum"] is True


@pytest.mark.usefixtures("mock_portal")
async def test_statistics_next_update_loads_next_days(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_api: FakeNetzOOEeServiceAPI,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Test that the next full update loads the hourly values of the next 10 days and keeps the loaded ones."""
    await _setup(hass, mock_config_entry)
    await _next_update(hass, freezer, fake_api)

    assert set(profile_request_keys(fake_api.aioclient_mock)) >= SECOND_UPDATE_STATISTICS_PROFILE_KEYS

    rows: list[StatisticsRow] = await _statistics(hass, EXPORT_STATISTIC_ID)
    rows_per_day: Counter[date] = _rows_per_day(rows)

    assert {day for day, count in rows_per_day.items() if count == HOURS_PER_DAY} == {
        *FIRST_UPDATE_HOURLY_DAYS,
        *SECOND_UPDATE_HOURLY_DAYS,
    }
    assert rows[-1]["sum"] == pytest.approx(_daily_sum(fake_api, EXPORT_WINDOW_KEY))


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


@pytest.mark.parametrize(
    "entry_options",
    [{CONF_INCLUDE_INACTIVE_CONTRACT_ACCOUNT_DATA: False}],
    ids=["without_data_before_contract"],
)
@pytest.mark.usefixtures("mock_portal")
async def test_statistics_without_data_before_contract(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Test that without data from before the current contract the statistics start with the contract."""
    await _setup(hass, mock_config_entry)

    rows: list[StatisticsRow] = await _statistics(hass, IMPORT_STATISTIC_ID)

    assert rows[0]["start"] == CONTRACT_START.timestamp()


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
        StatisticMetaData(
            mean_type=StatisticMeanType.NONE,
            has_sum=True,
            name=None,
            source=DOMAIN,
            statistic_id=IMPORT_STATISTIC_ID,
            unit_class=None,
            unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        ),
        [StatisticData(start=previous_row, sum=SUM_BEFORE)],
    )

    await _setup(hass, mock_config_entry)

    rows: list[StatisticsRow] = await _statistics(hass, IMPORT_STATISTIC_ID)
    first_daily_value: float = fake_api.profile_responses[("002", "", "2026-05-29", "2026-06-27")][0]["profileValues"][
        0
    ]["value"]

    assert rows[0]["sum"] == pytest.approx(SUM_BEFORE + first_daily_value)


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
    ("statistic_id", "window_key", "added", "subtracted", "name"),
    [
        (
            SEVEN_STATISTIC_ID.format("energy_community_export"),
            SEVEN_EXPORT_WINDOW_KEY,
            GENERATION,
            OVER_COVERAGE,
            f"Statistic energy community export - {SEVEN_EXPORT_DEVICE_NAME}",
        ),
        (
            SEVEN_IMPORT_STATISTIC_ID.format("energy_community_import"),
            SEVEN_IMPORT_WINDOW_KEY,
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
    added: str,
    subtracted: str | None,
    name: str,
) -> None:
    """Test that the energy community statistics have the last 30 days, the newest days with hourly values."""
    await _setup(hass, mock_config_entry)

    rows: list[StatisticsRow] = await _statistics(hass, statistic_id)
    metadata: dict[str, tuple[int, StatisticMetaData]] = await get_instance(hass).async_add_executor_job(
        lambda: get_metadata(hass, statistic_ids={statistic_id}),
    )

    rows_per_day: Counter[date] = _rows_per_day(rows)

    assert len(rows_per_day) == STATISTICS_DAYS
    assert {day for day, count in rows_per_day.items() if count == HOURS_PER_DAY} == set(FIRST_UPDATE_HOURLY_DAYS)
    assert {count for day, count in rows_per_day.items() if day not in FIRST_UPDATE_HOURLY_DAYS} == {1}
    assert rows[-1]["sum"] == pytest.approx(
        _type_sum(fake_api, window_key, added) - (_type_sum(fake_api, window_key, subtracted) if subtracted else 0.0),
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
    rows_per_day: Counter[date] = _rows_per_day(rows)

    assert {day for day, count in rows_per_day.items() if count == HOURS_PER_DAY} == set(ENERGY_COMMUNITY_HOURLY_DAYS)
    assert {count for day, count in rows_per_day.items() if day not in ENERGY_COMMUNITY_HOURLY_DAYS} == {1}
    assert rows[-1]["sum"] == pytest.approx(
        _type_sum(fake_api, SEVEN_EXPORT_WINDOW_KEY, GENERATION)
        - _type_sum(fake_api, SEVEN_EXPORT_WINDOW_KEY, OVER_COVERAGE),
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
    ("statistic_id", "total_statistic_id", "share_statistic_ids", "name"),
    [
        (
            SUPPLIER_EXPORT_STATISTIC_ID,
            EXPORT_STATISTIC_ID,
            [SEVEN_STATISTIC_ID.format("energy_community_export"), SECOND_EXPORT_STATISTIC_ID],
            "Statistic supplier export - Photovoltaik (11111111)",
        ),
        (
            SUPPLIER_IMPORT_STATISTIC_ID,
            IMPORT_STATISTIC_ID,
            [SEVEN_IMPORT_STATISTIC_ID.format("energy_community_import"), SECOND_IMPORT_STATISTIC_ID],
            "Statistic supplier import - Haushalt (11111112)",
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
    name: str,
) -> None:
    """Test that the supplier statistic of a meter point is its energy minus the energy community shares.

    The days of all statistics of a meter point are loaded together, so the supplier has the same hourly days.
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

    rows_per_day: Counter[date] = _rows_per_day(rows)

    assert len(rows_per_day) == STATISTICS_DAYS
    assert {day for day, count in rows_per_day.items() if count == HOURS_PER_DAY} == set(FIRST_UPDATE_HOURLY_DAYS)
    assert {count for day, count in rows_per_day.items() if day not in FIRST_UPDATE_HOURLY_DAYS} == {1}
    assert rows[-1]["sum"] == pytest.approx(_last_sum(total) - sum(_last_sum(share) for share in shares))
    assert metadata[statistic_id][1]["name"] == name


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
    ("entry_options", "expected"),
    [
        ({CONF_SHOW_REVOKED_ENERGY_COMMUNITIES: True}, {REVOKED_STATISTIC_ID}),
        ({CONF_SHOW_REVOKED_ENERGY_COMMUNITIES: False}, set()),
    ],
    ids=["revoked_shown", "revoked_hidden"],
)
@pytest.mark.usefixtures("mock_portal")
async def test_statistics_revoked_energy_community(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    expected: set[str],
) -> None:
    """Test that a revoked energy community only has statistics if revoked energy communities are shown."""
    await _setup(hass, mock_config_entry)

    metadata: dict[str, tuple[int, StatisticMetaData]] = await get_instance(hass).async_add_executor_job(
        lambda: get_metadata(hass, statistic_ids={REVOKED_STATISTIC_ID}),
    )

    assert set(metadata) == expected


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
        StatisticMetaData(
            mean_type=StatisticMeanType.NONE,
            has_sum=True,
            name=None,
            source=DOMAIN,
            statistic_id=statistic_id,
            unit_class=None,
            unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        ),
        statistics,
    )


@pytest.mark.parametrize("entry_options", [{CONF_IMPORT_STATISTICS_HISTORY: True}], ids=["history"])
@pytest.mark.parametrize(
    ("statistic_id", "window_key", "history_key", "days"),
    [
        (EXPORT_STATISTIC_ID, EXPORT_WINDOW_KEY, EXPORT_HISTORY_KEY, EXPORT_HISTORY_DAYS),
        (IMPORT_STATISTIC_ID, IMPORT_WINDOW_KEY, IMPORT_HISTORY_KEY, IMPORT_HISTORY_DAYS),
    ],
    ids=["export", "import"],
)
@pytest.mark.usefixtures("mock_portal")
async def test_statistics_history_first_update(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_api: FakeNetzOOEeServiceAPI,
    statistic_id: str,
    window_key: ProfileRequestKey,
    history_key: ProfileRequestKey,
    days: int,
) -> None:
    """Test that with the history the first update adds the daily values of the 30 days before the last 30 days.

    The sums of the last 30 days are raised by the energy of the added days, a day without a value is left out.
    """
    await _setup(hass, mock_config_entry)

    rows: list[StatisticsRow] = await _statistics(hass, statistic_id, start=HISTORY_START)
    rows_per_day: Counter[date] = _rows_per_day(rows)

    assert rows[0]["start"] == HISTORY_START.timestamp()
    assert len(rows_per_day) == days
    assert {count for day, count in rows_per_day.items() if day < WINDOW_START.date()} == {1}
    assert _last_sum(rows) == pytest.approx(_daily_sum(fake_api, window_key) + _daily_sum(fake_api, history_key))


@pytest.mark.parametrize("entry_options", [{CONF_IMPORT_STATISTICS_HISTORY: True}], ids=["history"])
@pytest.mark.parametrize(
    ("supplier_id", "total_id", "share_ids"),
    [
        (
            SUPPLIER_EXPORT_STATISTIC_ID,
            EXPORT_STATISTIC_ID,
            [SEVEN_STATISTIC_ID.format("energy_community_export"), SECOND_EXPORT_STATISTIC_ID],
        ),
        (
            SUPPLIER_IMPORT_STATISTIC_ID,
            IMPORT_STATISTIC_ID,
            [SEVEN_IMPORT_STATISTIC_ID.format("energy_community_import"), SECOND_IMPORT_STATISTIC_ID],
        ),
    ],
    ids=["export", "import"],
)
@pytest.mark.usefixtures("mock_portal")
async def test_statistics_history_supplier(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    supplier_id: str,
    total_id: str,
    share_ids: list[str],
) -> None:
    """Test that the supplier gets the energy of the meter point minus the shares on the added days."""
    await _setup(hass, mock_config_entry)

    supplier_rows: list[StatisticsRow] = await _statistics(hass, supplier_id, start=HISTORY_START)
    added_days: list[StatisticsRow] = [row for row in supplier_rows if row["start"] < WINDOW_START.timestamp()]
    total_rows: list[StatisticsRow] = await _statistics(hass, total_id, start=HISTORY_START)

    assert supplier_rows[0]["start"] == HISTORY_START.timestamp()
    assert _last_sum(added_days) == pytest.approx(
        _last_sum([row for row in total_rows if row["start"] < WINDOW_START.timestamp()])
        - sum([_last_sum(await _history_rows(hass, share_id)) for share_id in share_ids]),
    )


async def _history_rows(hass: HomeAssistant, statistic_id: str, /) -> list[StatisticsRow]:
    """Return the statistics rows of the days before the last 30 days."""
    rows: list[StatisticsRow] = await _statistics(hass, statistic_id, start=HISTORY_START)
    return [row for row in rows if row["start"] < WINDOW_START.timestamp()]


@pytest.mark.parametrize("entry_options", [{CONF_IMPORT_STATISTICS_HISTORY: True}], ids=["history"])
@pytest.mark.parametrize(
    ("statistic_id", "keys"),
    [
        (EXPORT_STATISTIC_ID, [EXPORT_WINDOW_KEY, EXPORT_HISTORY_KEY, SECOND_EXPORT_HISTORY_KEY]),
        (IMPORT_STATISTIC_ID, [IMPORT_WINDOW_KEY, IMPORT_HISTORY_KEY, SECOND_IMPORT_HISTORY_KEY]),
    ],
    ids=["export", "import"],
)
@pytest.mark.usefixtures("mock_portal")
async def test_statistics_history_next_update(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_api: FakeNetzOOEeServiceAPI,
    freezer: FrozenDateTimeFactory,
    statistic_id: str,
    keys: list[ProfileRequestKey],
) -> None:
    """Test that the next update adds the 30 days before the added days and raises the later sums again."""
    await _setup(hass, mock_config_entry)
    await _next_update(hass, freezer, fake_api)

    rows: list[StatisticsRow] = await _statistics(hass, statistic_id, start=SECOND_HISTORY_START)

    assert rows[0]["start"] == SECOND_HISTORY_START.timestamp()
    assert _last_sum(rows) == pytest.approx(sum([_daily_sum(fake_api, key) for key in keys]))


@pytest.mark.parametrize("entry_options", [{CONF_IMPORT_STATISTICS_HISTORY: True}], ids=["history"])
@pytest.mark.parametrize(
    ("statistic_id", "hourly_days"),
    [
        (EXPORT_STATISTIC_ID, HISTORY_HOURLY_DAYS),
        (IMPORT_STATISTIC_ID, HISTORY_HOURLY_DAYS),
        (SUPPLIER_EXPORT_STATISTIC_ID, HISTORY_HOURLY_DAYS),
        (SUPPLIER_IMPORT_STATISTIC_ID, HISTORY_HOURLY_SUPPLIER_IMPORT_DAYS),
    ],
    ids=["export", "import", "supplier_export", "supplier_import"],
)
@pytest.mark.usefixtures("mock_portal")
async def test_statistics_history_hourly_values(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_api: FakeNetzOOEeServiceAPI,
    freezer: FrozenDateTimeFactory,
    statistic_id: str,
    hourly_days: list[date],
) -> None:
    """Test that the added days get hourly values when the last 30 days have them, the newest days first.

    The supplier gets them on a day when the meter point and all shares have them. The added days keep their energy.
    """
    _preload_all_hourly_statistics(hass, fake_api)
    await async_wait_recording_done(hass)

    await _setup(hass, mock_config_entry)
    energy: float = _energy(await _history_rows(hass, statistic_id))
    await _next_update(hass, freezer, fake_api)

    rows: list[StatisticsRow] = await _history_rows(hass, statistic_id)

    assert {day for day, count in _rows_per_day(rows).items() if count == HOURS_PER_DAY} == set(hourly_days)
    assert _energy(rows) == pytest.approx(energy)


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


def _energy(rows: list[StatisticsRow], /) -> float:
    """Return the energy of the statistics rows."""
    return sum(row["change"] or 0.0 for row in rows)


@pytest.mark.parametrize("entry_options", [{CONF_IMPORT_STATISTICS_HISTORY: True}], ids=["history"])
@pytest.mark.usefixtures("mock_portal")
async def test_statistics_history_supplier_waits_for_older_days(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Test that the supplier only gets days before its first day when the meter point and the shares have them."""
    async_add_external_statistics(
        hass,
        StatisticMetaData(
            mean_type=StatisticMeanType.NONE,
            has_sum=True,
            name=None,
            source=DOMAIN,
            statistic_id=SUPPLIER_EXPORT_STATISTIC_ID,
            unit_class=None,
            unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        ),
        [StatisticData(start=SUPPLIER_ROW_BEFORE, sum=SUM_BEFORE)],
    )

    await _setup(hass, mock_config_entry)

    rows: list[StatisticsRow] = await _statistics(hass, SUPPLIER_EXPORT_STATISTIC_ID, start=SUPPLIER_ROW_BEFORE)

    assert [row["start"] for row in rows if row["start"] < WINDOW_START.timestamp()] == [
        SUPPLIER_ROW_BEFORE.timestamp(),
    ]


@pytest.mark.parametrize("entry_options", [{CONF_IMPORT_STATISTICS_HISTORY: True}], ids=["history"])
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
    await _setup(hass, mock_config_entry)
    await async_block_recorder(hass, RECORDER_BLOCK_SECONDS)

    await _start_update(hass, freezer, fake_api)
    await _start_update(hass, freezer, fake_api)
    await async_wait_recording_done(hass)

    rows: list[StatisticsRow] = await _statistics(hass, EXPORT_STATISTIC_ID, start=THIRD_HISTORY_START)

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
    await async_block_recorder(hass, RECORDER_BLOCK_SECONDS)
    # During the start, the recorder has the events of the other integrations in its queue.
    hass.states.async_set(QUEUED_ENTITY_ID, "on")

    await setup_integration(hass, mock_config_entry)
    states: dict[str, list[State | dict[str, Any]]] = await get_instance(hass).async_add_executor_job(
        partial(get_significant_states, hass, dt_util.utcnow() - timedelta(hours=1), entity_ids=[QUEUED_ENTITY_ID])
    )

    assert mock_config_entry.state is ConfigEntryState.LOADED
    assert not states


@pytest.mark.parametrize("entry_options", [{CONF_IMPORT_STATISTICS_HISTORY: True}], ids=["history"])
@pytest.mark.usefixtures("mock_portal")
async def test_statistics_history_without_quarter_hours(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_api: FakeNetzOOEeServiceAPI,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Test that an added day without quarter-hour values of the portal keeps its daily value at midnight.

    E.g. the first months of a meter point only have daily values.
    """
    _preload_all_hourly_statistics(hass, fake_api)
    await async_wait_recording_done(hass)

    for key in NO_QUARTER_HOURS_KEYS:
        fake_api.profile_responses[key] = [{**item, "profileValues": []} for item in fake_api.profile_responses[key]]

    await _setup(hass, mock_config_entry)
    energies: dict[date, float] = _daily_energies(await _history_rows(hass, EXPORT_STATISTIC_ID))
    await _next_update(hass, freezer, fake_api)

    rows: list[StatisticsRow] = await _history_rows(hass, EXPORT_STATISTIC_ID)

    assert {day for day, count in _rows_per_day(rows).items() if count == HOURS_PER_DAY} == set(HISTORY_HOURLY_DAYS)
    assert _daily_energies(rows) == pytest.approx(energies)


def _daily_energies(rows: list[StatisticsRow], /) -> dict[date, float]:
    """Return the energy of every local day of the statistics rows, the first row has no energy."""
    energies: dict[date, float] = defaultdict(float)

    for row in rows[1:]:
        energies[dt_util.utc_from_timestamp(row["start"]).astimezone(VIENNA).date()] += row["change"] or 0.0

    return dict(energies)


@pytest.mark.parametrize("entry_options", [{CONF_IMPORT_STATISTICS_HISTORY: True}], ids=["history"])
@pytest.mark.usefixtures("mock_portal")
async def test_statistics_history_supplier_last_days_with_older_days(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_api: FakeNetzOOEeServiceAPI,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Test that the supplier gets the last 30 days also when an older day of a share is not loaded yet."""
    _preload_all_hourly_statistics(hass, fake_api)
    await async_wait_recording_done(hass)
    await _setup(hass, mock_config_entry)
    get_instance(hass).async_clear_statistics([SUPPLIER_IMPORT_STATISTIC_ID])
    await async_wait_recording_done(hass)
    await _next_update(hass, freezer, fake_api)

    rows: list[StatisticsRow] = await _statistics(hass, SUPPLIER_IMPORT_STATISTIC_ID)

    assert set(_rows_per_day(rows)) >= set(_rows_per_day(await _statistics(hass, IMPORT_STATISTIC_ID)))
