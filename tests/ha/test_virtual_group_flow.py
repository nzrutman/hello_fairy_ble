"""Virtual group config flow, ordering, and group picture/power entities."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import pytest
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.hello_fairy_ble import RuntimeData
from custom_components.hello_fairy_ble import button as button_platform
from custom_components.hello_fairy_ble import switch as switch_platform
from custom_components.hello_fairy_ble.const import DOMAIN
from custom_components.hello_fairy_ble.light import HelloFairyGroupLight
from custom_components.hello_fairy_ble.number import HelloFairyGroupNumber
from custom_components.hello_fairy_ble.select import EFFECT_TO_WIRE, HelloFairyGroupSelect

A1 = "AA:BB:CC:DD:EE:01"
A2 = "AA:BB:CC:DD:EE:02"


def _add_curtains(hass):
    entries = []
    for index, address in enumerate((A1, A2), start=1):
        entry = MockConfigEntry(
            domain=DOMAIN,
            title=f"Curtain {index}",
            unique_id=address,
            data={"address": address, "name": f"Curtain {index}"},
        )
        entry.add_to_hass(hass)
        entries.append(entry)
    return entries


async def test_user_menu_offers_device_and_group(hass):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    assert result["type"] is FlowResultType.MENU
    assert set(result["menu_options"]) == {"device", "group"}


async def test_group_flow_creates_ordered_virtual_device(hass):
    _add_curtains(hass)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "group"}
    )
    assert result["step_id"] == "group"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"name": "Living room", "members": [A1, A2]}
    )
    assert result["step_id"] == "group_order"
    assert result["description_placeholders"] == {"name_0": "Curtain 1", "name_1": "Curtain 2"}

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"order_0": 2, "order_1": 1}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {
        "entry_type": "group",
        "name": "Living room",
        "members": [A2, A1],
    }
    assert result["title"] == "Living room"


@pytest.mark.parametrize("expected_lingering_timers", [True])
async def test_reconfigure_changes_order(hass):
    _add_curtains(hass)
    group = MockConfigEntry(
        domain=DOMAIN,
        title="Group",
        unique_id="group-AA:BB:CC:DD:EE:01-AA:BB:CC:DD:EE:02",
        data={"entry_type": "group", "name": "Group", "members": [A1, A2]},
    )
    group.add_to_hass(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "reconfigure", "entry_id": group.entry_id}
    )
    assert result["step_id"] == "reconfigure"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"name": "Group", "members": [A1, A2]}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"order_0": 2, "order_1": 1}
    )
    assert result["type"] is FlowResultType.ABORT
    assert group.data["members"] == [A2, A1]


async def test_group_power_and_picture_actions_fan_out(hass):
    entries = _add_curtains(hass)
    with patch("custom_components.hello_fairy_ble.async_setup_studio", new_callable=AsyncMock):
        from custom_components.hello_fairy_ble import async_setup

        assert await async_setup(hass, {})
    for entry in entries:
        entry.runtime_data = RuntimeData(
            SimpleNamespace(
                device_address=entry.data["address"],
                set_power=AsyncMock(),
                set_builtin_picture=AsyncMock(),
            ),
            Mock(),
        )

    await hass.services.async_call(
        DOMAIN, "curtain_group_power", {"addresses": [A1, A2], "state": True}, blocking=True
    )
    for entry in entries:
        entry.runtime_data.coordinator.set_power.assert_awaited_once_with(True, force=True)

    await hass.services.async_call(
        DOMAIN,
        "curtain_group_picture",
        {
            "addresses": [A1, A2],
            "primary": 1,
            "variant": 1,
            "speed": 25,
            "direction": 2,
            "brightness": 80,
        },
        blocking=True,
    )
    for entry in entries:
        entry.runtime_data.coordinator.set_builtin_picture.assert_awaited_once_with(1, 1, 25, 2, 80)


async def test_group_light_and_picture_numbers_call_group_actions(hass):
    group = MockConfigEntry(
        domain=DOMAIN,
        title="Group",
        unique_id="group-test",
        data={"entry_type": "group", "name": "Group", "members": [A1, A2]},
    )
    group.add_to_hass(hass)
    entity_light = HelloFairyGroupLight(hass, group)
    entity_light.async_write_ha_state = Mock()
    number_speed = HelloFairyGroupNumber(hass, group, "speed", 0, 100)
    number_speed.async_write_ha_state = Mock()
    number_brightness = HelloFairyGroupNumber(hass, group, "brightness", 0, 100)
    number_brightness.async_write_ha_state = Mock()

    with patch.object(type(hass.services), "async_call", new_callable=AsyncMock) as call:
        await entity_light.async_turn_on()
        assert call.await_args.args[1] == "curtain_group_power"
        assert entity_light.is_on is True

        await number_speed.async_set_native_value(25)
        payload = call.await_args.args[2]
        assert payload["speed"] == 25
        assert number_speed.native_value == 25

        await number_brightness.async_set_native_value(80)
        payload = call.await_args.args[2]
        assert payload["speed"] == 25 and payload["brightness"] == 80


async def test_group_mode_and_effect_selects(hass):
    group = MockConfigEntry(
        domain=DOMAIN,
        title="Group",
        unique_id="group-select-test",
        data={"entry_type": "group", "name": "Group", "members": [A1, A2]},
    )
    group.add_to_hass(hass)
    mode = HelloFairyGroupSelect(
        hass, group, "operating_mode", ("Picture", "Color", "Sound"), "mdi:palette"
    )
    effect = HelloFairyGroupSelect(
        hass,
        group,
        "effect",
        ("Still", "Up", "Down", "Left", "Right", "Blink", "Breathe"),
        "mdi:arrow-up-down",
    )
    mode.async_write_ha_state = Mock()
    effect.async_write_ha_state = Mock()
    assert effect.current_option == "Right"

    with patch.object(type(hass.services), "async_call", new_callable=AsyncMock) as call:
        await effect.async_select_option("Up")
        assert call.await_args.args[1] == "curtain_group_picture"
        assert call.await_args.args[2]["direction"] == EFFECT_TO_WIRE["Up"]
        assert effect.current_option == "Up"

        await mode.async_select_option("Sound")
        assert call.await_args.args[1] == "curtain_group_mode"
        assert call.await_args.args[2]["mode"] == "Sound"
        assert mode.current_option == "Sound"


async def test_switch_platform_skips_virtual_group_entries():
    group = MockConfigEntry(
        domain=DOMAIN,
        title="Group",
        unique_id="group-switch-test",
        data={"entry_type": "group", "name": "Group", "members": [A1, A2]},
    )
    add = Mock()
    await switch_platform.async_setup_entry(Mock(), group, add)
    # Should add only the group music auto-color switch
    add.assert_called_once()
    entities = add.call_args[0][0]
    assert len(entities) == 1
    assert entities[0]._attr_translation_key == "music_auto_colour"


async def test_button_platform_skips_virtual_group_entries():
    group = MockConfigEntry(
        domain=DOMAIN,
        title="Group",
        unique_id="group-button-test",
        data={"entry_type": "group", "name": "Group", "members": [A1, A2]},
    )
    add = Mock()
    await button_platform.async_setup_entry(Mock(), group, add)
    add.assert_not_called()


def test_group_light_is_off_not_unknown_without_device_report(hass):
    group = MockConfigEntry(
        domain=DOMAIN,
        title="Group",
        unique_id="group-default-state",
        data={"entry_type": "group", "name": "Group", "members": [A1, A2]},
    )
    group.add_to_hass(hass)
    entity = HelloFairyGroupLight(hass, group)
    assert entity.is_on is False
