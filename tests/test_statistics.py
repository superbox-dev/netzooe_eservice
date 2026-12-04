# Copyright 2026 Michael Hacker
# SPDX-License-Identifier: Apache-2.0
"""Tests for the statistics of the meter points for the energy dashboard."""

from __future__ import annotations

import copy
from collections import Counter
from datetime import date
from datetime import datetime
from http import HTTPStatus
from typing import TYPE_CHECKING
from typing import Any
from typing import Final

import pytest
from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.models import StatisticData
from homeassistant.components.recorder.models import StatisticMeanType
from homeassistant.components.recorder.models import StatisticMetaData
from homeassistant.components.recorder.statistics import async_add_external_statistics
from homeassistant.components.recorder.statistics import get_metadata
from homeassistant.components.recorder.statistics import statistics_during_period
from homeassistant.config_entries import SOURCE_REAUTH
from homeassistant.const import UnitOfEnergy
from homeassistant.util import dt as dt_util
from pytest_homeassistant.components.recorder.common import async_wait_recording_done
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMockResponse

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
from tests.test_statistics_data import EXPORT_STATISTIC_ID
from tests.test_statistics_data import EXPORT_WINDOW_KEY
from tests.test_statistics_data import FIRST_UPDATE_HOURLY_DAYS
from tests.test_statistics_data import GENERATION
from tests.test_statistics_data import HOURS_PER_DAY
from tests.test_statistics_data import HOUSEHOLD_MPAN
from tests.test_statistics_data import IMPORT_STATISTIC_ID
from tests.test_statistics_data import IMPORT_WINDOW_KEY
from tests.test_statistics_data import LAST_COMPLETE_DAY
from tests.test_statistics_data import MPAN_1
from tests.test_statistics_data import OVER_COVERAGE
from tests.test_statistics_data import OWN_COVERAGE
from tests.test_statistics_data import REVOKED_STATISTIC_ID
from tests.test_statistics_data import SECOND_ENERGY_COMMUNITY_CODE
from tests.test_statistics_data import SECOND_EXPORT_STATISTIC_ID
from tests.test_statistics_data import SECOND_IMPORT_STATISTIC_ID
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


async def _statistics(hass: HomeAssistant, statistic_id: str, /) -> list[StatisticsRow]:
    """Return the hourly statistics rows of the last 30 days."""
    rows: dict[str, list[StatisticsRow]] = await get_instance(hass).async_add_executor_job(
        statistics_during_period,
        hass,
        WINDOW_START,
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


def _add_hourly_statistics(
    hass: HomeAssistant,
    fake_api: FakeNetzOOEeServiceAPI,
    statistic_id: str,
    key: ProfileRequestKey,
    /,
) -> None:
    """Add hourly statistics of a meter point whose days match the daily values, the value in the last hour."""
    statistics: list[StatisticData] = []
    total: float = 0.0

    for value in fake_api.profile_responses[key][0]["profileValues"]:
        # The time zone of Home Assistant is only set with the integration, so the days are in that of the portal.
        local_day: date = datetime.fromisoformat(value["datetime"]).astimezone(VIENNA).date()
        day: datetime = datetime(local_day.year, local_day.month, local_day.day, tzinfo=VIENNA)
        statistics += [StatisticData(start=day.replace(hour=hour), sum=total) for hour in range(HOURS_PER_DAY - 1)]
        total += value["value"]
        statistics.append(StatisticData(start=day.replace(hour=HOURS_PER_DAY - 1), sum=total))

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
            ("002", "", "2026-05-29", "2026-06-27"),
            [date(2026, 6, 27)],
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
    """Test that the first import writes all 30 days, the first 10 requested and the newest day with hourly values.

    The other days have their daily value at midnight, the meter points share the 10 requests of an update.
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
    # The second daily value of the window is the changed day.
    assert (
        dt_util.parse_datetime(window[0]["profileValues"][1]["datetime"], raise_on_error=True)
        .astimezone(
            VIENNA,
        )
        .date()
        == CHANGED_DAY
    )
    window[0]["profileValues"][1]["value"] += 1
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
    """Test that the energy community statistics have the daily values of the last 30 days.

    The meter points use the requests of single days of the first update.
    """
    await _setup(hass, mock_config_entry)

    rows: list[StatisticsRow] = await _statistics(hass, statistic_id)
    metadata: dict[str, tuple[int, StatisticMetaData]] = await get_instance(hass).async_add_executor_job(
        lambda: get_metadata(hass, statistic_ids={statistic_id}),
    )

    assert set(_rows_per_day(rows).values()) == {1}
    assert len(rows) == STATISTICS_DAYS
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

    assert rows[-1]["start"] == LAST_COMPLETE_DAY.timestamp()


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

    The energy communities have only daily values in the first update, so the supplier has them as well.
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

    assert set(_rows_per_day(rows).values()) == {1}
    assert len(rows) == STATISTICS_DAYS
    assert rows[-1]["sum"] == pytest.approx(_last_sum(total) - sum(_last_sum(share) for share in shares))
    assert metadata[statistic_id][1]["name"] == name


@pytest.mark.usefixtures("mock_portal")
async def test_statistics_supplier_hourly_values(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_api: FakeNetzOOEeServiceAPI,
) -> None:
    """Test that the supplier has hourly values on the days the meter point and the energy communities have them.

    The meter points already have hourly statistics, so the energy communities get the requests of single days. The
    photovoltaics meter point only has the energy community 7Energy.
    """
    _add_hourly_statistics(hass, fake_api, EXPORT_STATISTIC_ID, EXPORT_WINDOW_KEY)
    _add_hourly_statistics(hass, fake_api, IMPORT_STATISTIC_ID, IMPORT_WINDOW_KEY)
    pod_detail: dict[str, Any] = copy.deepcopy(fake_api.account.pod_details[MPAN_1])
    pod_detail["energyCommunityData"]["timeslices"] = [
        timeslice
        for timeslice in pod_detail["energyCommunityData"]["timeslices"]
        if SECOND_ENERGY_COMMUNITY_CODE not in timeslice["energyCommunityId"]
    ]
    fake_api.aioclient_mock.clear_requests()
    fake_api.register_auth_request()
    fake_api.register_requests(pod_details={MPAN_1: pod_detail})

    await _setup(hass, mock_config_entry)

    rows: list[StatisticsRow] = await _statistics(hass, SUPPLIER_EXPORT_STATISTIC_ID)
    total: list[StatisticsRow] = await _statistics(hass, EXPORT_STATISTIC_ID)
    share: list[StatisticsRow] = await _statistics(hass, SEVEN_STATISTIC_ID.format("energy_community_export"))
    rows_per_day: Counter[date] = _rows_per_day(rows)

    assert {day for day, count in rows_per_day.items() if count == HOURS_PER_DAY} == set(ENERGY_COMMUNITY_HOURLY_DAYS)
    assert {count for day, count in rows_per_day.items() if day not in ENERGY_COMMUNITY_HOURLY_DAYS} == {1}
    assert rows[-1]["sum"] == pytest.approx(_last_sum(total) - _last_sum(share))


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
