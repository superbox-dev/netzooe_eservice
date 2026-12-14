# Copyright 2026 Michael Hacker
# SPDX-License-Identifier: Apache-2.0
"""Tests for the data update coordinator."""

from __future__ import annotations

import asyncio
import logging
from copy import deepcopy
from datetime import date
from datetime import datetime
from datetime import timedelta
from http import HTTPStatus
from typing import TYPE_CHECKING
from typing import Any
from typing import Final

import pytest
from homeassistant.config_entries import SOURCE_REAUTH
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.const import STATE_UNKNOWN
from homeassistant.helpers import device_registry as dr
from homeassistant.setup import async_setup_component
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMockResponse

from custom_components.netzooe_eservice.const import CONF_INCLUDE_INACTIVE_CONTRACT_ACCOUNT_DATA
from custom_components.netzooe_eservice.const import CONF_SHOW_INACTIVE_METER_POINTS
from custom_components.netzooe_eservice.const import CONF_SHOW_REVOKED_ENERGY_COMMUNITIES
from custom_components.netzooe_eservice.const import DOMAIN
from custom_components.netzooe_eservice.const import SCAN_INTERVAL
from custom_components.netzooe_eservice.const import SCAN_INTERVAL_FULL
from tests import next_update
from tests import setup_integration
from tests.conftest import profile_request_keys
from tests.const import CONTRIBUTION_FACTOR_ENTITY_ID
from tests.const import INACTIVE_METER_POINTS
from tests.const import MPAN_1
from tests.const import NOW
from tests.const import PROFILE_URL
from tests.const import SEVEN_ENERGY
from tests.const import WSEG
from tests.test_coordinator_data import ACTIVE_CONTRACT_PROFILE_KEYS
from tests.test_coordinator_data import ALL_DATA_LAST_DAYS_PROFILE_KEYS
from tests.test_coordinator_data import DST_END
from tests.test_coordinator_data import ENERGY_COMMUNITY_EXPORT_ENTITY_ID
from tests.test_coordinator_data import FREQUENT_UPDATES_DISABLED
from tests.test_coordinator_data import FREQUENT_UPDATES_ENABLED
from tests.test_coordinator_data import HISTORY_PROFILE_KEYS
from tests.test_coordinator_data import HOUSEHOLD_METER_POINT
from tests.test_coordinator_data import INACTIVE_METER_POINT
from tests.test_coordinator_data import LAST_DAYS_PROFILE_KEYS
from tests.test_coordinator_data import LAST_MONTH_CUTOFF_NOW
from tests.test_coordinator_data import LAST_MONTH_ENTITY_ID
from tests.test_coordinator_data import LAST_MONTH_PROFILE_RESPONSES
from tests.test_coordinator_data import MORNING
from tests.test_coordinator_data import NEWEST_DAYS_PROFILE_KEYS
from tests.test_coordinator_data import OTHER_ENERGY_COMMUNITY_EXPORT_ENTITY_ID
from tests.test_coordinator_data import PROFILE_DATA_AVAILABLE_TO_ENTITY_ID
from tests.test_coordinator_data import REPEATED_PROFILE_KEYS
from tests.test_coordinator_data import STATISTICS_PROFILE_KEYS
from tests.test_coordinator_data import STATUS_ENTITY_ID
from tests.test_coordinator_data import SUPPLIER_ENTITY_ID
from tests.test_coordinator_data import TOTAL_EXPORT_ENTITY_ID
from tests.test_coordinator_data import VIENNA

if TYPE_CHECKING:
    from freezegun.api import FrozenDateTimeFactory
    from homeassistant.core import HomeAssistant
    from homeassistant.core import State
    from pytest_homeassistant.common import MockConfigEntry
    from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker
    from yarl import URL

    from tests.conftest import FakeNetzOOEeServiceAPI
    from tests.conftest import ProfileRequestKey


pytestmark: Final = pytest.mark.freeze_time(NOW)


def _pod_detail_requested(aioclient_mock: AiohttpClientMocker) -> bool:
    """Return whether the details of a meter point were requested."""
    return any("/dashboard/podDetail/" in str(url) for _method, url, _data, _headers in aioclient_mock.mock_calls)


def _state(hass: HomeAssistant, entity_id: str) -> str:
    """Return the state of an entity."""
    state: State | None = hass.states.get(entity_id)
    assert state is not None
    return state.state


def _contribution_factor(hass: HomeAssistant) -> str:
    """Return the state of the contribution factor sensor."""
    return _state(hass, CONTRIBUTION_FACTOR_ENTITY_ID)


def _status_valid_from(hass: HomeAssistant) -> str:
    """Return the `valid_from` attribute of the status sensor."""
    state: State | None = hass.states.get(STATUS_ENTITY_ID)
    assert state is not None
    return state.attributes["valid_from"]


def _consents_with(fake_api: FakeNetzOOEeServiceAPI, changes: dict[str, Any]) -> list[dict[str, Any]]:
    """Return the consents with the given changes to the consent of the energy community CC100087."""
    return [
        consent | changes if consent["contributionPercentage"] == "93" else consent
        for consent in fake_api.account.consents
    ]


def _pod_detail_with_contract(pod_detail: dict[str, Any], changes: dict[str, Any]) -> dict[str, Any]:
    """Return a copy of the meter point details with the given changes to its contract."""
    changed: dict[str, Any] = deepcopy(pod_detail)
    changed["contracts"][0].update(changes)
    return changed


def _measured_pod_detail(pod_detail: dict[str, Any], changes: dict[str, Any], /) -> dict[str, Any]:
    """Return a copy of the meter point details without a synthetic load profile and with the given changes."""
    return {key: value for key, value in pod_detail.items() if key != "synthProfile"} | changes


def _register_consents_update(
    fake_api: FakeNetzOOEeServiceAPI,
    /,
    *,
    consents: list[dict[str, Any]] | None = None,
    status: int = 200,
) -> None:
    """Replace the registered requests with the ones of an update that only fetches the consents."""
    fake_api.aioclient_mock.clear_requests()
    fake_api.register_auth_request()
    fake_api.register_session_request()
    fake_api.register_consents_request(consents=consents, status=status)


def _register_full_update(
    fake_api: FakeNetzOOEeServiceAPI,
    /,
    *,
    consents: list[dict[str, Any]] | None = None,
    pod_details: dict[str, dict[str, Any]] | None = None,
) -> None:
    """Replace the registered requests with the ones of a full update."""
    fake_api.aioclient_mock.clear_requests()
    fake_api.register_auth_request()
    fake_api.register_requests(consents=consents, pod_details=pod_details)


async def test_setup_api_error_retries_setup(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_api: FakeNetzOOEeServiceAPI,
) -> None:
    """Test that an API error on the dashboard request retries the setup."""
    fake_api.register_auth_request()
    fake_api.register_session_request()
    fake_api.register_consents_request()
    fake_api.register_dashboard_request(status=500)

    mock_config_entry.add_to_hass(hass)

    assert not await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()

    assert mock_config_entry.state is ConfigEntryState.SETUP_RETRY
    assert mock_config_entry.error_reason_translation_key == "update_failed"


async def test_first_update_api_error_retries_setup(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_api: FakeNetzOOEeServiceAPI,
) -> None:
    """Test that an API error on the first update retries the setup."""
    fake_api.register_auth_request()
    fake_api.register_session_request()
    fake_api.register_dashboard_request()
    fake_api.register_consents_request(status=500)

    mock_config_entry.add_to_hass(hass)

    assert not await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()

    assert mock_config_entry.state is ConfigEntryState.SETUP_RETRY
    assert mock_config_entry.error_reason_translation_key == "update_failed"


async def test_first_update_authentication_error_starts_reauth(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_api: FakeNetzOOEeServiceAPI,
) -> None:
    """Test that rejected credentials on the first update fail the setup and start the reauth flow."""
    fake_api.register_auth_request(credentials_rejected=True)
    fake_api.register_requests()

    mock_config_entry.add_to_hass(hass)

    assert not await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()

    assert mock_config_entry.state is ConfigEntryState.SETUP_ERROR
    assert mock_config_entry.error_reason_translation_key == "authentication_error"
    assert [
        (flow["step_id"], flow["handler"], flow["context"].get("source"), flow["context"].get("entry_id"))
        for flow in hass.config_entries.flow.async_progress()
    ] == [("reauth_confirm", DOMAIN, SOURCE_REAUTH, mock_config_entry.entry_id)]


@pytest.mark.parametrize("entry_options", [FREQUENT_UPDATES_DISABLED], ids=["frequent_updates_disabled"])
@pytest.mark.usefixtures("entity_registry_enabled_by_default", "init_integration")
async def test_full_update_api_error_keeps_data(
    hass: HomeAssistant,
    fake_api: FakeNetzOOEeServiceAPI,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Test that an API error on a full update keeps the previous data."""
    _register_consents_update(fake_api, status=500)
    await next_update(hass, freezer)

    assert _contribution_factor(hass) == "93"
    assert "Update failed, using cached data" in caplog.text


@pytest.mark.parametrize("entry_options", [FREQUENT_UPDATES_ENABLED], ids=["frequent_updates_enabled"])
@pytest.mark.usefixtures("entity_registry_enabled_by_default", "init_integration")
async def test_frequent_updates_only_refresh_energy_community_data(
    hass: HomeAssistant,
    fake_api: FakeNetzOOEeServiceAPI,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Test that frequent updates only refresh the consents."""
    assert _contribution_factor(hass) == "93"
    assert _status_valid_from(hass) == "2026-01-26"

    _register_consents_update(
        fake_api,
        consents=_consents_with(
            fake_api,
            {"contributionPercentage": "50", "validThrough": {"from": "2026-06-01", "to": "9999-12-31"}},
        ),
    )
    await next_update(hass, freezer, interval=SCAN_INTERVAL)

    assert _contribution_factor(hass) == "50"
    assert _status_valid_from(hass) == "2026-06-01"
    assert not _pod_detail_requested(fake_api.aioclient_mock)


@pytest.mark.parametrize("entry_options", [FREQUENT_UPDATES_ENABLED], ids=["frequent_updates_enabled"])
@pytest.mark.usefixtures("init_integration")
async def test_frequent_updates_full_update_after_full_scan_interval(
    hass: HomeAssistant,
    fake_api: FakeNetzOOEeServiceAPI,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Test that frequent updates do a full update after the full scan interval, but not before."""
    _register_full_update(fake_api)
    # The last update before the full scan interval only fetches the consents.
    await next_update(hass, freezer, interval=SCAN_INTERVAL_FULL - SCAN_INTERVAL)

    assert not _pod_detail_requested(fake_api.aioclient_mock)

    _register_full_update(fake_api)
    await next_update(hass, freezer, interval=SCAN_INTERVAL)

    assert _pod_detail_requested(fake_api.aioclient_mock)


@pytest.mark.parametrize("entry_options", [FREQUENT_UPDATES_DISABLED], ids=["frequent_updates_disabled"])
@pytest.mark.usefixtures("entity_registry_enabled_by_default", "init_integration")
async def test_without_frequent_updates_always_full_update(
    hass: HomeAssistant,
    fake_api: FakeNetzOOEeServiceAPI,
) -> None:
    """Test that without frequent updates every update is a full update, also a requested one."""
    # The last full update was just now, with frequent updates this update would only fetch the consents.
    _register_full_update(fake_api)
    await async_setup_component(hass, "homeassistant", {})
    await hass.services.async_call(
        "homeassistant",
        "update_entity",
        {ATTR_ENTITY_ID: TOTAL_EXPORT_ENTITY_ID},
        blocking=True,
    )

    assert _pod_detail_requested(fake_api.aioclient_mock)


@pytest.mark.parametrize("entry_options", [FREQUENT_UPDATES_ENABLED], ids=["frequent_updates_enabled"])
@pytest.mark.usefixtures("entity_registry_enabled_by_default", "init_integration")
async def test_energy_community_update_api_error_keeps_data(
    hass: HomeAssistant,
    fake_api: FakeNetzOOEeServiceAPI,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Test that an API error on a frequent update keeps the previous data."""
    _register_consents_update(fake_api, status=500)
    await next_update(hass, freezer, interval=SCAN_INTERVAL)

    assert _contribution_factor(hass) == "93"
    assert "Update failed, using cached data" in caplog.text


@pytest.mark.parametrize(
    ("entry_options", "update_interval"),
    [
        (FREQUENT_UPDATES_ENABLED, SCAN_INTERVAL),
        (FREQUENT_UPDATES_DISABLED, SCAN_INTERVAL_FULL),
    ],
    ids=["frequent_updates_enabled", "frequent_updates_disabled"],
)
@pytest.mark.usefixtures("init_integration")
async def test_update_interval(
    hass: HomeAssistant,
    fake_api: FakeNetzOOEeServiceAPI,
    freezer: FrozenDateTimeFactory,
    update_interval: timedelta,
) -> None:
    """Test that the next update runs after the update interval with and without frequent updates."""
    _register_full_update(fake_api)

    await next_update(hass, freezer, interval=update_interval - timedelta(seconds=1))

    assert fake_api.aioclient_mock.call_count == 0

    await next_update(hass, freezer, interval=timedelta(seconds=1))

    assert fake_api.aioclient_mock.call_count > 0


@pytest.mark.parametrize(
    "entry_options",
    [
        {
            CONF_SHOW_REVOKED_ENERGY_COMMUNITIES: True,
            CONF_INCLUDE_INACTIVE_CONTRACT_ACCOUNT_DATA: True,
            CONF_SHOW_INACTIVE_METER_POINTS: True,
        },
    ],
    ids=["revoked_inactive_contracts_inactive_meter_points"],
)
@pytest.mark.usefixtures("init_integration")
async def test_profile_requests(
    fake_api: FakeNetzOOEeServiceAPI,
) -> None:
    """Test that every consumption profile is requested once for the right contract account and time range."""
    assert sorted(profile_request_keys(fake_api.aioclient_mock)) == sorted(
        [
            *(
                fake_api.account.profile_responses.keys()
                - ACTIVE_CONTRACT_PROFILE_KEYS
                - LAST_DAYS_PROFILE_KEYS
                - HISTORY_PROFILE_KEYS
            ),
            *REPEATED_PROFILE_KEYS,
            *ALL_DATA_LAST_DAYS_PROFILE_KEYS,
        ],
    )


@pytest.mark.parametrize(
    "entry_options",
    [{CONF_SHOW_REVOKED_ENERGY_COMMUNITIES: True, CONF_INCLUDE_INACTIVE_CONTRACT_ACCOUNT_DATA: True}],
    ids=["revoked_inactive_contracts"],
)
@pytest.mark.parametrize(
    "expected",
    [
        # Timeslice 2026-01-26 to 2026-06-28: L1/L2 up to the cutoff, complete profile and previous month.
        pytest.param(
            [
                ("001", SEVEN_ENERGY, "2026-01-26", "2026-06-12"),
                ("001", SEVEN_ENERGY, "2026-01-26", "2026-06-28"),
                ("001", SEVEN_ENERGY, "2026-05-01", "2026-05-31"),
                # Statistics: the last 30 days up to yesterday and the quarter-hour values of the newest days.
                ("001", SEVEN_ENERGY, "2026-05-29", "2026-06-27"),
                *(("001", SEVEN_ENERGY, f"2026-06-{day}", f"2026-06-{day}") for day in range(10, 27)),
            ],
            marks=pytest.mark.freeze_time(NOW),
        ),
        # Cutoff in the previous month: only the L1/L2 profile of the previous month ends at the cutoff.
        pytest.param(
            [
                ("001", SEVEN_ENERGY, "2026-01-26", "2026-06-19"),
                ("001", SEVEN_ENERGY, "2026-01-26", "2026-06-28"),
                ("001", SEVEN_ENERGY, "2026-06-01", "2026-06-19"),
                ("001", SEVEN_ENERGY, "2026-06-01", "2026-06-28"),
                # Statistics: the last 30 days up to yesterday.
                ("001", SEVEN_ENERGY, "2026-05-30", "2026-06-28"),
            ],
            marks=pytest.mark.freeze_time(datetime(2026, 7, 5, 12, 0, tzinfo=VIENNA)),
        ),
        # Cutoff one day before the end of the timeslice.
        pytest.param(
            [
                ("001", SEVEN_ENERGY, "2026-01-26", "2026-06-27"),
                ("001", SEVEN_ENERGY, "2026-01-26", "2026-06-28"),
                ("001", SEVEN_ENERGY, "2026-06-01", "2026-06-27"),
                ("001", SEVEN_ENERGY, "2026-06-01", "2026-06-28"),
                # Statistics: the last 30 days up to yesterday.
                ("001", SEVEN_ENERGY, "2026-05-30", "2026-06-28"),
            ],
            marks=pytest.mark.freeze_time(datetime(2026, 7, 13, 12, 0, tzinfo=VIENNA)),
        ),
        # Cutoff on the last day of the timeslice: the L1/L2 profiles are also the complete profiles.
        pytest.param(
            [
                ("001", SEVEN_ENERGY, "2026-01-26", "2026-06-28"),
                ("001", SEVEN_ENERGY, "2026-06-01", "2026-06-28"),
                # Statistics: the last 30 days up to yesterday.
                ("001", SEVEN_ENERGY, "2026-05-30", "2026-06-28"),
            ],
            marks=pytest.mark.freeze_time(datetime(2026, 7, 14, 12, 0, tzinfo=VIENNA)),
        ),
        # Cutoff on the first day of the timeslice.
        pytest.param(
            [
                ("001", SEVEN_ENERGY, "2026-01-26", "2026-01-26"),
                ("001", SEVEN_ENERGY, "2026-01-26", "2026-01-26"),
                ("001", SEVEN_ENERGY, "2026-01-26", "2026-01-31"),
                ("001", SEVEN_ENERGY, "2026-01-26", "2026-06-28"),
                # Statistics: the last 30 days up to yesterday.
                ("001", SEVEN_ENERGY, "2026-01-26", "2026-02-10"),
            ],
            marks=pytest.mark.freeze_time(datetime(2026, 2, 11, 12, 0, tzinfo=VIENNA)),
        ),
        # Cutoff one day before the timeslice: only the complete profiles.
        pytest.param(
            [
                ("001", SEVEN_ENERGY, "2026-01-26", "2026-01-31"),
                ("001", SEVEN_ENERGY, "2026-01-26", "2026-06-28"),
                # Statistics: the last 30 days up to yesterday.
                ("001", SEVEN_ENERGY, "2026-01-26", "2026-02-09"),
            ],
            marks=pytest.mark.freeze_time(datetime(2026, 2, 10, 12, 0, tzinfo=VIENNA)),
        ),
        # Previous month in the previous year, both WSEG timeslices of the meter point limited to their own days.
        pytest.param(
            [
                ("002", WSEG, "2024-05-06", "2024-05-07"),
                ("002", WSEG, "2024-09-10", "2024-12-25"),
                ("002", WSEG, "2024-09-10", "2025-09-30"),
                ("002", WSEG, "2024-12-01", "2024-12-25"),
                ("002", WSEG, "2024-12-01", "2024-12-31"),
                # Statistics: the last 30 days up to yesterday.
                ("002", WSEG, "2024-12-11", "2025-01-09"),
            ],
            marks=pytest.mark.freeze_time(datetime(2025, 1, 10, 12, 0, tzinfo=VIENNA)),
        ),
    ],
    ids=[
        "cutoff_in_timeslice",
        "cutoff_in_previous_month",
        "cutoff_day_before_timeslice_end",
        "cutoff_on_timeslice_end",
        "cutoff_on_timeslice_start",
        "cutoff_before_timeslice",
        "previous_month_in_previous_year",
    ],
)
@pytest.mark.usefixtures("mock_portal")
async def test_profile_request_time_ranges(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_api: FakeNetzOOEeServiceAPI,
    expected: list[ProfileRequestKey],
) -> None:
    """Test the time ranges of the consumption profile requests of an energy community."""
    # Other dates request other time ranges than the consumption profiles in the responses.
    fake_api.allow_unknown_profile_requests = True

    await setup_integration(hass, mock_config_entry)

    energy_communities: set[tuple[str, str]] = {
        (number, energy_community_id) for number, energy_community_id, *_ in expected
    }
    assert sorted(
        key for key in profile_request_keys(fake_api.aioclient_mock) if key[:2] in energy_communities
    ) == sorted(expected)


@pytest.mark.parametrize(
    ("key", "expected"),
    [
        ("energy_community_export_l2", "100.0"),
        ("supplier_export_l2", "200.0"),
        ("energy_community_export_l3", "170.0"),
        ("supplier_export_l3", "280.0"),
    ],
    ids=["energy_community_l2", "supplier_l2", "energy_community_l3", "supplier_l3"],
)
@pytest.mark.freeze_time(LAST_MONTH_CUTOFF_NOW)
@pytest.mark.usefixtures("mock_portal")
async def test_last_month_profiles_with_cutoff_in_previous_month(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_api: FakeNetzOOEeServiceAPI,
    key: str,
    expected: str,
) -> None:
    """Test that the L1/L2 sensors of the previous month end at the cutoff and the L1/L2/L3 sensors do not."""
    # The other requests of this date are not in the responses.
    fake_api.allow_unknown_profile_requests = True
    fake_api.profile_responses.update(LAST_MONTH_PROFILE_RESPONSES)

    await setup_integration(hass, mock_config_entry)

    assert _state(hass, LAST_MONTH_ENTITY_ID.format(key)) == expected


@pytest.mark.parametrize(
    ("entry_options", "expected"),
    [
        # All data of the meter points, requested with the contract account of the active contract.
        pytest.param(
            {CONF_INCLUDE_INACTIVE_CONTRACT_ACCOUNT_DATA: True},
            [
                ("001", "", "2023-10-18", "2026-06-27"),
                ("001", "", "2026-05-01", "2026-05-31"),
                ("001", "", "2026-06-27", "2026-06-27"),
                ("002", "", "2023-10-18", "2026-06-27"),
                ("002", "", "2026-05-01", "2026-05-31"),
                ("002", "", "2026-06-27", "2026-06-27"),
                *STATISTICS_PROFILE_KEYS,
                *NEWEST_DAYS_PROFILE_KEYS,
                ("002", "", "2026-05-29", "2026-06-27"),
            ],
            marks=pytest.mark.freeze_time(NOW),
        ),
        # Without the data of inactive contract accounts only the days of the active contracts.
        pytest.param(
            {CONF_INCLUDE_INACTIVE_CONTRACT_ACCOUNT_DATA: False},
            [
                ("001", "", "2023-10-18", "2026-06-27"),
                ("001", "", "2026-05-01", "2026-05-31"),
                ("001", "", "2026-06-27", "2026-06-27"),
                ("002", "", "2026-06-17", "2026-06-27"),
                ("002", "", "2026-06-27", "2026-06-27"),
                *STATISTICS_PROFILE_KEYS,
                *NEWEST_DAYS_PROFILE_KEYS,
                # The statistics also have the days from before the current contract.
                ("002", "", "2026-05-29", "2026-06-27"),
            ],
            marks=pytest.mark.freeze_time(NOW),
        ),
        # Contract change within the previous month: only the part of the month of the active contract.
        pytest.param(
            {CONF_INCLUDE_INACTIVE_CONTRACT_ACCOUNT_DATA: False},
            [
                ("001", "", "2023-10-18", "2026-06-27"),
                ("001", "", "2026-06-01", "2026-06-27"),
                ("001", "", "2026-06-27", "2026-06-27"),
                ("002", "", "2026-06-17", "2026-06-27"),
                ("002", "", "2026-06-17", "2026-06-27"),
                ("002", "", "2026-06-27", "2026-06-27"),
                *STATISTICS_PROFILE_KEYS,
                # The statistics also have the days from before the current contract. The energy communities have no
                # daily values on this date, so the last days of the meter points wait for them.
                ("002", "", "2026-05-29", "2026-06-27"),
            ],
            marks=pytest.mark.freeze_time(datetime(2026, 7, 5, 12, 0, tzinfo=VIENNA)),
        ),
        # Previous month after the last day with data: no request for the previous month.
        pytest.param(
            {CONF_INCLUDE_INACTIVE_CONTRACT_ACCOUNT_DATA: True},
            [
                ("001", "", "2023-10-18", "2026-06-27"),
                ("001", "", "2026-06-27", "2026-06-27"),
                ("002", "", "2023-10-18", "2026-06-27"),
                ("002", "", "2026-06-27", "2026-06-27"),
                *STATISTICS_PROFILE_KEYS,
                # The energy communities have no daily values on this date, so the last days of the meter points wait
                # for them and their history waits for the last days.
                ("002", "", "2026-05-29", "2026-06-27"),
            ],
            marks=pytest.mark.freeze_time(datetime(2026, 9, 1, 12, 0, tzinfo=VIENNA)),
        ),
        # Inactive meter points use the contract account of their last contract.
        pytest.param(
            {CONF_SHOW_INACTIVE_METER_POINTS: True, CONF_INCLUDE_INACTIVE_CONTRACT_ACCOUNT_DATA: True},
            [
                ("001", "", "2023-10-18", "2026-06-27"),
                ("001", "", "2026-05-01", "2026-05-31"),
                ("001", "", "2026-06-27", "2026-06-27"),
                ("002", "", "2023-10-18", "2026-06-27"),
                ("002", "", "2026-05-01", "2026-05-31"),
                ("002", "", "2026-06-27", "2026-06-27"),
                ("005", "", "2026-05-16", "2026-05-31"),
                ("005", "", "2026-05-16", "2026-06-10"),
                ("005", "", "2026-06-10", "2026-06-10"),
                ("006", "", "2025-01-01", "2026-06-01"),
                ("006", "", "2026-05-01", "2026-05-31"),
                ("006", "", "2026-06-01", "2026-06-01"),
                *STATISTICS_PROFILE_KEYS,
                *NEWEST_DAYS_PROFILE_KEYS,
                ("002", "", "2026-05-29", "2026-06-27"),
                # The time range of the statistics is the same as the one of all data.
                ("005", "", "2026-05-16", "2026-06-10"),
                ("006", "", "2026-05-03", "2026-06-01"),
            ],
            marks=pytest.mark.freeze_time(NOW),
        ),
    ],
    ids=[
        "inactive_contracts",
        "active_contracts_only",
        "contract_change_in_previous_month",
        "previous_month_after_last_day",
        "inactive_meter_points",
    ],
)
@pytest.mark.usefixtures("mock_portal")
async def test_meter_point_profile_request_time_ranges(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_api: FakeNetzOOEeServiceAPI,
    expected: list[ProfileRequestKey],
) -> None:
    """Test the time ranges of the L1 profile requests of the meter points."""
    # Other dates request other time ranges than the consumption profiles in the responses.
    fake_api.allow_unknown_profile_requests = True

    await setup_integration(hass, mock_config_entry)

    assert sorted(key for key in profile_request_keys(fake_api.aioclient_mock) if not key[1]) == sorted(expected)


@pytest.mark.parametrize(
    "entry_options",
    [{CONF_INCLUDE_INACTIVE_CONTRACT_ACCOUNT_DATA: False}],
    ids=["active_contracts_only"],
)
@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        # Moved in after the last day with data: only the statistics, they have all days with data.
        (
            {"moveinDate": "2026-07-01T00:00:00"},
            [
                ("001", "", "2026-05-29", "2026-06-27"),
                *(("001", "", f"2026-06-{day}", f"2026-06-{day}") for day in range(10, 27)),
            ],
        ),
        # Moved in within the time range with data.
        (
            {"moveinDate": "2026-06-01T00:00:00"},
            [
                ("001", "", "2026-06-01", "2026-06-27"),
                ("001", "", "2026-06-27", "2026-06-27"),
                # The statistics also have the days from before the contract.
                ("001", "", "2026-05-29", "2026-06-27"),
                *(("001", "", f"2026-06-{day}", f"2026-06-{day}") for day in range(10, 27)),
            ],
        ),
    ],
    ids=["move_in_after_data", "move_in_within_data"],
)
async def test_meter_point_profile_request_time_ranges_of_contract(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_api: FakeNetzOOEeServiceAPI,
    changes: dict[str, Any],
    expected: list[ProfileRequestKey],
) -> None:
    """Test that the L1 profile requests of the sensors are limited to the contract, those of the statistics not."""
    fake_api.allow_unknown_profile_requests = True
    fake_api.register_auth_request()
    fake_api.register_requests(
        pod_details={MPAN_1: _pod_detail_with_contract(fake_api.account.pod_details[MPAN_1], changes)},
    )

    await setup_integration(hass, mock_config_entry)

    assert sorted(
        key for key in profile_request_keys(fake_api.aioclient_mock) if key[0] == "001" and not key[1]
    ) == sorted(expected)


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_meter_point_without_profile_data(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_api: FakeNetzOOEeServiceAPI,
) -> None:
    """Test that a meter point without a time range with profile data requests no L1 profiles."""
    pod_detail: dict[str, Any] = {
        key: value for key, value in fake_api.account.pod_details[MPAN_1].items() if key != "availableTimeRange"
    }
    fake_api.allow_unknown_profile_requests = True
    fake_api.register_auth_request()
    fake_api.register_requests(pod_details={MPAN_1: pod_detail})

    await setup_integration(hass, mock_config_entry)

    assert not [key for key in profile_request_keys(fake_api.aioclient_mock) if key[0] == "001" and not key[1]]
    assert _state(hass, PROFILE_DATA_AVAILABLE_TO_ENTITY_ID) == STATE_UNKNOWN


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_meter_point_with_other_synth_profile_skipped(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_api: FakeNetzOOEeServiceAPI,
) -> None:
    """Test that a meter point that is neither a household nor a photovoltaic system is skipped."""
    fake_api.allow_unknown_profile_requests = True
    fake_api.register_auth_request()
    fake_api.register_requests(
        pod_details={
            HOUSEHOLD_METER_POINT: fake_api.account.pod_details[HOUSEHOLD_METER_POINT] | {"synthProfile": "Gewerbe"},
        },
    )

    await setup_integration(hass, mock_config_entry)

    assert hass.states.get(SUPPLIER_ENTITY_ID) is None
    assert hass.states.get(TOTAL_EXPORT_ENTITY_ID) is not None


@pytest.mark.parametrize(
    ("mpan", "changes", "direction", "expected_name"),
    [
        (
            HOUSEHOLD_METER_POINT,
            {"scaleType": "Netznutzung Ebene 7 gemessen"},
            "import",
            "Netznutzung Ebene 7 gemessen",
        ),
        (
            MPAN_1,
            {"scaleType": "Rücklieferung Lastprofilgemessen SpE7"},
            "export",
            "Rücklieferung Lastprofilgemessen SpE7",
        ),
        (
            HOUSEHOLD_METER_POINT,
            {"synthProfile": None, "scaleType": "Netznutzung Ebene 7 gemessen"},
            "import",
            "Netznutzung Ebene 7 gemessen",
        ),
    ],
    ids=["import", "export", "null"],
)
@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_measured_meter_point(
    hass: HomeAssistant,
    device_registry: dr.DeviceRegistry,
    mock_config_entry: MockConfigEntry,
    fake_api: FakeNetzOOEeServiceAPI,
    mpan: str,
    changes: dict[str, Any],
    direction: str,
    expected_name: str,
) -> None:
    """Test that a meter point without a synthetic load profile uses the energy direction and the scale type."""
    fake_api.register_auth_request()
    fake_api.register_requests(
        pod_details={mpan: _measured_pod_detail(fake_api.account.pod_details[mpan], changes)},
    )

    await setup_integration(hass, mock_config_entry)

    number: str = mpan[-8:]
    names: set[str | None] = {
        device.name for device in dr.async_entries_for_config_entry(device_registry, mock_config_entry.entry_id)
    }
    assert f"{expected_name} ({number})" in names
    assert f"{expected_name}: 7Energy - Bürgerenergiegemeinschaft für erneuerbaren Strom ({number})" in names
    assert float(_state(hass, f"sensor.netzooe_eservice_{mpan.lower()}_{direction}_l1")) > 0
    # The other meter point is loaded as well.
    assert hass.states.get(SUPPLIER_ENTITY_ID) is not None
    assert hass.states.get(TOTAL_EXPORT_ENTITY_ID) is not None


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_measured_meter_point_without_direction_skipped(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_api: FakeNetzOOEeServiceAPI,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Test that only a meter point without a load profile and a direction is skipped, with a single warning."""
    fake_api.allow_unknown_profile_requests = True
    fake_api.register_auth_request()
    fake_api.register_requests(
        pod_details={
            HOUSEHOLD_METER_POINT: _measured_pod_detail(
                fake_api.account.pod_details[HOUSEHOLD_METER_POINT],
                {"generation": None},
            ),
        },
    )

    await setup_integration(hass, mock_config_entry)
    await next_update(hass, freezer)

    assert hass.states.get(SUPPLIER_ENTITY_ID) is None
    assert hass.states.get(TOTAL_EXPORT_ENTITY_ID) is not None
    assert caplog.text.count("Skipping a meter point without a load profile and an energy direction") == 1
    assert HOUSEHOLD_METER_POINT not in "".join(
        record.getMessage()
        for record in caplog.records
        if record.name.startswith("custom_components.netzooe_eservice") and record.levelno >= logging.WARNING
    )


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_meter_point_without_last_readings(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_api: FakeNetzOOEeServiceAPI,
) -> None:
    """Test that the meter reading of a contract without last readings is unknown."""
    pod_detail: dict[str, Any] = deepcopy(fake_api.account.pod_details[MPAN_1])
    del pod_detail["contracts"][0]["lastReadingsResult"]
    fake_api.register_auth_request()
    fake_api.register_requests(pod_details={MPAN_1: pod_detail})

    await setup_integration(hass, mock_config_entry)

    assert _state(hass, f"sensor.netzooe_eservice_{MPAN_1.lower()}_meter_reading") == STATE_UNKNOWN
    assert hass.states.get(TOTAL_EXPORT_ENTITY_ID) is not None


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
@pytest.mark.usefixtures("mock_portal")
async def test_integer_profile_values(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_api: FakeNetzOOEeServiceAPI,
) -> None:
    """Test that profile values returned as integers are summed as floats and included in the totals."""
    fake_api.profile_responses[("001", SEVEN_ENERGY, "2026-01-26", "2026-06-28")] = [
        item | {"sum": item["sum"] | {"value": int(item["sum"]["value"])}}
        for item in fake_api.account.profile_responses[("001", SEVEN_ENERGY, "2026-01-26", "2026-06-28")]
    ]

    await setup_integration(hass, mock_config_entry)

    assert _state(hass, ENERGY_COMMUNITY_EXPORT_ENTITY_ID) == "600.0"
    assert float(_state(hass, TOTAL_EXPORT_ENTITY_ID)) == pytest.approx(
        float(_state(hass, ENERGY_COMMUNITY_EXPORT_ENTITY_ID))
        + float(_state(hass, OTHER_ENERGY_COMMUNITY_EXPORT_ENTITY_ID)),
    )


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_energy_community_profile_type_of_several_sections(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_api: FakeNetzOOEeServiceAPI,
) -> None:
    """Test that a profile type listed once per section is requested once, so its values are counted once."""
    pod_detail: dict[str, Any] = deepcopy(fake_api.account.pod_details[MPAN_1])

    # The portal lists the profile types again for a second section with data.
    for timeslice in pod_detail["energyCommunityData"]["timeslices"]:
        timeslice["profiles"] += deepcopy(timeslice["profiles"])

    fake_api.register_auth_request()
    fake_api.register_requests(pod_details={MPAN_1: pod_detail})

    await setup_integration(hass, mock_config_entry)

    assert _state(hass, ENERGY_COMMUNITY_EXPORT_ENTITY_ID) == "600.0"


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_energy_community_timeslice_without_profile_data(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_api: FakeNetzOOEeServiceAPI,
) -> None:
    """Test that a timeslice whose profile data ends before its start is skipped, also for the statistics."""
    pod_detail: dict[str, Any] = deepcopy(fake_api.account.pod_details[MPAN_1])

    # The profile data of the energy communities ends the day before their timeslices start.
    for timeslice in pod_detail["energyCommunityData"]["timeslices"]:
        timeslice["profileDataAvailableTo"] = (date.fromisoformat(timeslice["from"]) - timedelta(days=1)).isoformat()

    fake_api.allow_unknown_profile_requests = True
    fake_api.register_auth_request()
    fake_api.register_requests(pod_details={MPAN_1: pod_detail})

    await setup_integration(hass, mock_config_entry)

    assert hass.states.get(ENERGY_COMMUNITY_EXPORT_ENTITY_ID) is None
    assert not [key for key in profile_request_keys(fake_api.aioclient_mock) if key[0] == "001" and key[1]]


async def test_energy_community_without_consent(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_api: FakeNetzOOEeServiceAPI,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Test that energy communities without consent are skipped."""
    fake_api.register_auth_request()
    fake_api.register_requests(consents=[])

    with caplog.at_level(logging.WARNING, logger="custom_components.netzooe_eservice.coordinator"):
        await setup_integration(hass, mock_config_entry)

    assert mock_config_entry.state is ConfigEntryState.LOADED
    assert hass.states.get(CONTRIBUTION_FACTOR_ENTITY_ID) is None
    assert "No consent found for an energy community" in caplog.text


@pytest.mark.parametrize("entry_options", [FREQUENT_UPDATES_DISABLED], ids=["frequent_updates_disabled"])
@pytest.mark.usefixtures("entity_registry_enabled_by_default", "init_integration")
async def test_removed_energy_community_sensors_update_without_errors(
    hass: HomeAssistant,
    fake_api: FakeNetzOOEeServiceAPI,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Test that removed energy communities are removed without errors."""
    assert hass.states.get(CONTRIBUTION_FACTOR_ENTITY_ID) is not None

    _register_full_update(fake_api, consents=[])
    await next_update(hass, freezer)

    assert hass.states.get(CONTRIBUTION_FACTOR_ENTITY_ID) is None
    assert not [record for record in caplog.records if record.levelno >= logging.ERROR]


@pytest.mark.parametrize("entry_options", [FREQUENT_UPDATES_DISABLED], ids=["frequent_updates_disabled"])
@pytest.mark.usefixtures("entity_registry_enabled_by_default", "init_integration")
async def test_full_update_removes_revoked_energy_community(
    hass: HomeAssistant,
    fake_api: FakeNetzOOEeServiceAPI,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Test that a full update removes an energy community that was revoked, if revoked ones are not shown."""
    assert _state(hass, STATUS_ENTITY_ID) == "active"

    _register_full_update(fake_api, consents=_consents_with(fake_api, {"status": "REVOKED"}))
    await next_update(hass, freezer)

    assert hass.states.get(STATUS_ENTITY_ID) is None


@pytest.mark.usefixtures("entity_registry_enabled_by_default", "init_integration")
async def test_authentication_error_starts_reauth(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_api: FakeNetzOOEeServiceAPI,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Test that an authentication error starts the reauth flow."""
    fake_api.aioclient_mock.clear_requests()
    fake_api.register_dashboard_request(status=HTTPStatus.UNAUTHORIZED)
    fake_api.register_consents_request(status=HTTPStatus.UNAUTHORIZED)
    fake_api.register_auth_request(credentials_rejected=True)

    await next_update(hass, freezer)

    assert _state(hass, TOTAL_EXPORT_ENTITY_ID) == STATE_UNAVAILABLE
    assert [
        (flow["step_id"], flow["handler"], flow["context"].get("source"), flow["context"].get("entry_id"))
        for flow in hass.config_entries.flow.async_progress()
    ] == [("reauth_confirm", DOMAIN, SOURCE_REAUTH, mock_config_entry.entry_id)]


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_only_most_recent_consent_is_used(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_api: FakeNetzOOEeServiceAPI,
) -> None:
    """Test that only the most recent consent of the consent history is used."""
    older_consent: dict[str, Any] = next(
        consent | {"validThrough": {"from": "2020-01-01", "to": "2020-12-31"}, "contributionPercentage": "10"}
        for consent in fake_api.account.consents
        if consent["contributionPercentage"] == "93"
    )

    fake_api.register_auth_request()
    fake_api.register_requests(consents=[*fake_api.account.consents, older_consent])

    await setup_integration(hass, mock_config_entry)

    assert _contribution_factor(hass) == "93"


@pytest.mark.parametrize(
    ("entry_options", "status"),
    [
        (FREQUENT_UPDATES_ENABLED, "revoked"),
        # Only active energy communities count, even if the status is similar.
        (FREQUENT_UPDATES_ENABLED, "active_unchangeable"),
    ],
    ids=["revoked", "active_unchangeable"],
)
@pytest.mark.usefixtures("entity_registry_enabled_by_default", "init_integration")
async def test_totals_only_include_active_energy_communities(
    hass: HomeAssistant,
    fake_api: FakeNetzOOEeServiceAPI,
    freezer: FrozenDateTimeFactory,
    status: str,
) -> None:
    """Test that an energy community that is no longer active is removed from the totals by a frequent update."""
    total_before: float = float(_state(hass, TOTAL_EXPORT_ENTITY_ID))
    energy_community_export: float = float(_state(hass, ENERGY_COMMUNITY_EXPORT_ENTITY_ID))
    assert energy_community_export > 0

    _register_consents_update(fake_api, consents=_consents_with(fake_api, {"status": status.upper()}))
    await next_update(hass, freezer, interval=SCAN_INTERVAL)

    assert _state(hass, STATUS_ENTITY_ID) == status
    assert float(_state(hass, TOTAL_EXPORT_ENTITY_ID)) == pytest.approx(total_before - energy_community_export)


@pytest.mark.parametrize("entry_options", [FREQUENT_UPDATES_ENABLED], ids=["frequent_updates_enabled"])
@pytest.mark.usefixtures("entity_registry_enabled_by_default", "init_integration")
async def test_frequent_updates_keep_data_of_energy_community_without_consent(
    hass: HomeAssistant,
    fake_api: FakeNetzOOEeServiceAPI,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Test that a frequent update keeps the previous data if the consent of an energy community is missing."""
    total_before: str = _state(hass, TOTAL_EXPORT_ENTITY_ID)

    _register_consents_update(fake_api, consents=[])
    await next_update(hass, freezer, interval=SCAN_INTERVAL)

    assert _contribution_factor(hass) == "93"
    assert _state(hass, STATUS_ENTITY_ID) == "active"
    assert _state(hass, TOTAL_EXPORT_ENTITY_ID) == total_before


@pytest.mark.parametrize("entry_options", [FREQUENT_UPDATES_DISABLED], ids=["frequent_updates_disabled"])
@pytest.mark.usefixtures("init_integration")
async def test_api_error_logged_once_until_available_again(
    hass: HomeAssistant,
    fake_api: FakeNetzOOEeServiceAPI,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Test that API errors are logged once and the recovery is logged."""
    for _ in range(2):
        _register_consents_update(fake_api, status=500)
        await next_update(hass, freezer)

    assert caplog.text.count("Update failed, using cached data") == 1

    _register_full_update(fake_api)

    with caplog.at_level(logging.INFO, logger="custom_components.netzooe_eservice.coordinator"):
        await next_update(hass, freezer)

    assert "The eService portal is available again" in caplog.text


@pytest.mark.parametrize("entry_options", [FREQUENT_UPDATES_DISABLED], ids=["frequent_updates_disabled"])
@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_new_energy_community_sensors_added_without_reload(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_api: FakeNetzOOEeServiceAPI,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Test that the sensors of a new energy community are added after an update."""
    fake_api.register_auth_request()
    fake_api.register_requests(consents=[])

    await setup_integration(hass, mock_config_entry)

    assert hass.states.get(CONTRIBUTION_FACTOR_ENTITY_ID) is None

    _register_full_update(fake_api)
    await next_update(hass, freezer)

    assert _contribution_factor(hass) == "93"


@pytest.mark.parametrize(
    ("status", "expected"), [("NEW_STATUS", "unknown"), (None, "unknown")], ids=["unknown_status", "missing_status"]
)
@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_unknown_status(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_api: FakeNetzOOEeServiceAPI,
    status: str | None,
    expected: str,
) -> None:
    """Test that an unknown or missing consent status is shown as unknown."""
    fake_api.register_auth_request()
    fake_api.register_requests(consents=_consents_with(fake_api, {"status": status}))

    await setup_integration(hass, mock_config_entry)

    assert _state(hass, STATUS_ENTITY_ID) == expected


@pytest.mark.usefixtures("init_integration")
async def test_failed_request_cancels_remaining_requests(
    hass: HomeAssistant,
    fake_api: FakeNetzOOEeServiceAPI,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Test that a failed consumption profile request cancels the remaining requests."""
    failed: bool = False
    waiting: int = 0
    cancelled: int = 0

    async def profile_side_effect(method: str, url: URL, *args: object) -> AiohttpClientMockResponse:  # noqa: ARG001
        """Fail the first profile request and keep the others waiting until they are cancelled."""
        nonlocal failed, waiting, cancelled

        # The first request fails, the others wait until they are cancelled.
        if not failed:
            failed = True
            return AiohttpClientMockResponse(method, url=url, status=HTTPStatus.INTERNAL_SERVER_ERROR)

        waiting += 1
        never_done: asyncio.Future[AiohttpClientMockResponse] = asyncio.get_running_loop().create_future()

        try:
            return await never_done
        finally:
            cancelled += 1

    fake_api.aioclient_mock.clear_requests()
    fake_api.register_auth_request()
    # Registered first, so it takes precedence over the profile response of register_requests().
    fake_api.aioclient_mock.post(PROFILE_URL, side_effect=profile_side_effect)
    fake_api.register_requests()

    await next_update(hass, freezer)

    assert "Update failed, using cached data" in caplog.text
    assert waiting > 0
    assert cancelled == waiting


@pytest.mark.parametrize("entry_options", [FREQUENT_UPDATES_ENABLED], ids=["frequent_updates_enabled"])
@pytest.mark.freeze_time(DST_END)
@pytest.mark.usefixtures("init_integration")
async def test_frequent_updates_full_update_across_dst_change(
    hass: HomeAssistant,
    fake_api: FakeNetzOOEeServiceAPI,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Test that the full scan interval is measured in real time when DST ends."""
    # The statistics request other time ranges at this date than the consumption profiles in the responses.
    fake_api.allow_unknown_profile_requests = True
    # 3.5 hours later, but only 2.5 hours on the wall clock, because DST ends at 03:00.
    _register_full_update(fake_api)
    await next_update(hass, freezer, interval=timedelta(hours=3, minutes=30))

    assert _pod_detail_requested(fake_api.aioclient_mock)


# The four updates end on the same day, the responses only contain the consumption profiles of this day.
@pytest.mark.freeze_time(MORNING)
@pytest.mark.usefixtures("init_integration")
async def test_missing_consent_logged_once(
    hass: HomeAssistant,
    fake_api: FakeNetzOOEeServiceAPI,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Test that a missing consent is logged only once until the consent is returned again."""

    def warnings() -> int:
        """Return the number of logged warnings."""
        return sum("No consent found for an energy community" in record.getMessage() for record in caplog.records)

    async def refresh_with(consents: list[dict[str, Any]] | None) -> None:
        """Refresh the coordinator with the given consents."""
        _register_full_update(fake_api, consents=consents)
        await next_update(hass, freezer)

    with caplog.at_level(logging.WARNING, logger="custom_components.netzooe_eservice.coordinator"):
        await refresh_with([])
        logged: int = warnings()
        assert logged > 0

        await refresh_with([])
        assert warnings() == logged

        await refresh_with(None)
        await refresh_with([])
        assert warnings() == 2 * logged


@pytest.mark.usefixtures("mock_portal")
async def test_inactive_meter_point_logged_once(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_api: FakeNetzOOEeServiceAPI,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Test that an inactive meter point is logged once, and again after it was active again."""

    def warnings() -> int:
        """Return the number of logged warnings for the two inactive meter points."""
        # The meter point number is not logged, so the warnings of both inactive meter points are counted.
        return sum("Skipping an inactive meter point" in record.getMessage() for record in caplog.records)

    with caplog.at_level(logging.WARNING, logger="custom_components.netzooe_eservice.coordinator"):
        await setup_integration(hass, mock_config_entry)

        assert warnings() == INACTIVE_METER_POINTS

        _register_full_update(fake_api)
        await next_update(hass, freezer)

        assert _pod_detail_requested(fake_api.aioclient_mock)
        assert warnings() == INACTIVE_METER_POINTS

        _register_full_update(
            fake_api,
            pod_details={INACTIVE_METER_POINT: fake_api.account.pod_details[INACTIVE_METER_POINT] | {"active": True}},
        )
        await next_update(hass, freezer)
        assert warnings() == INACTIVE_METER_POINTS

        _register_full_update(fake_api)
        await next_update(hass, freezer)
        assert warnings() == INACTIVE_METER_POINTS + 1


@pytest.mark.parametrize(
    ("entry_options", "expected"),
    [
        (
            {CONF_SHOW_INACTIVE_METER_POINTS: True, CONF_INCLUDE_INACTIVE_CONTRACT_ACCOUNT_DATA: False},
            {
                # Active contract: only the days since its start.
                "11111112_cc100087_energy_community_import_l3": "10.0",
                # Inactive meter point: only the days of its last contract, so the energy community that ended
                # before it is not shown.
                "11111113_cc100087_energy_community_import_l3": "20.0",
                "11111113_rc103550_energy_community_import_l3": None,
                "11111113_energy_community_import_l3": "20.0",
            },
        ),
        (
            {CONF_SHOW_INACTIVE_METER_POINTS: True, CONF_INCLUDE_INACTIVE_CONTRACT_ACCOUNT_DATA: True},
            {
                # Active contract: also the days of the ended contract.
                "11111112_cc100087_energy_community_import_l3": "610.0",
                # Inactive meter point: all days of the meter point.
                "11111113_cc100087_energy_community_import_l3": "20.0",
                "11111113_rc103550_energy_community_import_l3": "10.0",
                "11111113_energy_community_import_l3": "30.0",
            },
        ),
    ],
    ids=["active_contracts_only", "inactive_contracts"],
)
@pytest.mark.usefixtures("entity_registry_enabled_by_default", "init_integration")
async def test_energy_community_data_of_inactive_contract_accounts(
    hass: HomeAssistant,
    expected: dict[str, str | None],
) -> None:
    """Test that the days of ended contracts are only included if the data of inactive contract accounts is included.

    This also applies to an inactive meter point, which uses its last contract.
    """
    states: dict[str, str | None] = {}

    for key in expected:
        state: State | None = hass.states.get(f"sensor.netzooe_eservice_at00000000000000000000000{key}")
        states[key] = state.state if state else None

    assert states == expected


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_consent_matched_by_service_provider_position(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_api: FakeNetzOOEeServiceAPI,
) -> None:
    """Test that a service provider code elsewhere in the energy community ID does not match the consent."""
    # "9999DYNA" is part of the ID "ATCC9999DYNAMCC100087000000000002", but not at the service provider position.
    other_consent: dict[str, Any] = next(
        consent | {"serviceProvider": "9999DYNA", "contributionPercentage": "1"}
        for consent in fake_api.account.consents
        if consent["contributionPercentage"] == "93"
    )

    fake_api.register_auth_request()
    fake_api.register_requests(consents=[other_consent, *fake_api.account.consents])

    await setup_integration(hass, mock_config_entry)

    assert _contribution_factor(hass) == "93"
