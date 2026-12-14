# Copyright 2026 Michael Hacker
# SPDX-License-Identifier: Apache-2.0
"""Tests for the diagnostics."""

from __future__ import annotations

from typing import TYPE_CHECKING
from typing import Final

import pytest
from pytest_homeassistant.components.diagnostics import get_diagnostics_for_config_entry
from syrupy.filters import props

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


async def test_diagnostics_skipped_meter_point(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    mock_config_entry: MockConfigEntry,
    fake_api: FakeNetzOOEeServiceAPI,
) -> None:
    """Test that a skipped meter point with missing fields is in the diagnostics, without customer data."""
    fake_api.allow_unknown_profile_requests = True
    fake_api.register_auth_request()
    fake_api.register_requests(
        pod_details={
            MPAN_1: {
                "meterPointAdministrationNumber": MPAN_1,
                "address": {"street": "Musterstraße"},
                "synthProfile": "Gewerbe",
                "contracts": [
                    {"contractNumber": "500000001"},
                    {"contractNumber": "500000002", "lastReadingsResult": None},
                    {"lastReadingsResult": {"values": [{"meternumber": "3000000", "referenceNumber": "1.8.0"}]}},
                ],
            },
        },
    )
    await setup_integration(hass, mock_config_entry)

    diagnostics: JsonObjectType = await get_diagnostics_for_config_entry(hass, hass_client, mock_config_entry)

    meter_points: JsonValueType = diagnostics["meter_points"]
    assert isinstance(meter_points, list)
    # The exact comparison also checks that no other values of the portal are included.
    assert meter_points[0] == {
        "synthProfile": "Gewerbe",
        "fields": ["address", "contracts", "meterPointAdministrationNumber", "synthProfile"],
        "contracts": [
            {"fields": ["contractNumber"], "referenceNumbers": []},
            {"fields": ["contractNumber", "lastReadingsResult"], "referenceNumbers": []},
            {"fields": ["lastReadingsResult"], "referenceNumbers": ["1.8.0"]},
        ],
    }
