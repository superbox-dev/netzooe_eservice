# Copyright 2026 Michael Hacker
# SPDX-License-Identifier: Apache-2.0
"""Tests for the config and options flow."""

from __future__ import annotations

from http import HTTPStatus
from typing import TYPE_CHECKING
from typing import Final

import pytest
from homeassistant.config_entries import SOURCE_USER
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_PASSWORD
from homeassistant.const import CONF_USERNAME
from homeassistant.data_entry_flow import FlowResultType
from netzooe_eservice_api.error import APIError
from pytest_homeassistant.common import MockConfigEntry

from custom_components.netzooe_eservice.const import DOMAIN
from tests.const import NOW

if TYPE_CHECKING:
    from unittest.mock import AsyncMock

    from homeassistant.config_entries import ConfigFlowResult
    from homeassistant.core import HomeAssistant
    from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

    from tests.conftest import FakeNetzOOEeServiceAPI


pytestmark: Final = pytest.mark.freeze_time(NOW)


@pytest.mark.usefixtures("mock_portal")
async def test_user_flow(
    hass: HomeAssistant,
    mock_setup_entry: AsyncMock,
) -> None:
    """Test that the user flow creates a config entry."""
    result_user_step: ConfigFlowResult = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_USER},
    )

    assert result_user_step["type"] is FlowResultType.FORM
    assert result_user_step["step_id"] == "user"
    assert not result_user_step.get("errors")

    result_create_entry: ConfigFlowResult = await hass.config_entries.flow.async_configure(
        result_user_step["flow_id"],
        user_input={
            CONF_USERNAME: "test",
            CONF_PASSWORD: "test",
        },
    )

    assert result_create_entry["type"] is FlowResultType.CREATE_ENTRY
    assert result_create_entry["result"].title == "Netz OÖ eService (test)"
    assert result_create_entry["data"] == {
        "username": "test",
        "password": "test",
    }

    assert result_create_entry["result"].unique_id == "test"
    assert len(mock_setup_entry.mock_calls) == 1


@pytest.mark.parametrize(
    ("side_effect", "expected_error"),
    [
        (APIError("mocked api error"), "cannot_connect"),
        (APIError("mocked api error", status=HTTPStatus.UNAUTHORIZED), "invalid_auth"),
        (Exception("mocked client error"), "unknown"),
    ],
    ids=["cannot_connect", "invalid_auth", "unknown"],
)
@pytest.mark.usefixtures("mock_setup_entry")
async def test_user_flow_failed(
    hass: HomeAssistant,
    fake_api: FakeNetzOOEeServiceAPI,
    aioclient_mock: AiohttpClientMocker,
    side_effect: Exception,
    expected_error: str,
) -> None:
    """Test that the user flow shows an error if the login fails and creates the entry after a successful retry."""
    fake_api.register_auth_request(exc=side_effect)
    fake_api.register_requests()

    result_user_step: ConfigFlowResult = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_USER},
    )

    assert result_user_step["type"] is FlowResultType.FORM
    assert result_user_step["step_id"] == "user"
    assert not result_user_step.get("errors")

    result_create_entry: ConfigFlowResult = await hass.config_entries.flow.async_configure(
        result_user_step["flow_id"],
        user_input={
            CONF_USERNAME: "test",
            CONF_PASSWORD: "test",
        },
    )

    assert result_create_entry["type"] is FlowResultType.FORM
    assert result_create_entry["errors"] == {
        "base": expected_error,
    }

    aioclient_mock.clear_requests()
    fake_api.register_auth_request()
    fake_api.register_requests()

    result_retry: ConfigFlowResult = await hass.config_entries.flow.async_configure(
        result_create_entry["flow_id"],
        user_input={
            CONF_USERNAME: "test",
            CONF_PASSWORD: "test",
        },
    )

    assert result_retry["type"] is FlowResultType.CREATE_ENTRY


@pytest.mark.usefixtures("mock_setup_entry")
async def test_user_flow_credentials_rejected(
    hass: HomeAssistant,
    fake_api: FakeNetzOOEeServiceAPI,
) -> None:
    """Test that the user flow shows an invalid authentication if the login form rejects the credentials."""
    fake_api.register_auth_request(credentials_rejected=True)
    fake_api.register_requests()

    result_user_step: ConfigFlowResult = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_USER},
    )

    result: ConfigFlowResult = await hass.config_entries.flow.async_configure(
        result_user_step["flow_id"],
        user_input={
            CONF_USERNAME: "test",
            CONF_PASSWORD: "wrong-password",
        },
    )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {
        "base": "invalid_auth",
    }


async def test_user_flow_already_configured(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Test that the user flow aborts if the account is already configured."""
    mock_config_entry.add_to_hass(hass)

    result_user_step: ConfigFlowResult = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_USER},
    )

    result_abort: ConfigFlowResult = await hass.config_entries.flow.async_configure(
        result_user_step["flow_id"],
        user_input={
            CONF_USERNAME: "test",
            CONF_PASSWORD: "other",
        },
    )

    assert result_abort["type"] is FlowResultType.ABORT
    assert result_abort["reason"] == "already_configured"


@pytest.mark.usefixtures("mock_setup_entry")
@pytest.mark.usefixtures("mock_portal")
async def test_reconfigure_flow(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Test that the reconfigure flow updates the credentials."""
    mock_config_entry.add_to_hass(hass)

    result: ConfigFlowResult = await mock_config_entry.start_reconfigure_flow(hass)

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reconfigure"
    assert not result.get("errors")

    result_user_step: ConfigFlowResult = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "username": "test",
            "password": "new-password",
        },
    )

    await hass.async_block_till_done()

    assert result_user_step["type"] is FlowResultType.ABORT
    assert result_user_step["reason"] == "reconfigure_successful"
    assert mock_config_entry.data == {CONF_USERNAME: "test", CONF_PASSWORD: "new-password"}


@pytest.mark.usefixtures("mock_setup_entry")
async def test_reconfigure_flow_failed(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_api: FakeNetzOOEeServiceAPI,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    """Test that the reconfigure flow shows an error if the login fails and succeeds after a retry."""
    fake_api.register_auth_request(exc=APIError("mocked api error"))
    fake_api.register_requests()

    mock_config_entry.add_to_hass(hass)

    result: ConfigFlowResult = await mock_config_entry.start_reconfigure_flow(hass)

    result_reconfigure_step: ConfigFlowResult = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "username": "test",
            "password": "test",
        },
    )

    assert result_reconfigure_step["type"] is FlowResultType.FORM
    assert result_reconfigure_step["step_id"] == "reconfigure"
    assert result_reconfigure_step["errors"] == {"base": "cannot_connect"}

    aioclient_mock.clear_requests()
    fake_api.register_auth_request()
    fake_api.register_requests()

    result_retry: ConfigFlowResult = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "username": "test",
            "password": "test",
        },
    )
    await hass.async_block_till_done()

    assert result_retry["type"] is FlowResultType.ABORT
    assert result_retry["reason"] == "reconfigure_successful"


@pytest.mark.usefixtures("mock_setup_entry")
@pytest.mark.usefixtures("mock_portal")
async def test_reauth_flow(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Test that the reauth flow asks for the credentials and updates the password."""
    mock_config_entry.add_to_hass(hass)

    result: ConfigFlowResult = await mock_config_entry.start_reauth_flow(hass)

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reauth_confirm"
    assert not result.get("errors")
    assert result["data_schema"]
    assert list(result["data_schema"].schema.keys()) == ["username", "password"]
    assert result["description_placeholders"] == {"name": "Netz OÖ eService", "username": "test"}

    result_confirm_step: ConfigFlowResult = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "username": "test",
            "password": "new-password",
        },
    )

    await hass.async_block_till_done()

    assert result_confirm_step["type"] is FlowResultType.ABORT
    assert result_confirm_step["reason"] == "reauth_successful"
    assert mock_config_entry.data == {CONF_USERNAME: "test", CONF_PASSWORD: "new-password"}


@pytest.mark.usefixtures("mock_setup_entry")
async def test_reauth_flow_failed(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_api: FakeNetzOOEeServiceAPI,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    """Test that the reauth flow shows an error and keeps the password if the login fails, until a retry works."""
    fake_api.register_auth_request(exc=APIError("mocked api error", status=HTTPStatus.UNAUTHORIZED))
    fake_api.register_requests()

    mock_config_entry.add_to_hass(hass)

    result: ConfigFlowResult = await mock_config_entry.start_reauth_flow(hass)

    result_confirm_step: ConfigFlowResult = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "username": "test",
            "password": "wrong-password",
        },
    )

    assert result_confirm_step["type"] is FlowResultType.FORM
    assert result_confirm_step["step_id"] == "reauth_confirm"
    assert result_confirm_step["errors"] == {"base": "invalid_auth"}
    assert mock_config_entry.data == {CONF_USERNAME: "test", CONF_PASSWORD: "test"}

    aioclient_mock.clear_requests()
    fake_api.register_auth_request()
    fake_api.register_requests()

    result_retry: ConfigFlowResult = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "username": "test",
            "password": "new-password",
        },
    )
    await hass.async_block_till_done()

    assert result_retry["type"] is FlowResultType.ABORT
    assert result_retry["reason"] == "reauth_successful"
    assert mock_config_entry.data == {CONF_USERNAME: "test", CONF_PASSWORD: "new-password"}


@pytest.mark.parametrize(
    ("start_flow", "reason"),
    [("start_reauth_flow", "reauth_successful"), ("start_reconfigure_flow", "reconfigure_successful")],
    ids=["reauth", "reconfigure"],
)
@pytest.mark.parametrize(
    ("title", "expected_title"),
    [
        ("Netz OÖ eService (test)", "Netz OÖ eService (max.mustermann@example.com)"),
        ("Haushalt", "Haushalt"),
    ],
    ids=["default_title", "changed_title"],
)
@pytest.mark.usefixtures("mock_setup_entry", "mock_portal")
async def test_reauth_and_reconfigure_flow_new_email(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    start_flow: str,
    reason: str,
    title: str,
    expected_title: str,
) -> None:
    """Test that the reauth and reconfigure flow change the email address, e.g. instead of a former username.

    A title that the user has changed is kept.
    """
    mock_config_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(mock_config_entry, title=title)

    result: ConfigFlowResult = await getattr(mock_config_entry, start_flow)(hass)
    result_confirm_step: ConfigFlowResult = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "username": "max.mustermann@example.com",
            "password": "new-password",
        },
    )
    await hass.async_block_till_done()

    assert result_confirm_step["type"] is FlowResultType.ABORT
    assert result_confirm_step["reason"] == reason
    assert mock_config_entry.data == {CONF_USERNAME: "max.mustermann@example.com", CONF_PASSWORD: "new-password"}
    assert mock_config_entry.unique_id == "max.mustermann@example.com"
    assert mock_config_entry.title == expected_title


@pytest.mark.parametrize("start_flow", ["start_reauth_flow", "start_reconfigure_flow"], ids=["reauth", "reconfigure"])
async def test_reauth_and_reconfigure_flow_email_already_configured(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    start_flow: str,
) -> None:
    """Test that the reauth and reconfigure flow abort for the email address of another config entry."""
    mock_config_entry.add_to_hass(hass)
    MockConfigEntry(
        domain=DOMAIN,
        title="Netz OÖ eService (other)",
        data={CONF_USERNAME: "other", CONF_PASSWORD: "other"},
        unique_id="other",
    ).add_to_hass(hass)

    result: ConfigFlowResult = await getattr(mock_config_entry, start_flow)(hass)
    result_confirm_step: ConfigFlowResult = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "username": "other",
            "password": "test",
        },
    )

    assert result_confirm_step["type"] is FlowResultType.ABORT
    assert result_confirm_step["reason"] == "already_configured"
    assert mock_config_entry.data == {CONF_USERNAME: "test", CONF_PASSWORD: "test"}


@pytest.mark.usefixtures("init_integration")
async def test_option_flow(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Test that the options flow saves all options."""
    result_init: ConfigFlowResult = await hass.config_entries.options.async_init(
        mock_config_entry.entry_id,
        data=None,
    )

    assert result_init["type"] is FlowResultType.FORM
    assert result_init["step_id"] == "init"
    assert not result_init.get("errors")
    assert result_init["data_schema"]

    assert list(result_init["data_schema"].schema.keys()) == [
        "frequent_updates",
        "show_revoked_energy_communities",
        "include_inactive_contract_account_data",
        "show_inactive_meter_points",
        "import_statistics_history",
    ]

    result_create_entry: ConfigFlowResult = await hass.config_entries.options.async_configure(
        result_init["flow_id"],
        user_input={
            "frequent_updates": False,
            "show_revoked_energy_communities": True,
            "include_inactive_contract_account_data": False,
            "show_inactive_meter_points": True,
            "import_statistics_history": False,
        },
    )
    await hass.async_block_till_done()

    assert result_create_entry["type"] is FlowResultType.CREATE_ENTRY
    assert result_create_entry["data"] == {
        "frequent_updates": False,
        "show_revoked_energy_communities": True,
        "include_inactive_contract_account_data": False,
        "show_inactive_meter_points": True,
        "import_statistics_history": False,
    }
    assert mock_config_entry.state is ConfigEntryState.LOADED


@pytest.mark.usefixtures("init_integration")
async def test_option_flow_defaults(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Test that the options flow uses the default values."""
    result_init: ConfigFlowResult = await hass.config_entries.options.async_init(
        mock_config_entry.entry_id,
        data=None,
    )

    result_create_entry: ConfigFlowResult = await hass.config_entries.options.async_configure(
        result_init["flow_id"],
        user_input={},
    )
    await hass.async_block_till_done()

    assert result_create_entry["type"] is FlowResultType.CREATE_ENTRY
    assert result_create_entry["data"] == {
        "frequent_updates": False,
        "show_revoked_energy_communities": False,
        "include_inactive_contract_account_data": True,
        "show_inactive_meter_points": False,
        "import_statistics_history": False,
    }
    assert mock_config_entry.state is ConfigEntryState.LOADED


@pytest.mark.usefixtures("mock_portal")
async def test_option_flow_when_integration_not_loaded(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Test that the options flow also works if the integration is not loaded."""
    # The changed options set up the config entry.

    mock_config_entry.add_to_hass(hass)

    result_init: ConfigFlowResult = await hass.config_entries.options.async_init(
        mock_config_entry.entry_id,
        data=None,
    )

    assert result_init["type"] is FlowResultType.FORM
    assert result_init["step_id"] == "init"
    assert not result_init.get("errors")

    result_create_entry: ConfigFlowResult = await hass.config_entries.options.async_configure(
        result_init["flow_id"],
        user_input={"show_inactive_meter_points": True},
    )
    await hass.async_block_till_done()

    assert result_create_entry["type"] is FlowResultType.CREATE_ENTRY
    assert result_create_entry["data"]["show_inactive_meter_points"] is True
    assert mock_config_entry.state is ConfigEntryState.LOADED
