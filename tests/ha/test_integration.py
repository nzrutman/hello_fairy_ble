"""Exercise real HA services, config entries and coordinator lifecycle.
Generated with aurora@aurora-smart-home (ha-integration-dev skill)
https://github.com/tonylofgren/aurora-smart-home
"""

import asyncio
from collections.abc import Iterable
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import pytest
from bleak.backends.device import BLEDevice
from homeassistant.components import bluetooth
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity import Entity
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components import hello_fairy_ble as integration
from custom_components.hello_fairy_ble.const import DOMAIN
from custom_components.hello_fairy_ble.coordinator import HelloFairyCoordinator
from custom_components.hello_fairy_ble.light import HelloFairyLight
from custom_components.hello_fairy_ble.pixel_protocol import build_packet

from .conftest import ADDRESS


@pytest.fixture
def entry(hass):
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Test curtain",
        unique_id=ADDRESS,
        state=ConfigEntryState.SETUP_IN_PROGRESS,
        data={"address": ADDRESS, "name": "Test curtain"},
    )
    entry.add_to_hass(hass)
    return entry


@pytest.fixture
def ble_discovery():
    with (
        patch.object(
            bluetooth,
            "async_ble_device_from_address",
            return_value=BLEDevice(ADDRESS, "String", {}),
        ) as lookup,
        patch.object(bluetooth, "async_register_callback", return_value=Mock()) as register,
    ):
        yield lookup, register


@pytest.mark.parametrize(("already_visible", "power"), [(True, False), (False, True)])
async def test_initial_status_on_first_sighting(
    hass, entry, ble_discovery, client, already_visible, power
):
    from .test_string_patterns import M4_INFO_PACKET

    lookup, register = ble_discovery
    device = lookup.return_value
    if not already_visible:
        lookup.return_value = None
    requested, reply = asyncio.Event(), asyncio.Event()

    async def write(uuid, packet, response):
        if packet == bytes.fromhex("aa0000aa"):
            data = M4_INFO_PACKET
        else:
            assert packet == bytes.fromhex("aa0100ab")
            requested.set()
            await reply.wait()
            data = build_packet(0x01, [0, 0, 0, int(power), 2, 201, 0, 100])
        await client.start_notify.await_args.args[1](None, bytearray(data))

    client.write_gatt_char.side_effect = write
    with patch(
        "bleak_retry_connector.establish_connection", AsyncMock(return_value=client)
    ) as connect:
        coordinator = HelloFairyCoordinator(hass, entry)
        light = HelloFairyLight(coordinator)
        discover = register.call_args.args[1]
        try:
            async with asyncio.timeout(2):
                await coordinator.async_config_entry_first_refresh()
                await hass.async_block_till_done()
                if not already_visible:
                    assert not light.available
                    connect.assert_not_awaited()
                    lookup.return_value = device
                    discover(
                        SimpleNamespace(device=device), bluetooth.BluetoothChange.ADVERTISEMENT
                    )
                await requested.wait()
                assert light.available and light.is_on is None
                discover(SimpleNamespace(device=device), bluetooth.BluetoothChange.ADVERTISEMENT)
                await hass.async_block_till_done()
                reply.set()
                await hass.async_block_till_done(wait_background_tasks=True)
            assert light.is_on is power
            await coordinator.async_refresh()
            await hass.async_block_till_done(wait_background_tasks=True)
            assert [call.args[1].hex() for call in client.write_gatt_char.await_args_list] == [
                "aa0000aa",
                "aa0100ab",
            ]
        finally:
            reply.set()
            await coordinator.async_shutdown()


async def test_failed_initial_read_leaves_manual_refresh_available(
    hass, entry, ble_discovery, caplog
):
    coordinator = HelloFairyCoordinator(hass, entry)
    with patch.object(
        coordinator._api, "request_status", side_effect=[TimeoutError("no reply"), {"power": False}]
    ) as read:
        await coordinator.async_config_entry_first_refresh()
        await hass.async_block_till_done(wait_background_tasks=True)
        await coordinator.async_refresh()
        await hass.async_block_till_done(wait_background_tasks=True)
        read.assert_awaited_once()
        assert coordinator.last_update_success and coordinator.data.state is None
        assert "no reply" in caplog.text
        assert await coordinator.request_status() == {"power": False}
        await coordinator.async_shutdown()


async def test_shutdown_cancels_pending_initial_connection(hass, entry, ble_discovery):
    pending = hass.loop.create_future()
    started = asyncio.Event()

    async def connect(*args, **kwargs):
        started.set()
        return await pending

    with patch("bleak_retry_connector.establish_connection", side_effect=connect):
        coordinator = HelloFairyCoordinator(hass, entry)
        async with asyncio.timeout(2):
            await coordinator.async_config_entry_first_refresh()
            await started.wait()
            await coordinator.async_shutdown()
        assert pending.cancelled()


async def test_real_entry_runtime_and_unload(hass, entry):
    coordinator = SimpleNamespace(
        async_config_entry_first_refresh=AsyncMock(), async_shutdown=AsyncMock()
    )
    with (
        patch.object(integration, "HelloFairyCoordinator", return_value=coordinator),
        patch.object(hass.config_entries, "async_forward_entry_setups", AsyncMock()) as forward,
        patch.object(hass.config_entries, "async_unload_platforms", AsyncMock(return_value=True)),
        patch.object(integration, "async_register_studio_panel", AsyncMock()),
        patch.object(integration, "async_remove_studio_if_unused", Mock()),
    ):
        assert await integration.async_setup_entry(hass, entry)
        assert entry.runtime_data.coordinator is coordinator
        assert [p.value for p in forward.await_args.args[1]] == [
            "light",
            "number",
            "button",
            "switch",
            "select",
            "binary_sensor",
        ]
        assert await integration.async_unload_entry(hass, entry)
        assert entry.runtime_data is None
        coordinator.async_shutdown.assert_awaited_once()


async def test_failed_platform_setup_releases_connection(hass, entry):
    coordinator = SimpleNamespace(
        async_config_entry_first_refresh=AsyncMock(), async_shutdown=AsyncMock()
    )
    with (
        patch.object(integration, "HelloFairyCoordinator", return_value=coordinator),
        patch.object(
            hass.config_entries,
            "async_forward_entry_setups",
            AsyncMock(side_effect=RuntimeError("setup failed")),
        ),
    ):
        with pytest.raises(RuntimeError, match="setup failed"):
            await integration.async_setup_entry(hass, entry)
    assert entry.runtime_data is None
    coordinator.async_shutdown.assert_awaited_once()


async def test_failed_unload_keeps_runtime(hass, entry):
    runtime = integration.RuntimeData(SimpleNamespace(async_shutdown=AsyncMock()), Mock())
    entry.runtime_data = runtime
    with patch.object(hass.config_entries, "async_unload_platforms", AsyncMock(return_value=False)):
        assert not await integration.async_unload_entry(hass, entry)
    assert entry.runtime_data is runtime
    runtime.cancel_update_listener.assert_not_called()


async def setup_services(hass):
    with patch.object(integration, "async_setup_studio", AsyncMock()):
        assert await integration.async_setup(hass, {})


@pytest.mark.parametrize("pixels", [[0] * 399, [True] * 400, [181] * 400])
async def test_real_service_rejects_invalid_frames(hass, pixels):
    await setup_services(hass)
    target = SimpleNamespace(set_frame=AsyncMock())
    with patch.object(integration, "_coordinator_for_address", return_value=target):
        with pytest.raises(ServiceValidationError):
            await hass.services.async_call(
                DOMAIN, "set_frame", {"address": ADDRESS, "pixels": pixels}, blocking=True
            )
    target.set_frame.assert_not_awaited()


async def test_service_transport_errors_are_normal_ha_errors(hass):
    await setup_services(hass)
    target = SimpleNamespace(set_frame=AsyncMock(side_effect=ConnectionError("radio unavailable")))
    with patch.object(integration, "_coordinator_for_address", return_value=target):
        with pytest.raises(HomeAssistantError, match="radio unavailable"):
            await hass.services.async_call(
                DOMAIN, "set_frame", {"address": ADDRESS, "pixels": [0] * 400}, blocking=True
            )


async def test_virtual_frame_stops_at_first_failure(hass):
    await setup_services(hass)
    first = SimpleNamespace(set_frame=AsyncMock(side_effect=ConnectionError("first failed")))
    second = SimpleNamespace(set_frame=AsyncMock())
    with patch.object(integration, "_coordinator_for_address", side_effect=[first, second]):
        with pytest.raises(HomeAssistantError):
            await hass.services.async_call(
                DOMAIN,
                "set_virtual_frame",
                {"addresses": [ADDRESS, "AA:BB:CC:DD:EE:02"], "pixels": [0] * 800},
                blocking=True,
            )
    second.set_frame.assert_not_awaited()


async def test_duplicate_virtual_addresses_rejected(hass):
    await setup_services(hass)
    with pytest.raises(ServiceValidationError, match="unique"):
        await hass.services.async_call(
            DOMAIN,
            "set_virtual_frame",
            {"addresses": [ADDRESS, ADDRESS], "pixels": [0] * 800},
            blocking=True,
        )


@pytest.mark.parametrize(
    "kind,movement", [("animation", "left"), ("unknown", "still"), ("picture", "unknown")]
)
async def test_real_playback_schema_and_handler(hass, kind, movement):
    await setup_services(hass)
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN,
            "set_diy_playback",
            {
                "address": ADDRESS,
                "kind": kind,
                "movement": movement,
                "speed": 50,
                "brightness": 100,
            },
            blocking=True,
        )


@pytest.mark.parametrize(
    "service,payload",
    [
        ("set_frame", {"address": ADDRESS, "pixels": [0] * 399}),
        ("set_frame", {"address": ADDRESS, "pixels": [181] * 400}),
        ("set_pixel", {"address": ADDRESS, "x": 0, "y": 0}),
        ("set_pixel", {"address": ADDRESS, "x": 0, "y": 0, "rgb": [255, 0, 0], "color_byte": 0}),
        ("set_pixel", {"address": ADDRESS, "x": 0, "y": 0, "color_byte": 181}),
        (
            "set_two_picture_animation",
            {"address": ADDRESS, "experimental": True, "frames": [[0] * 400, [0] * 399]},
        ),
        (
            "set_diy_playback",
            {
                "address": ADDRESS,
                "kind": "animation",
                "movement": "left",
                "speed": 50,
                "brightness": 100,
            },
        ),
        ("set_virtual_frame", {"addresses": [ADDRESS], "pixels": [0] * 399}),
        ("set_virtual_frame", {"addresses": [ADDRESS, ADDRESS], "pixels": [0] * 800}),
        ("set_virtual_frame", {"addresses": [ADDRESS, "AA:BB:CC:DD:EE:02"], "pixels": [0] * 800}),
        *[
            (service, {"address": "AA:BB:CC:DD:EE:02", **payload})
            for service, payload in [
                ("enter_draw_mode", {}),
                ("clear_matrix", {}),
                ("test_pattern", {}),
                ("set_frame", {"pixels": [0] * 400}),
                ("set_pixel", {"x": 0, "y": 0, "color_byte": 0}),
                (
                    "set_two_picture_animation",
                    {"experimental": True, "frames": [[0] * 400, [0] * 400]},
                ),
                (
                    "set_diy_playback",
                    {"kind": "picture", "movement": "still", "speed": 50, "brightness": 100},
                ),
            ]
        ],
    ],
)
async def test_invalid_service_preserves_running_playlist(hass, hass_storage, service, payload):
    from custom_components.hello_fairy_ble.library import async_setup_library

    from .test_library import curtain, saved

    await setup_services(hass)
    library = await async_setup_library(hass)
    target = curtain(hass)
    for name in ("set_pixel", "clear_pixels", "enter_draw_mode"):
        setattr(target, name, AsyncMock())
    await saved(library)
    entered = asyncio.Event()
    original_hold = library._hold

    async def hold(seconds):
        entered.set()
        await original_hold(86400)

    with patch.object(library, "_hold", hold):
        await library.command("start", {"addresses": [ADDRESS]})
        await asyncio.wait_for(entered.wait(), 1)
        task = library._task
        writes = [
            getattr(target, name)
            for name in (
                "set_pixel",
                "clear_pixels",
                "enter_draw_mode",
                "set_frame",
                "set_two_picture_animation",
                "set_diy_playback",
            )
        ]
        for write in writes:
            write.reset_mock()
        try:
            with pytest.raises(ServiceValidationError):
                await hass.services.async_call(DOMAIN, service, payload, blocking=True)
            assert library.active
            assert library._task is task
            assert library.status["state"] == "holding"
            assert not library._stop.is_set()
            for write in writes:
                write.assert_not_awaited()
        finally:
            await library.stop()


async def test_valid_service_stops_playlist_before_manual_write(hass, hass_storage):
    from custom_components.hello_fairy_ble.library import async_setup_library

    from .test_library import curtain, saved

    await setup_services(hass)
    library = await async_setup_library(hass)
    target = curtain(hass)
    await saved(library)
    entered = asyncio.Event()
    original_hold = library._hold

    async def hold(seconds):
        entered.set()
        await original_hold(86400)

    async def manual_write(pixels):
        assert not library.active
        assert pixels == [255] * 400

    with patch.object(library, "_hold", hold):
        await library.command("start", {"addresses": [ADDRESS]})
        await asyncio.wait_for(entered.wait(), 1)
        target.set_frame.reset_mock()
        target.set_frame.side_effect = manual_write
        try:
            await hass.services.async_call(
                DOMAIN, "set_frame", {"address": ADDRESS, "pixels": [255] * 400}, blocking=True
            )
            target.set_frame.assert_awaited_once()
            assert not library.active
        finally:
            await library.stop()


async def test_device_profile_is_remembered_across_restarts(hass, entry):
    from custom_components.hello_fairy_ble.const import CONF_DEVICE_PROFILE
    from custom_components.hello_fairy_ble.string_studio import device_kind, reported_led_count

    from .conftest import INFO_PACKET
    from .test_string_patterns import M4_INFO_PACKET, M4_PROFILE

    with (
        patch(
            "custom_components.hello_fairy_ble.coordinator.bluetooth.async_ble_device_from_address",
            return_value=None,
        ),
        patch(
            "custom_components.hello_fairy_ble.coordinator.bluetooth.async_register_callback",
            return_value=Mock(),
        ),
    ):
        coordinator = HelloFairyCoordinator(hass, entry)
        assert device_kind(coordinator) == "unknown"  # never read
        await coordinator._api._handle_notification(None, bytearray(M4_INFO_PACKET))
        assert entry.data[CONF_DEVICE_PROFILE] == M4_PROFILE
        assert entry.data["address"] == ADDRESS  # the rest of the entry is kept

        # The same profile again does not rewrite the entry.
        with patch.object(hass.config_entries, "async_update_entry") as update:
            await coordinator._api._handle_notification(None, bytearray(M4_INFO_PACKET))
            update.assert_not_called()
        await coordinator.async_shutdown()

        # After a restart nothing has been read on the new link, but the type is known.
        restarted = HelloFairyCoordinator(hass, entry)
        assert restarted.studio_snapshot["device_info"] is None
        assert device_kind(restarted) == "string"
        assert reported_led_count(restarted) == 50

        # A read that finds a different profile replaces the stored one.
        await restarted._api._handle_notification(None, bytearray(INFO_PACKET))
        assert entry.data[CONF_DEVICE_PROFILE]["led_count"] == 400
        assert device_kind(restarted) == "curtain"
        assert reported_led_count(restarted) is None
        await restarted.async_shutdown()


async def test_stored_profile_change_does_not_reload_the_entry(hass, entry):
    coordinator = SimpleNamespace(
        idle_disconnect_seconds=0,
        _async_update_data=AsyncMock(return_value="data"),
        async_set_updated_data=Mock(),
    )
    entry.runtime_data = integration.RuntimeData(coordinator, Mock())
    with patch.object(hass.config_entries, "async_reload", AsyncMock()) as reload:
        await integration._async_update_listener(hass, entry)
    reload.assert_not_awaited()
    coordinator.async_set_updated_data.assert_called_once_with("data")


@pytest.mark.parametrize(
    ("is_string", "expected"),
    [
        pytest.param(
            True,
            {"preset", "speed"},
            id="string",
        ),
        pytest.param(
            False,
            {
                "preset",
                "speed",
                "picture_primary",
                "picture_variant",
                "picture_speed",
                "music_sensitivity",
                "timer",
                "flip",
                "remote",
                "music_auto_colour",
                "operating_mode",
                "effect",
                "music_style",
                "in_group",
            },
            id="curtain-or-unknown",
        ),
    ],
)
async def test_device_controls_follow_profile(
    hass: HomeAssistant, entry: MockConfigEntry, is_string: bool, expected: set[str]
) -> None:
    from custom_components.hello_fairy_ble import binary_sensor, number, select, switch

    coordinator = SimpleNamespace(device_address=ADDRESS, device_name="Test", hass=hass)
    entry.runtime_data = integration.RuntimeData(coordinator, Mock(), is_string)
    entities: list[Entity] = []

    def add_entities(added: Iterable[Entity], update_before_add: bool = False) -> None:
        entities.extend(added)

    for platform in (binary_sensor, number, select, switch):
        await platform.async_setup_entry(hass, entry, add_entities)

    assert {entity.unique_id.removeprefix(f"{ADDRESS}_") for entity in entities} == expected


async def test_string_removes_only_obsolete_registered_controls(
    hass: HomeAssistant, entry: MockConfigEntry
) -> None:
    registry = er.async_get(hass)
    stale = [
        registry.async_get_or_create(platform, DOMAIN, f"{ADDRESS}_{key}", config_entry=entry)
        for platform, key in (
            (Platform.BINARY_SENSOR, "in_group"),
            (Platform.NUMBER, "picture_primary"),
            (Platform.NUMBER, "timer"),
            (Platform.NUMBER, "music_hue"),
            (Platform.SELECT, "effect"),
            (Platform.SWITCH, "flip"),
            (Platform.SWITCH, "remote"),
            (Platform.SWITCH, "music_auto_colour"),
        )
    ]
    retained = registry.async_get_or_create(
        Platform.NUMBER, DOMAIN, f"{ADDRESS}_speed", config_entry=entry
    )
    other_entry = MockConfigEntry(domain=DOMAIN, unique_id="other")
    other_entry.add_to_hass(hass)
    other = registry.async_get_or_create(
        Platform.NUMBER, DOMAIN, f"{ADDRESS}_picture_variant", config_entry=other_entry
    )

    integration._remove_string_curtain_entities(hass, entry)

    assert all(registry.async_get(entity.entity_id) is None for entity in stale)
    assert registry.async_get(retained.entity_id) is not None
    assert registry.async_get(other.entity_id) is not None


@pytest.mark.parametrize(
    ("was_string", "profile"),
    [
        pytest.param(False, "string", id="identified-string"),
        pytest.param(True, "curtain", id="changed-to-curtain"),
    ],
)
async def test_profile_kind_change_reloads_controls(
    hass: HomeAssistant, entry: MockConfigEntry, was_string: bool, profile: str
) -> None:
    from custom_components.hello_fairy_ble.const import CONF_DEVICE_PROFILE

    from .conftest import CAPABILITIES
    from .test_string_patterns import M4_PROFILE

    entry.runtime_data = integration.RuntimeData(SimpleNamespace(), Mock(), was_string)
    hass.config_entries.async_update_entry(
        entry,
        data={
            **entry.data,
            CONF_DEVICE_PROFILE: M4_PROFILE if profile == "string" else CAPABILITIES,
        },
    )
    with patch.object(hass.config_entries, "async_reload", AsyncMock()) as reload:
        await integration._async_update_listener(hass, entry)
    reload.assert_awaited_once_with(entry.entry_id)


async def test_discovered_string_removes_existing_curtain_entities(
    hass: HomeAssistant, ble_discovery: tuple[Mock, Mock]
) -> None:
    from .test_string_patterns import M4_PROFILE

    ble_discovery[0].return_value = None
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=ADDRESS,
        data={"address": ADDRESS, "name": "Test string"},
    )
    entry.add_to_hass(hass)
    with (
        patch.object(integration, "async_setup_studio", AsyncMock()),
        patch.object(integration, "async_register_studio_panel", AsyncMock()),
        patch.object(integration, "async_remove_studio_if_unused"),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        registry = er.async_get(hass)
        assert registry.async_get_entity_id(Platform.NUMBER, DOMAIN, f"{ADDRESS}_timer")
        assert registry.async_get_entity_id(Platform.SWITCH, DOMAIN, f"{ADDRESS}_remote")
        assert registry.async_get_entity_id(Platform.BINARY_SENSOR, DOMAIN, f"{ADDRESS}_in_group")
        entry.runtime_data.coordinator._async_device_info_read(M4_PROFILE)
        await hass.async_block_till_done()

        assert entry.runtime_data.is_string
        assert registry.async_get_entity_id(Platform.NUMBER, DOMAIN, f"{ADDRESS}_timer") is None
        assert registry.async_get_entity_id(Platform.SELECT, DOMAIN, f"{ADDRESS}_effect") is None
        assert registry.async_get_entity_id(Platform.SWITCH, DOMAIN, f"{ADDRESS}_flip") is None
        assert registry.async_get_entity_id(Platform.SWITCH, DOMAIN, f"{ADDRESS}_remote") is None
        assert (
            registry.async_get_entity_id(Platform.BINARY_SENSOR, DOMAIN, f"{ADDRESS}_in_group")
            is None
        )
        assert registry.async_get_entity_id(Platform.NUMBER, DOMAIN, f"{ADDRESS}_speed")
        assert await hass.config_entries.async_unload(entry.entry_id)
