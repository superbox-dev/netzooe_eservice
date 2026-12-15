# Copyright 2026 Michael Hacker
# SPDX-License-Identifier: Apache-2.0
"""Tests for the setup of the integration."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from unittest.mock import patch

import pytest
from aiohttp import ClientSession
from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from custom_components.netzooe_eservice.const import CONF_INCLUDE_INACTIVE_CONTRACT_ACCOUNT_DATA
from custom_components.netzooe_eservice.const import CONF_SHOW_INACTIVE_METER_POINTS
from custom_components.netzooe_eservice.const import CONF_SHOW_REVOKED_ENERGY_COMMUNITIES
from custom_components.netzooe_eservice.const import DOMAIN
from tests import next_update
from tests import setup_integration
from tests.const import CONTRIBUTION_FACTOR_ENTITY_ID
from tests.const import INACTIVE_METER_POINTS
from tests.const import NOW
from tests.test_init_data import ENERGY_COMMUNITY_DEVICE_IDENTIFIER

if TYPE_CHECKING:
    from freezegun.api import FrozenDateTimeFactory
    from homeassistant.core import HomeAssistant
    from pytest_homeassistant.common import MockConfigEntry
    from syrupy.assertion import SnapshotAssertion

    from tests.conftest import FakeNetzOOEeServiceAPI


pytestmark: Final = pytest.mark.freeze_time(NOW)


def _device(
    device_registry: dr.DeviceRegistry,
    mock_config_entry: MockConfigEntry,
    identifier: str,
) -> dr.DeviceEntry | None:
    """Return the device of the config entry with the given identifier."""
    return next(
        (
            device
            for device in dr.async_entries_for_config_entry(device_registry, mock_config_entry.entry_id)
            if (DOMAIN, identifier) in device.identifiers
        ),
        None,
    )


@pytest.mark.parametrize(
    "entry_options",
    [
        {CONF_SHOW_REVOKED_ENERGY_COMMUNITIES: True, CONF_INCLUDE_INACTIVE_CONTRACT_ACCOUNT_DATA: True},
        {CONF_SHOW_REVOKED_ENERGY_COMMUNITIES: True, CONF_INCLUDE_INACTIVE_CONTRACT_ACCOUNT_DATA: False},
        {CONF_SHOW_REVOKED_ENERGY_COMMUNITIES: False, CONF_INCLUDE_INACTIVE_CONTRACT_ACCOUNT_DATA: False},
        {CONF_SHOW_REVOKED_ENERGY_COMMUNITIES: False, CONF_INCLUDE_INACTIVE_CONTRACT_ACCOUNT_DATA: True},
    ],
    ids=["revoked_inactive_contracts", "revoked", "default", "inactive_contracts"],
)
@pytest.mark.usefixtures("entity_registry_enabled_by_default", "mock_portal")
async def test_load_entry_with_disabled_inactive_meter_points(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    snapshot: SnapshotAssertion,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Test the entities without inactive meter points."""
    with caplog.at_level(logging.WARNING, logger="custom_components.netzooe_eservice.coordinator"):
        await setup_integration(hass, mock_config_entry)

    assert mock_config_entry.state is ConfigEntryState.LOADED
    assert hass.states.async_entity_ids_count() == snapshot

    assert set(hass.states.async_entity_ids()) == snapshot

    assert caplog.text.count("Skipping an inactive meter point") == INACTIVE_METER_POINTS
    assert "AT0000000000000000000000011111113" not in caplog.text
    assert "AT0000000000000000000000011111114" not in caplog.text


@pytest.mark.parametrize(
    "entry_options",
    [
        {
            CONF_SHOW_REVOKED_ENERGY_COMMUNITIES: show_revoked,
            CONF_INCLUDE_INACTIVE_CONTRACT_ACCOUNT_DATA: include_inactive,
            CONF_SHOW_INACTIVE_METER_POINTS: True,
        }
        for show_revoked, include_inactive in ((True, True), (True, False), (False, False), (False, True))
    ],
    ids=["revoked_inactive_contracts", "revoked", "default", "inactive_contracts"],
)
@pytest.mark.usefixtures("entity_registry_enabled_by_default", "init_integration")
async def test_load_entry_with_enabled_inactive_meter_points(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    snapshot: SnapshotAssertion,
) -> None:
    """Test the entities with inactive meter points."""
    assert mock_config_entry.state is ConfigEntryState.LOADED
    assert hass.states.async_entity_ids_count() == snapshot

    assert set(hass.states.async_entity_ids()) == snapshot


@pytest.mark.usefixtures("mock_portal")
async def test_stale_device_removed_on_setup(
    hass: HomeAssistant,
    device_registry: dr.DeviceRegistry,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Test that devices that are no longer returned by the API are removed, devices of other domains are kept."""
    mock_config_entry.add_to_hass(hass)

    stale_device: dr.DeviceEntry = device_registry.async_get_or_create(
        config_entry_id=mock_config_entry.entry_id,
        identifiers={(DOMAIN, "stale_identifier_not_in_api_data")},
        name="Stale device",
    )
    other_device: dr.DeviceEntry = device_registry.async_get_or_create(
        config_entry_id=mock_config_entry.entry_id,
        identifiers={("other_domain", "stale_identifier_not_in_api_data")},
        name="Device of another domain",
    )

    await setup_integration(hass, mock_config_entry)

    assert mock_config_entry.state is ConfigEntryState.LOADED
    assert device_registry.async_get(stale_device.id) is None
    assert device_registry.async_get(other_device.id) is not None


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
@pytest.mark.usefixtures("init_integration")
async def test_removed_energy_community_device_comes_back(
    hass: HomeAssistant,
    device_registry: dr.DeviceRegistry,
    mock_config_entry: MockConfigEntry,
    fake_api: FakeNetzOOEeServiceAPI,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Test that the device of a removed energy community is removed and added again with its sensors."""
    assert _device(device_registry, mock_config_entry, ENERGY_COMMUNITY_DEVICE_IDENTIFIER) is not None
    assert hass.states.get(CONTRIBUTION_FACTOR_ENTITY_ID) is not None

    fake_api.aioclient_mock.clear_requests()
    fake_api.register_auth_request()
    fake_api.register_requests(consents=[])
    await next_update(hass, freezer)

    assert _device(device_registry, mock_config_entry, ENERGY_COMMUNITY_DEVICE_IDENTIFIER) is None
    assert hass.states.get(CONTRIBUTION_FACTOR_ENTITY_ID) is None

    fake_api.aioclient_mock.clear_requests()
    fake_api.register_auth_request()
    fake_api.register_requests()
    await next_update(hass, freezer)

    assert _device(device_registry, mock_config_entry, ENERGY_COMMUNITY_DEVICE_IDENTIFIER) is not None
    assert hass.states.get(CONTRIBUTION_FACTOR_ENTITY_ID) is not None


@pytest.mark.parametrize(
    "entry_options",
    [{CONF_SHOW_INACTIVE_METER_POINTS: True}],
    ids=["inactive_meter_points"],
)
async def test_device_name_with_unknown_meter_point_format(
    hass: HomeAssistant,
    device_registry: dr.DeviceRegistry,
    mock_config_entry: MockConfigEntry,
    fake_api: FakeNetzOOEeServiceAPI,
) -> None:
    """Test that the device name contains the whole meter point number if it cannot be shortened."""
    mpan: str = "AT0000000000000000000000011111113"
    pod_detail: dict[str, Any] = fake_api.account.pod_details[mpan] | {"meterPointAdministrationNumber": "XX-11111113"}

    fake_api.register_auth_request()
    fake_api.register_requests(pod_details={mpan: pod_detail})

    await setup_integration(hass, mock_config_entry)

    device: dr.DeviceEntry | None = _device(device_registry, mock_config_entry, "XX-11111113")
    assert device is not None
    assert device.name == "Electricity (XX-11111113)"


@pytest.mark.parametrize(
    ("language", "device_identifier", "name"),
    [
        ("en", "AT0000000000000000000000011111111", "Generation (11111111)"),
        ("de", "AT0000000000000000000000011111111", "Erzeugung (11111111)"),
        ("en", "AT0000000000000000000000011111112", "Wohnung (11111112)"),
        ("de", "AT0000000000000000000000011111112", "Wohnung (11111112)"),
    ],
    ids=["type_en", "type_de", "portal_name_en", "portal_name_de"],
)
@pytest.mark.usefixtures("mock_portal")
async def test_device_name(
    hass: HomeAssistant,
    device_registry: dr.DeviceRegistry,
    mock_config_entry: MockConfigEntry,
    language: str,
    device_identifier: str,
    name: str,
) -> None:
    """Test that a meter point has the name of the portal, or the name of its type in the language of Home Assistant."""
    hass.config.language = language

    await setup_integration(hass, mock_config_entry)

    device: dr.DeviceEntry | None = _device(device_registry, mock_config_entry, device_identifier)
    assert device is not None
    assert device.name == name


@pytest.mark.usefixtures("mock_portal")
async def test_session_not_closed_on_unload(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Test that the session of the config entry is not closed on unload.

    Home Assistant detaches the session itself and raises an error if an integration closes it.
    """
    with patch.object(ClientSession, "close", autospec=True) as close:
        await setup_integration(hass, mock_config_entry)

        assert await hass.config_entries.async_unload(mock_config_entry.entry_id)
        await hass.async_block_till_done()

    assert mock_config_entry.state is ConfigEntryState.NOT_LOADED
    close.assert_not_called()


async def test_load_unload_config_entry(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
) -> None:
    """Test that the config entry is loaded and unloaded."""
    assert init_integration.state is ConfigEntryState.LOADED

    assert await hass.config_entries.async_unload(init_integration.entry_id)
    await hass.async_block_till_done()

    assert init_integration.state is ConfigEntryState.NOT_LOADED


async def test_devices(
    device_registry: dr.DeviceRegistry,
    entity_registry: er.EntityRegistry,
    init_integration: MockConfigEntry,
    snapshot: SnapshotAssertion,
) -> None:
    """Test the devices of the meter points and energy communities, every entity belongs to one of them."""
    devices: list[dr.DeviceEntry] = sorted(
        dr.async_entries_for_config_entry(device_registry, init_integration.entry_id),
        key=lambda device: sorted(device.identifiers),
    )

    assert devices == snapshot
    assert {
        entry.device_id for entry in er.async_entries_for_config_entry(entity_registry, init_integration.entry_id)
    } == {device.id for device in devices}
