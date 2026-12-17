"""Curtain control completion tests: picture fields, group persistence and recovery."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType, InvalidData
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.data_entry_flow import FlowManagerResourceView
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.hello_fairy_ble import RuntimeData, async_setup
from custom_components.hello_fairy_ble.const import DOMAIN
from custom_components.hello_fairy_ble.coordinator import HelloFairyCoordinator
from custom_components.hello_fairy_ble.diagnostics import async_get_config_entry_diagnostics
from custom_components.hello_fairy_ble.number import HelloFairyCurtainNumber

from .conftest import ADDRESS

SECOND = "AA:BB:CC:DD:EE:02"


@pytest.mark.parametrize(
    "members",
    [pytest.param([], id="empty"), pytest.param([SECOND, ADDRESS], id="saved")],
)
async def test_connection_form_serializes(hass: HomeAssistant, members: list[str]) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Curtain",
        unique_id=ADDRESS,
        data={"address": ADDRESS, "name": "Curtain"},
        options={"group_members": members, "idle_disconnect_seconds": 5},
    )
    entry.add_to_hass(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "connection"}
    )

    fields = FlowManagerResourceView(hass.config_entries.options)._prepare_result_json(result)[
        "data_schema"
    ]
    assert fields[0]["name"] == "group_members"
    assert fields[0]["selector"]["text"]["multiple"] is True
    assert fields[0]["default"] == members
    assert fields[1]["name"] == "idle_disconnect_seconds"
    assert fields[1]["default"] == 5


def _bare_coordinator():
    entry = SimpleNamespace(options={})
    coordinator = SimpleNamespace(
        device_address=ADDRESS,
        device_name="Curtain",
        config_entry=entry,
        curtain_controls={"picture": {"direction": 3, "speed": 20}},
        curtain_profile_captured=True,
        last_update_success=True,
        async_add_listener=Mock(return_value=lambda: None),
        set_picture_primary=AsyncMock(),
        set_picture_variant=AsyncMock(),
        set_picture_direction=AsyncMock(),
        set_picture_speed=AsyncMock(),
    )
    return entry, coordinator


def _entry(hass):
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Curtain",
        unique_id=ADDRESS,
        data={"address": ADDRESS, "name": "Curtain"},
    )
    entry.add_to_hass(hass)
    coordinator = SimpleNamespace(
        device_address=ADDRESS,
        device_name="Curtain",
        config_entry=entry,
        configure_native_group=AsyncMock(),
        release_native_group=AsyncMock(),
        curtain_controls={"picture": {"direction": 3, "speed": 20}},
        curtain_profile_captured=True,
        last_update_success=True,
        async_add_listener=Mock(return_value=lambda: None),
        set_picture_primary=AsyncMock(),
        set_picture_variant=AsyncMock(),
        set_picture_direction=AsyncMock(),
        set_picture_speed=AsyncMock(),
    )
    entry.runtime_data = RuntimeData(coordinator, Mock())
    return entry, coordinator


@pytest.mark.parametrize(
    "control,value",
    [
        ("picture_primary", 14),
        ("picture_variant", 4),
        ("picture_speed", 25),
        ("picture_direction", 3),
    ],
)
async def test_picture_number_entities_use_bounded_captured_fields(control, value):
    entry, coordinator = _bare_coordinator()
    entity = HelloFairyCurtainNumber(
        coordinator,
        control,
        0,
        {
            "picture_variant": 255,
            "picture_primary": 255,
            "picture_speed": 100,
            "picture_direction": 5,
        }[control],
    )
    entity.async_write_ha_state = Mock()
    assert entity.available
    await entity.async_set_native_value(value)
    getattr(coordinator, f"set_{control}").assert_awaited_once_with(value)


async def test_picture_number_rejects_out_of_range():
    entry, coordinator = _bare_coordinator()
    entity = HelloFairyCurtainNumber(coordinator, "picture_direction", 0, 5)
    with pytest.raises(ValueError):
        await entity.async_set_native_value(6)


async def test_options_flow_persists_ordered_group_members(hass, socket_enabled):
    entry, coordinator = _entry(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.MENU
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "connection"}
    )
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {"group_members": [ADDRESS, SECOND], "idle_disconnect_seconds": 0},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options["group_members"] == [ADDRESS, SECOND]


async def test_options_flow_rejects_duplicate_members(hass, socket_enabled):
    entry, coordinator = _entry(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "connection"}
    )
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {"group_members": [ADDRESS, ADDRESS], "idle_disconnect_seconds": 0},
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"group_members": "duplicate_members"}


async def test_options_flow_rejects_too_many_members(hass: HomeAssistant) -> None:
    entry, _ = _entry(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "connection"}
    )
    with pytest.raises(InvalidData):
        await hass.config_entries.options.async_configure(
            result["flow_id"],
            {"group_members": [str(index) for index in range(9)], "idle_disconnect_seconds": 0},
        )


async def test_group_action_persists_members_and_reports_partial_failure(hass):
    entry, coordinator = _entry(hass)
    from unittest.mock import patch

    with patch("custom_components.hello_fairy_ble.async_setup_studio", new_callable=AsyncMock):
        assert await async_setup(hass, {})
    await hass.services.async_call(
        DOMAIN, "curtain_configure_group", {"addresses": [ADDRESS]}, blocking=True
    )
    assert entry.options["group_members"] == [ADDRESS]

    coordinator.configure_native_group.side_effect = ValueError("device refused")
    with pytest.raises(ServiceValidationError, match="partially configured"):
        await hass.services.async_call(
            DOMAIN, "curtain_configure_group", {"addresses": [ADDRESS]}, blocking=True
        )
    # Failed transactions never overwrite previously persisted membership.
    assert entry.options["group_members"] == [ADDRESS]


async def test_group_reapply_is_throttled_and_profile_gated(monkeypatch):
    monkeypatch.setattr(
        "custom_components.hello_fairy_ble.coordinator.time",
        SimpleNamespace(monotonic=lambda: 10.0),
    )
    entry, _ = _bare_coordinator()
    reapply = object.__new__(HelloFairyCoordinator)
    reapply.config_entry = entry
    reapply.device_address = ADDRESS
    reapply._last_group_reapply = None
    reapply.configure_native_group = AsyncMock()
    reapply._api = SimpleNamespace(curtain_profile_captured=False)
    await reapply.async_maybe_reapply_group()
    reapply.configure_native_group.assert_not_awaited()

    reapply._api.curtain_profile_captured = True
    entry.options.update({"group_members": [SECOND, ADDRESS]})
    await reapply.async_maybe_reapply_group()
    reapply.configure_native_group.assert_awaited_once_with(1, 2, 1)
    await reapply.async_maybe_reapply_group()
    reapply.configure_native_group.assert_awaited_once()


async def test_diagnostics_expose_requested_values_without_addresses(hass):
    entry, coordinator = _entry(hass)
    coordinator.studio_snapshot = {
        "device_info": {"model": "BSL78A", "firmware": "4.5.1"},
        "reported": {"power": True, "mode": 2},
        "diy_supported": False,
        "last_upload": {},
    }
    coordinator.curtain_controls = {
        "flip": True,
        "remote": False,
        "picture": {"direction": 3},
        "group": {"role": 1},
    }
    result = await async_get_config_entry_diagnostics(hass, entry)
    assert result["requested_curtain_controls"]["flip_requested"] is True
    assert result["requested_curtain_controls"]["group_role"] == 1
    assert ADDRESS not in str(result)


async def test_speed_change_retransmits_complete_d8_configuration():
    coordinator = object.__new__(HelloFairyCoordinator)
    coordinator._api = SimpleNamespace(
        requested_picture={
            "primary": 9,
            "variant": 4,
            "speed": 70,
            "direction": 0,
            "brightness": 100,
        },
        set_builtin_picture=AsyncMock(),
    )
    coordinator._async_push_data = Mock()
    await coordinator.set_picture_speed(25)
    coordinator._api.set_builtin_picture.assert_awaited_once_with(9, 4, 25, 0, 100)
