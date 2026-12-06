# Copyright 2026 Michael Hacker
# SPDX-License-Identifier: Apache-2.0
"""Tests for the sensors."""

from __future__ import annotations

from typing import TYPE_CHECKING
from typing import Any
from typing import Final

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_UNKNOWN
from homeassistant.helpers import entity_registry as er
from netzooe_eservice_api.constants import TrendType
from pytest_homeassistant.common import snapshot_platform

from custom_components.netzooe_eservice.const import CONF_INCLUDE_INACTIVE_CONTRACT_ACCOUNT_DATA
from custom_components.netzooe_eservice.const import CONF_SHOW_INACTIVE_METER_POINTS
from custom_components.netzooe_eservice.const import CONF_SHOW_REVOKED_ENERGY_COMMUNITIES
from tests import setup_integration
from tests.const import NOW
from tests.test_sensor_data import HOUSEHOLD_MPAN
from tests.test_sensor_data import LAST_BILLING_PERIOD_ENTITY_ID
from tests.test_sensor_data import MONTHLY_TREND_ENTITY_IDS
from tests.test_sensor_data import PERMITTED_EXPORT_POWER_ENTITY_ID
from tests.test_sensor_data import PERMITTED_IMPORT_POWER_ENTITY_ID
from tests.test_sensor_data import PHOTOVOLTAICS_MPAN
from tests.test_sensor_data import SNAP_STATUS_ENTITY_ID
from tests.test_sensor_data import YEARLY_TREND_ENTITY_IDS

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant
    from homeassistant.core import State
    from pytest_homeassistant.common import MockConfigEntry
    from syrupy.assertion import SnapshotAssertion

    from tests.conftest import FakeNetzOOEeServiceAPI


pytestmark: Final = pytest.mark.freeze_time(NOW)


@pytest.mark.parametrize("language", ["de", "en"], ids=["de", "en"])
@pytest.mark.parametrize(
    "entry_options",
    [
        {
            CONF_SHOW_REVOKED_ENERGY_COMMUNITIES: show_revoked,
            CONF_INCLUDE_INACTIVE_CONTRACT_ACCOUNT_DATA: include_inactive,
            CONF_SHOW_INACTIVE_METER_POINTS: show_inactive,
        }
        for show_inactive in (False, True)
        for show_revoked, include_inactive in ((True, True), (True, False), (False, False), (False, True))
    ],
    ids=[
        f"{meter_points}-{options}"
        for meter_points in ("active_meter_points", "inactive_meter_points")
        for options in ("revoked_inactive_contracts", "revoked", "default", "inactive_contracts")
    ],
)
@pytest.mark.usefixtures("entity_registry_enabled_by_default", "mock_portal")
async def test_sensors(
    hass: HomeAssistant,
    entity_registry: er.EntityRegistry,
    mock_config_entry: MockConfigEntry,
    snapshot: SnapshotAssertion,
    language: str,
) -> None:
    """Test the entity registry entries and states of all sensors."""
    hass.config.language = language
    # The portal returns the maximum and minimum in UTC, the timelines show them in the local time of Austria.
    await hass.config.async_set_time_zone("Europe/Vienna")

    await setup_integration(hass, mock_config_entry)

    await snapshot_platform(hass, entity_registry, snapshot, mock_config_entry.entry_id)


@pytest.mark.parametrize(
    ("entity_id", "unrecorded"),
    [
        ("sensor.netzooe_eservice_at0000000000000000000000011111111_export_l1", False),
        ("sensor.netzooe_eservice_at0000000000000000000000011111111_cc100087_energy_community_export_l3", True),
        ("sensor.netzooe_eservice_at0000000000000000000000011111112_last_month_peak_import_power", True),
    ],
    ids=["meter_point_l1", "energy_community", "monthly_peak_power"],
)
@pytest.mark.usefixtures("init_integration")
async def test_sensor_timeline_recorded(
    hass: HomeAssistant,
    entity_id: str,
    *,
    unrecorded: bool,
) -> None:
    """Test that only the small timeline of the L1 sensors is recorded, not the growing ones of the other sensors."""
    state: State | None = hass.states.get(entity_id)

    assert state is not None
    assert state.state_info is not None
    assert ("timeline" in state.state_info["unrecorded_attributes"]) is unrecorded


@pytest.mark.parametrize(
    "entity_id",
    [
        "sensor.netzooe_eservice_at0000000000000000000000011111111_energy_community_export_l3",
        "sensor.netzooe_eservice_at0000000000000000000000011111111_last_month_energy_community_export_l2",
        "sensor.netzooe_eservice_at0000000000000000000000011111111_supplier_export_l3",
    ],
    ids=["energy_community_export_l3", "last_month_energy_community_export_l2", "supplier_export_l3"],
)
@pytest.mark.usefixtures("init_integration")
async def test_sensors_disabled_by_default(
    hass: HomeAssistant,
    entity_registry: er.EntityRegistry,
    entity_id: str,
) -> None:
    """Test that the totals of a meter point are disabled by default, its energy community sensors show them."""
    assert hass.states.get(entity_id) is None

    entry: er.RegistryEntry | None = entity_registry.async_get(entity_id)
    assert entry is not None
    assert entry.disabled_by is er.RegistryEntryDisabler.INTEGRATION


@pytest.mark.parametrize(
    ("snap_status", "expected"),
    [
        ("ACTIVE", "active"),
        ("ACTIVATION_POSSIBLE", "activation_possible"),
        ("ACTIVATION_IN_PROGRESS", "activation_in_progress"),
        ("ACTIVATION_IMPOSSIBLE", "activation_impossible"),
        ("HIDE", "hide"),
        ("NONE", "unknown"),
        (None, "unknown"),
    ],
    ids=["active", "activation_possible", "activation_in_progress", "activation_impossible", "hide", "none", "null"],
)
async def test_sensor_snap_status(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_api: FakeNetzOOEeServiceAPI,
    snap_status: str | None,
    expected: str,
) -> None:
    """Test the states of the SNAP status sensor, unknown values of the portal are unknown."""
    pod_detail: dict[str, Any] = fake_api.account.pod_details[HOUSEHOLD_MPAN] | {"snapStatus": snap_status}
    fake_api.register_auth_request()
    fake_api.register_requests(pod_details={HOUSEHOLD_MPAN: pod_detail})

    await setup_integration(hass, mock_config_entry)

    state: State | None = hass.states.get(SNAP_STATUS_ENTITY_ID)
    assert state is not None
    assert state.state == expected


@pytest.mark.parametrize(
    ("mpan", "entity_id", "permitted_power", "expected"),
    [
        (HOUSEHOLD_MPAN, PERMITTED_IMPORT_POWER_ENTITY_ID, 0.0, "unknown"),
        (HOUSEHOLD_MPAN, PERMITTED_IMPORT_POWER_ENTITY_ID, 3.5, "3.5"),
        (HOUSEHOLD_MPAN, PERMITTED_IMPORT_POWER_ENTITY_ID, None, "unknown"),
        (PHOTOVOLTAICS_MPAN, PERMITTED_EXPORT_POWER_ENTITY_ID, 0.0, "0.0"),
        (PHOTOVOLTAICS_MPAN, PERMITTED_EXPORT_POWER_ENTITY_ID, 4.6, "4.6"),
        (PHOTOVOLTAICS_MPAN, PERMITTED_EXPORT_POWER_ENTITY_ID, None, "unknown"),
    ],
    ids=["import_zero", "import", "import_missing", "export_zero", "export", "export_missing"],
)
async def test_sensor_permitted_power(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_api: FakeNetzOOEeServiceAPI,
    mpan: str,
    entity_id: str,
    permitted_power: float | None,
    expected: str,
) -> None:
    """Test the permitted power sensors, `0` is unknown on household meter points like in the portal."""
    pod_detail: dict[str, Any] = fake_api.account.pod_details[mpan] | {"permittedPower": permitted_power}
    fake_api.register_auth_request()
    fake_api.register_requests(pod_details={mpan: pod_detail})

    await setup_integration(hass, mock_config_entry)

    state: State | None = hass.states.get(entity_id)
    assert state is not None
    assert state.state == expected


@pytest.mark.parametrize(
    ("removed", "changes", "unknown_entity_ids"),
    [
        ({"consumptions"}, {}, [LAST_BILLING_PERIOD_ENTITY_ID]),
        (set(), {"consumptions": None}, [LAST_BILLING_PERIOD_ENTITY_ID]),
        (set(), {"consumptions": []}, [LAST_BILLING_PERIOD_ENTITY_ID]),
        ({"trends"}, {}, [*MONTHLY_TREND_ENTITY_IDS, *YEARLY_TREND_ENTITY_IDS]),
        (set(), {"trends": None}, [*MONTHLY_TREND_ENTITY_IDS, *YEARLY_TREND_ENTITY_IDS]),
        (set(), {"trends": []}, [*MONTHLY_TREND_ENTITY_IDS, *YEARLY_TREND_ENTITY_IDS]),
    ],
    ids=[
        "consumptions_missing",
        "consumptions_null",
        "consumptions_empty",
        "trends_missing",
        "trends_null",
        "trends_empty",
    ],
)
@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_sensor_optional_meter_point_data(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_api: FakeNetzOOEeServiceAPI,
    removed: set[str],
    changes: dict[str, Any],
    unknown_entity_ids: list[str],
) -> None:
    """Test that missing billing periods and trends of a meter point only make their sensors unknown."""
    pod_detail: dict[str, Any] = {
        key: value for key, value in fake_api.account.pod_details[HOUSEHOLD_MPAN].items() if key not in removed
    } | changes
    fake_api.register_auth_request()
    fake_api.register_requests(pod_details={HOUSEHOLD_MPAN: pod_detail})

    await setup_integration(hass, mock_config_entry)

    assert mock_config_entry.state is ConfigEntryState.LOADED

    for entity_id in unknown_entity_ids:
        state: State | None = hass.states.get(entity_id)
        assert state is not None
        assert state.state == STATE_UNKNOWN
        assert not {"per_day", "days", "from", "to"} & state.attributes.keys()


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_sensor_missing_yearly_trend(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_api: FakeNetzOOEeServiceAPI,
) -> None:
    """Test that a missing yearly trend only makes its sensors unknown and keeps the monthly trend."""
    pod_detail: dict[str, Any] = fake_api.account.pod_details[HOUSEHOLD_MPAN]
    fake_api.register_auth_request()
    fake_api.register_requests(
        pod_details={
            HOUSEHOLD_MPAN: pod_detail
            | {"trends": [trend for trend in pod_detail["trends"] if trend["type"] != TrendType.YEARLY.value]},
        },
    )

    await setup_integration(hass, mock_config_entry)

    for entity_id in YEARLY_TREND_ENTITY_IDS:
        yearly: State | None = hass.states.get(entity_id)
        assert yearly is not None
        assert yearly.state == STATE_UNKNOWN

    for entity_id in MONTHLY_TREND_ENTITY_IDS:
        monthly: State | None = hass.states.get(entity_id)
        assert monthly is not None
        assert monthly.state != STATE_UNKNOWN
