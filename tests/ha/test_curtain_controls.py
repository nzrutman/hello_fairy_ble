"""HA surface tests for the captured BSL78A curtain controls."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import pytest
from homeassistant.exceptions import ServiceValidationError
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.hello_fairy_ble import RuntimeData, async_setup
from custom_components.hello_fairy_ble.const import DOMAIN
from custom_components.hello_fairy_ble.switch import HelloFairyCurtainSwitch

from .conftest import ADDRESS


def _entry(hass):
    entry = MockConfigEntry(
        domain=DOMAIN, title="Curtain", unique_id=ADDRESS, data={"address": ADDRESS}
    )
    entry.add_to_hass(hass)
    coordinator = SimpleNamespace(
        device_name="Test curtain",
        device_address=ADDRESS,
        sync_curtain_clock=AsyncMock(),
        set_builtin_picture=AsyncMock(),
        set_curtain_music=AsyncMock(),
        configure_native_group=AsyncMock(),
        release_native_group=AsyncMock(),
        curtain_profile_captured=True,
        curtain_controls={"flip": None, "remote": None, "picture": None},
        config_entry=entry,
        set_flip=AsyncMock(),
        set_remote=AsyncMock(),
        set_picture_primary=AsyncMock(),
        set_picture_variant=AsyncMock(),
        set_picture_direction=AsyncMock(),
        last_update_success=True,
        async_add_listener=Mock(return_value=lambda: None),
    )
    entry.runtime_data = RuntimeData(coordinator, Mock())
    return coordinator


async def test_curtain_actions_use_the_configured_coordinator(hass):
    coordinator = _entry(hass)
    with patch("custom_components.hello_fairy_ble.async_setup_studio", new_callable=AsyncMock):
        assert await async_setup(hass, {})

    await hass.services.async_call(
        DOMAIN,
        "curtain_sync_clock",
        {"address": ADDRESS, "epoch": 1795788379},
        blocking=True,
    )
    coordinator.sync_curtain_clock.assert_awaited_once_with(1795788379, sign=0, offset_minutes=0)

    await hass.services.async_call(
        DOMAIN,
        "curtain_set_builtin_picture",
        {
            "address": ADDRESS,
            "primary": 14,
            "variant": 4,
            "speed": 25,
            "direction": 0,
            "brightness": 100,
        },
        blocking=True,
    )
    coordinator.set_builtin_picture.assert_awaited_once_with(14, 4, 25, 0, 100)

    await hass.services.async_call(
        DOMAIN,
        "curtain_set_music",
        {
            "address": ADDRESS,
            "mode": 4,
            "sensitivity": 1,
            "brightness": 100,
            "hue": 0,
            "saturation": 100,
            "auto_color": True,
        },
        blocking=True,
    )
    coordinator.set_curtain_music.assert_awaited_once_with(4, 1, 100, 0, 100, True)

    await hass.services.async_call(
        DOMAIN, "curtain_configure_group", {"addresses": [ADDRESS]}, blocking=True
    )
    coordinator.configure_native_group.assert_awaited_once_with(0, 1, 1)

    await hass.services.async_call(
        DOMAIN, "curtain_release_group", {"addresses": [ADDRESS]}, blocking=True
    )
    coordinator.release_native_group.assert_awaited_once()


async def test_group_action_rejects_duplicate_members_before_sending(hass):
    coordinator = _entry(hass)
    with patch("custom_components.hello_fairy_ble.async_setup_studio", new_callable=AsyncMock):
        assert await async_setup(hass, {})
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN, "curtain_configure_group", {"addresses": [ADDRESS, ADDRESS]}, blocking=True
        )
    coordinator.configure_native_group.assert_not_awaited()


async def test_write_only_switch_reports_requested_state(hass):
    coordinator = _entry(hass)
    entity = HelloFairyCurtainSwitch(coordinator, "flip", "Image flip")
    entity.async_write_ha_state = Mock()
    assert entity.available
    assert entity.is_on is None
    assert entity.extra_state_attributes["device_confirmed"] is False

    await entity.async_turn_on()
    coordinator.set_flip.assert_awaited_once_with(True)

    coordinator.curtain_controls = {"flip": True, "remote": False}
    assert entity.is_on is True
    coordinator.curtain_profile_captured = False
    assert not entity.available
