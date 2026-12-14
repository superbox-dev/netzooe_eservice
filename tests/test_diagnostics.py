# Copyright 2026 Michael Hacker
# SPDX-License-Identifier: Apache-2.0
"""Tests for the diagnostics."""

from __future__ import annotations

from typing import TYPE_CHECKING
from typing import Any
from typing import Final

import pytest
from pytest_homeassistant.components.diagnostics import get_diagnostics_for_config_entry
from syrupy.filters import props

from tests import measured_pod_detail
from tests import setup_integration
from tests.const import MPAN_1
from tests.const import NOW

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant
    from homeassistant.util.json import JsonObjectType
    from homeassistant.util.json import JsonValueType
    from pytest_homeassistant.common import MockConfigEntry
    from pytest_homeassistant.typing import ClientSessionGenerator
    from syrupy.assertion import SnapshotAssertion

    from tests.conftest import FakeNetzOOEeServiceAPI


pytestmark: Final = pytest.mark.freeze_time(NOW)


@pytest.mark.usefixtures("init_integration")
async def test_diagnostics(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    mock_config_entry: MockConfigEntry,
    snapshot: SnapshotAssertion,
) -> None:
    """Test that the diagnostics contain the data without credentials and customer numbers."""
    diagnostics: JsonObjectType = await get_diagnostics_for_config_entry(hass, hass_client, mock_config_entry)

    assert diagnostics == snapshot(exclude=props("created_at", "modified_at", "entry_id"))


async def test_diagnostics_measured_meter_point(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    mock_config_entry: MockConfigEntry,
    fake_api: FakeNetzOOEeServiceAPI,
) -> None:
    """Test the diagnostics of a measured meter point, without the name of the company in its description."""
    account_pod_detail: dict[str, Any] = fake_api.account.pod_details[MPAN_1]
    pod_detail: dict[str, Any] = measured_pod_detail(
        account_pod_detail,
        {
            "scaleType": "Rücklieferung Lastprofilgemessen SpE7",
            "description": "RL_PV/Ü Musterfirma",
            "contracts": [account_pod_detail["contracts"][0] | {"lastReadingsResult": {"newReadingPossible": False}}],
        },
    )
    fake_api.register_auth_request()
    fake_api.register_requests(pod_details={MPAN_1: pod_detail})
    await setup_integration(hass, mock_config_entry)

    diagnostics: JsonObjectType = await get_diagnostics_for_config_entry(hass, hass_client, mock_config_entry)

    meter_points: JsonValueType = diagnostics["meter_points"]
    assert isinstance(meter_points, list)
    # The exact comparison also checks that no other values of the portal are included.
    assert meter_points[0] == {
        "active": True,
        "availableProfileTypes": ["ACTIVE_CURRENT"],
        "availableTimeRange": {"from": "2023-10-18", "to": "2026-06-27"},
        "generation": True,
        "loadProfileActive": False,
        "scaleType": "Rücklieferung Lastprofilgemessen SpE7",
        "fields": sorted(pod_detail),
        "contracts": [{"fields": sorted(pod_detail["contracts"][0]), "referenceNumbers": []}],
    }
