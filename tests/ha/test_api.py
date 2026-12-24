"""Public regression tests against real HA and Bleak imports (ha-integration-dev skill).
https://github.com/tonylofgren/aurora-smart-home
"""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import pytest
from bleak import BleakError
from bleak.backends.device import BLEDevice

from custom_components.hello_fairy_ble.api import (
    CACHE_REFRESH_SETTLE_DELAY,
    GROUP_ALONE_PACKET,
    UNCACHED_CONNECT_TIMEOUT,
    HelloFairyAPI,
    HelloFairyConnectionPool,
    InStepUploadUnavailable,
    set_two_picture_animations_in_step,
)
from custom_components.hello_fairy_ble.diy_controls import decode_device_info, decode_status
from custom_components.hello_fairy_ble.pixel_protocol import build_packet, validate_color_byte

from .conftest import CAPABILITIES, INFO_PACKET, STATUS_PACKET


@pytest.mark.parametrize(
    "method,args,initial_power,expected",
    [
        ("set_power", (True,), False, "aa020101ae"),
        ("set_power", (False,), True, "aa020100ad"),
        ("set_color_hsv", (120, 100, 50), True, "aa030701007803e801f40d"),
        ("set_preset", (3,), True, "aa0304020301f4ab"),
    ],
)
async def test_existing_controls_keep_wire_commands(
    api, client, method, args, initial_power, expected
):
    api.state = initial_power
    api.brightness = 50
    await getattr(api, method)(*args)
    client.write_gatt_char.assert_awaited_once()
    call = client.write_gatt_char.await_args
    assert call.args[1] == bytes.fromhex(expected)
    assert call.kwargs["response"] is False


@pytest.mark.parametrize("raw,percent", [(0, 0), (25, 25), (100, 100)])
async def test_curtain_brightness_uses_one_decoder(api, verified, raw, percent):
    packet = build_packet(1, [0, 0, 0, 1, 2, 201, raw >> 8, raw & 255])
    await api._handle_notification(None, bytearray(packet))
    assert api.brightness == percent
    assert api.studio_snapshot["reported"]["brightness_percent"] == percent


async def test_legacy_brightness_stays_compatible(api, client):
    packet = build_packet(1, [0, 0, 0, 1, 2, 10, 1, 244])  # legacy raw 500 -> 50%
    await api._handle_notification(None, bytearray(packet))
    assert api.brightness == 50
    assert api.studio_snapshot["reported"]["brightness_percent"] == 50


async def test_info_packet_is_not_power_status(api, client):
    api.state = True
    await api._handle_notification(None, bytearray(INFO_PACKET))
    assert api.state is True
    assert api.studio_snapshot["reported"] is None
    assert api.studio_snapshot["diy_supported"] is True
    assert not api._status_event.is_set()


@pytest.mark.parametrize(
    "changes", [{"led_count": 900}, {"columns": 30}, {"rows": 30}, {"diy_type": 6}]
)
async def test_unsupported_device_never_gets_diy_or_power(api, client, changes):
    api._device_info = {**CAPABILITIES, **changes}
    api._info_client = client
    with pytest.raises(RuntimeError, match="DIY blocked"):
        await api.set_frame([0] * 400)
    client.write_gatt_char.assert_not_awaited()


async def test_fresh_capability_query_is_read_only(api, client):
    api._info_client = None
    await api._verify_diy_device_locked()
    assert client.write_gatt_char.await_args.args[1] == bytes.fromhex("aa0000aa")
    assert api._device_info == CAPABILITIES


async def test_capabilities_missing_fail_before_diy(api, client):
    api._info_client = None
    client.write_gatt_char.side_effect = None
    original = asyncio.wait_for
    with patch(
        "custom_components.hello_fairy_ble.api.asyncio.wait_for",
        lambda coro, timeout: original(coro, timeout=0.001),
    ):
        with pytest.raises(RuntimeError, match="capabilities"):
            await api._verify_diy_device_locked()
    assert [c.args[1][1] for c in client.write_gatt_char.await_args_list] == [0, 0]


async def test_mtu_rejection_no_device_writes(api, verified):
    verified.mtu_size = 23
    with pytest.raises(RuntimeError, match="blocked before D0/DA"):
        await api.set_frame([0] * 400)
    verified.write_gatt_char.assert_not_awaited()


async def test_static_and_two_picture_sequences_are_preserved(api, verified):
    with patch("custom_components.hello_fairy_ble.api.asyncio.sleep", AsyncMock()):
        await api.set_frame([0] * 400)
        first = [c.args[1] for c in verified.write_gatt_char.await_args_list]
        verified.write_gatt_char.reset_mock()
        await api.set_two_picture_animation([[164] * 400, [60] * 400])
    assert [p[1] for p in first] == [208, 208] + [218] * 6 + [208, 208]
    assert [len(p) for p in first if p[1] == 218] == [242] * 5 + [20]
    packets = [c.args[1] for c in verified.write_gatt_char.await_args_list]
    assert len(packets) == 20
    assert [p[3] for p in packets if p[1] == 218] == [1] * 6 + [2] * 6
    assert api.studio_snapshot["last_upload"]["source"] == "last_upload"
    assert api.studio_snapshot["pixel_readback"] is False


@pytest.mark.parametrize("firmware", ["4.7.2", "4.8.0"])
@pytest.mark.parametrize("count", [3, 6, 8])
async def test_captured_multi_picture_sequence(api, verified, firmware, count):
    api._device_info.update(model="25025", firmware=firmware)
    frames = [[number] * 400 for number in range(count)]
    with patch("custom_components.hello_fairy_ble.api.asyncio.sleep", AsyncMock()):
        await api.set_two_picture_animation(frames)
    packets = [c.args[1] for c in verified.write_gatt_char.await_args_list]
    assert packets[0] == bytes([0xAA, 0xD0, 4, 5, 100, 100, count, 0x4B + count])
    assert packets[1] == bytes.fromhex("aad0040564640752")
    assert bytes.fromhex("aad004056464004b") not in packets
    for start, slot in enumerate(range(1, count + 1)):
        begin, *pictures, end = packets[2 + start * 8 : 10 + start * 8]
        assert begin[1:5] == bytes([0xD7, 2, slot, 0])
        assert end[1:5] == bytes([0xD7, 2, slot, 2])
        assert [len(p) for p in pictures] == [242] * 5 + [20]
        assert all(p[1] == 0xDA and p[3] == slot for p in pictures)
    assert packets[-2:] == [bytes.fromhex("aad004056464024d"), bytes.fromhex("aadc010087")]
    assert api.studio_snapshot["animation_max_frames"] == 8
    assert api.studio_snapshot["last_upload"]["frames"] == frames


async def test_multi_picture_rejects_other_firmware_and_large_counts(api, verified):
    api._device_info.update(model="25025", firmware="4.6.0")
    with pytest.raises(ValueError, match="firmware 4.7.2"):
        await api.set_two_picture_animation([[0] * 400] * 3)
    with pytest.raises(ValueError, match="two to eight"):
        await api.set_two_picture_animation([[0] * 400] * 9)
    assert api.studio_snapshot["animation_max_frames"] == 2
    verified.write_gatt_char.assert_not_awaited()


async def test_partial_frame_no_reconnect_or_finalization(api, verified):
    async def write(uuid, packet, response):
        if packet[1] == 218:
            raise BleakError("radio failed")

    verified.write_gatt_char.side_effect = write
    with (
        patch("custom_components.hello_fairy_ble.api.asyncio.sleep", AsyncMock()),
        patch("bleak_retry_connector.establish_connection", AsyncMock()) as connect,
    ):
        with pytest.raises(BleakError):
            await api.set_frame([0] * 400)
    connect.assert_not_awaited()
    assert [c.args[1][1] for c in verified.write_gatt_char.await_args_list] == [208, 208, 218]
    assert api.studio_snapshot["last_upload"] is None


async def test_native_settings_do_not_upload_frames(api, verified):
    api._last_upload = {"kind": "animation"}
    with patch("custom_components.hello_fairy_ble.api.asyncio.sleep", AsyncMock()):
        await api.set_diy_playback("animation", "breathe", 30, 75)
    assert [c.args[1].hex() for c in verified.write_gatt_char.await_args_list] == [
        "aad004014b1e02ea",
        "aadc010188",
    ]


async def test_status_query_reports_fresh_received_state(api, verified):
    report = await api.request_status()
    assert report["brightness_percent"] == 100
    assert api.brightness == 100
    assert report["source"] == "device_notification"
    assert verified.write_gatt_char.await_args.args[1] == bytes.fromhex("aa0100ab")


async def test_notify_retry_cleans_before_replacement(api, client):
    api._client = None
    bad, good = client, type("Good", (), {})()
    good.start_notify = AsyncMock()
    good.is_connected = True
    bad.start_notify.side_effect = BleakError("handle=12 error=133")

    async def acquire(*args, **kwargs):
        if establish.await_count == 2:
            bad.disconnect.assert_awaited_once()
            assert not bad.is_connected
            return good
        return bad

    with (
        patch(
            "bleak_retry_connector.establish_connection", AsyncMock(side_effect=acquire)
        ) as establish,
        patch("custom_components.hello_fairy_ble.api.asyncio.sleep", AsyncMock()),
    ):
        await api._connect()
    assert establish.await_count == 2
    assert api._client is good
    bad.write_gatt_char.assert_not_awaited()


async def test_three_setup_failures_stop_without_writes(api, client):
    api._client = None
    client.start_notify.side_effect = BleakError("error=133")
    with (
        patch(
            "bleak_retry_connector.establish_connection", AsyncMock(return_value=client)
        ) as establish,
        patch("custom_components.hello_fairy_ble.api.asyncio.sleep", AsyncMock()),
    ):
        with pytest.raises(ConnectionError, match="3 attempts"):
            await api._connect()
    assert establish.await_count == 3
    client.write_gatt_char.assert_not_awaited()


@pytest.mark.parametrize("error", [BleakError("disconnect failed"), TimeoutError()])
async def test_disconnect_error_after_link_closed_does_not_block_recovery(
    api: HelloFairyAPI, client: SimpleNamespace, error: Exception
) -> None:
    async def disconnect() -> None:
        client.is_connected = False
        raise error

    client.disconnect.side_effect = disconnect
    await api.disconnect()

    assert api._cleanup_pending is None
    assert api._client is None
    assert api._info_client is None


async def test_pending_cleanup_recovers_when_old_link_later_disconnects(
    api: HelloFairyAPI, client: SimpleNamespace
) -> None:
    client.disconnect.side_effect = BleakError("disconnect failed")
    with pytest.raises(BleakError):
        await api.disconnect()
    assert api._cleanup_pending is client

    client.is_connected = False
    clients, establish = _make_reconnectable_harness(api)
    with patch("bleak_retry_connector.establish_connection", AsyncMock(side_effect=establish)):
        await api.set_power(True)

    client.disconnect.assert_awaited_once()
    client.write_gatt_char.assert_not_awaited()
    assert api._cleanup_pending is None
    assert api._client is clients[0]


async def test_pending_live_cleanup_still_blocks_replacement(
    api: HelloFairyAPI, client: SimpleNamespace
) -> None:
    client.disconnect.side_effect = BleakError("disconnect failed")
    with pytest.raises(BleakError):
        await api.disconnect()

    with patch("bleak_retry_connector.establish_connection", AsyncMock()) as establish:
        with pytest.raises(ConnectionError, match="could not be released"):
            await api.set_power(True)

    establish.assert_not_awaited()
    client.write_gatt_char.assert_not_awaited()
    assert api._cleanup_pending is client


async def test_disconnect_callback_releases_pending_slot_and_ignores_old_client(
    api: HelloFairyAPI,
) -> None:
    pool = HelloFairyConnectionPool(max_connections=1)
    api._connection_pool = pool
    pool.register(api)
    requester = HelloFairyAPI(BLEDevice("AA:BB:CC:DD:EE:02", "Other light", {}), lambda: None)
    clients, establish = _make_reconnectable_harness(api)
    with patch(
        "bleak_retry_connector.establish_connection", AsyncMock(side_effect=establish)
    ) as connect:
        await api.set_power(True)
        old = clients[0]
        disconnected = connect.await_args.kwargs["disconnected_callback"]
        old.disconnect.side_effect = BleakError("disconnect failed")
        with pytest.raises(BleakError):
            await api.disconnect()
        assert pool._active_peers(requester) == [api]
        pool._changed.clear()

        old.is_connected = False
        disconnected(old)
        assert api._cleanup_pending is None
        assert pool._active_peers(requester) == []
        assert pool._changed.is_set()

        await api.set_power(False)
        disconnected(old)

    assert api._client is clients[1]
    assert api._info_client is clients[1]
    assert api.has_active_connection


async def test_disconnect_during_notification_setup_retries_before_commands(
    api: HelloFairyAPI, client: SimpleNamespace
) -> None:
    api._client = None
    clients, establish = _make_reconnectable_harness(api)
    fresh = await establish(None, None, None)

    async def dropped_subscription(*args: object) -> None:
        client.is_connected = False
        connect.await_args.kwargs["disconnected_callback"](client)

    client.start_notify.side_effect = dropped_subscription
    with (
        patch(
            "bleak_retry_connector.establish_connection", AsyncMock(side_effect=[client, fresh])
        ) as connect,
        patch("custom_components.hello_fairy_ble.api.asyncio.sleep", AsyncMock()),
    ):
        await api.set_power(True)

    assert connect.await_count == 2
    client.write_gatt_char.assert_not_awaited()
    assert api._client is clients[0]


@pytest.mark.parametrize(
    "error", [BleakError("write failed"), TimeoutError(), asyncio.CancelledError()]
)
async def test_failed_write_retires_link_without_replay(
    api: HelloFairyAPI, client: SimpleNamespace, error: BaseException
) -> None:
    client.write_gatt_char.side_effect = error
    clients, establish = _make_reconnectable_harness(api)
    with patch(
        "bleak_retry_connector.establish_connection", AsyncMock(side_effect=establish)
    ) as connect:
        with pytest.raises(type(error)):
            await api.set_power(True)
        connect.assert_not_awaited()
        client.write_gatt_char.assert_awaited_once()
        client.disconnect.assert_awaited_once()
        assert api._client is None
        assert api._info_client is None

        await api.set_power(True)

    assert api._client is clients[0]
    assert [call.args[1][1] for call in clients[0].write_gatt_char.await_args_list] == [0, 2]


async def test_write_error_is_preserved_when_cleanup_also_fails(
    api: HelloFairyAPI, client: SimpleNamespace
) -> None:
    client.write_gatt_char.side_effect = BleakError("original write error")
    client.disconnect.side_effect = TimeoutError("cleanup timeout")

    with patch("bleak_retry_connector.establish_connection", AsyncMock()) as establish:
        with pytest.raises(BleakError, match="original write error"):
            await api.set_power(True)

    establish.assert_not_awaited()
    assert api._client is None
    assert api._cleanup_pending is client


async def test_stalled_write_is_bounded_and_retires_link(
    api: HelloFairyAPI, client: SimpleNamespace
) -> None:
    async def stalled_write(uuid: str, packet: bytes, response: bool) -> None:
        await asyncio.Event().wait()

    client.write_gatt_char.side_effect = stalled_write
    real_timeout = asyncio.timeout
    with (
        patch(
            "custom_components.hello_fairy_ble.api.asyncio.timeout",
            side_effect=lambda delay: real_timeout(0.01),
        ),
        patch("bleak_retry_connector.establish_connection", AsyncMock()) as establish,
    ):
        with pytest.raises(TimeoutError):
            async with real_timeout(0.2):
                await api.set_power(True)

    client.disconnect.assert_awaited_once()
    client.write_gatt_char.assert_awaited_once()
    establish.assert_not_awaited()
    assert api._client is None


async def test_ack_timeout_retires_link_without_replay(
    api: HelloFairyAPI, client: SimpleNamespace
) -> None:
    client.write_gatt_char.side_effect = None
    real_wait_for = asyncio.wait_for
    with (
        patch(
            "custom_components.hello_fairy_ble.api.asyncio.wait_for",
            new=lambda coro, timeout: real_wait_for(coro, timeout=0.01),
        ),
        patch("bleak_retry_connector.establish_connection", AsyncMock()) as establish,
    ):
        with pytest.raises(TimeoutError, match="No ACK"):
            await api.set_power(True)

    client.disconnect.assert_awaited_once()
    client.write_gatt_char.assert_awaited_once()
    establish.assert_not_awaited()
    assert api._expected_ack_cmd is None
    assert api._client is None


@pytest.mark.parametrize("color", [True, 1.5, "2", -1, 181, 253, 256])
def test_invalid_raw_colors_rejected(color):
    with pytest.raises(ValueError):
        validate_color_byte(color)


@pytest.mark.parametrize("packet", [b"", INFO_PACKET[:-1], INFO_PACKET[:-1] + b"\x00"])
def test_malformed_capabilities_rejected(packet):
    assert decode_device_info(packet) is None


def test_captured_profile_and_status_vectors():
    assert decode_device_info(INFO_PACKET) == CAPABILITIES
    assert decode_status(STATUS_PACKET)["brightness_percent"] == 100


def _make_bluez_client(api, *, acquired_mtu=512, acquire_exc=None):
    characteristic = SimpleNamespace(
        handle=9,
        properties=["write-without-response", "write"],
        max_write_without_response_size=509,
    )

    class Backend:
        def __init__(self):
            self._mtu_size = None

        async def _acquire(self):
            if acquire_exc is not None:
                raise acquire_exc
            self._mtu_size = acquired_mtu

    backend = Backend()
    backend._acquire_mtu = AsyncMock(side_effect=backend._acquire)

    class Client:
        def __init__(self):
            self.is_connected = True
            self._backend = backend
            self._connected_scanner = SimpleNamespace(source="local-hci0")
            self.services = SimpleNamespace(get_characteristic=lambda _: characteristic)
            self.clear_cache = AsyncMock(return_value=True)
            self.start_notify = AsyncMock()
            self.disconnect = AsyncMock(side_effect=self._disconnect)
            self.write_gatt_char = AsyncMock(side_effect=self._write)

        @property
        def mtu_size(self):
            return 23 if backend._mtu_size is None else backend._mtu_size

        async def _disconnect(self):
            self.is_connected = False

        async def _write(self, uuid, packet, response):
            if packet[:3] == b"\xaa\x00\x00":
                await api._handle_notification(None, bytearray(INFO_PACKET))

    return Client(), backend


def _local_bluez_client(api, *, capacity=20, mtu=512):
    client, backend = _make_bluez_client(api, acquired_mtu=mtu)
    backend.__class__.__module__ = "bleak.backends.bluezdbus.client"
    backend.__class__.__name__ = "BleakClientBlueZDBus"
    client.services.get_characteristic(None).max_write_without_response_size = capacity
    return client


async def test_bluez_default_characteristic_size_after_mtu_acquisition(api):
    initial, _ = _make_bluez_client(api)
    fresh = _local_bluez_client(api)
    api._client = initial
    api.state = True
    with (
        patch("bleak_retry_connector.establish_connection", AsyncMock(return_value=fresh)),
        patch("custom_components.hello_fairy_ble.api.asyncio.sleep", AsyncMock()),
    ):
        await api.set_frame([0] * 400)
    assert api._check_static_capacity_locked() == "local-hci0"
    assert any(len(call.args[1]) == 242 for call in fresh.write_gatt_char.await_args_list)


@pytest.mark.parametrize(("capacity", "mtu"), [(20, 97), (30, 512), (20, 518)])
async def test_bluez_capacity_still_blocks_unsupported_links(api, capacity, mtu):
    api._client = _local_bluez_client(api, capacity=capacity, mtu=mtu)
    await api._acquire_real_mtu_locked()
    with pytest.raises(RuntimeError, match="blocked before"):
        api._check_diy_capacity_locked(fresh=True)
    with pytest.raises(RuntimeError, match="blocked before"):
        api._check_static_capacity_locked()
    api._client.write_gatt_char.assert_not_awaited()


async def test_non_bluez_default_capacity_is_not_overridden(api):
    client, _ = _make_bluez_client(api)
    api._client = client
    client.services.get_characteristic(None).max_write_without_response_size = 20
    await api._acquire_real_mtu_locked()
    with pytest.raises(RuntimeError, match="blocked before"):
        api._check_diy_capacity_locked(fresh=True)
    with pytest.raises(RuntimeError, match="blocked before"):
        api._check_static_capacity_locked()


async def test_bluez_acquire_mtu_unblocks_fresh_diy_and_caches_once(api):
    initial, _ = _make_bluez_client(api)
    fresh, fresh_backend = _make_bluez_client(api)
    api._client = initial
    api.state = True
    with (
        patch("bleak_retry_connector.establish_connection", AsyncMock(return_value=fresh)),
        patch("custom_components.hello_fairy_ble.api.asyncio.sleep", AsyncMock()),
    ):
        await api.set_frame([0] * 400)
        fresh_backend._acquire_mtu.assert_awaited_once()
        await api.set_frame([255] * 400)
    fresh_backend._acquire_mtu.assert_awaited_once()
    assert api.studio_snapshot["last_upload"]["frames"] == [[255] * 400]


async def test_bluez_acquire_mtu_reused_verified_client(api):
    bluez_client, backend = _make_bluez_client(api)
    api._client = bluez_client
    api.state = True
    api._verified_diy_client = bluez_client
    api._verified_diy_source = "local-hci0"
    api._info_client = bluez_client
    api._device_info = CAPABILITIES.copy()
    assert bluez_client.mtu_size == 23
    with patch("custom_components.hello_fairy_ble.api.asyncio.sleep", AsyncMock()):
        await api.set_frame([0] * 400)
    backend._acquire_mtu.assert_awaited_once()
    assert bluez_client.mtu_size == 512
    assert api.studio_snapshot["last_upload"]["kind"] == "picture"


async def test_bluez_acquire_mtu_low_real_mtu_still_blocks(api):
    bluez_client, backend = _make_bluez_client(api, acquired_mtu=23)
    api._client = bluez_client
    api.state = True
    api._verified_diy_client = bluez_client
    api._verified_diy_source = "local-hci0"
    api._info_client = bluez_client
    api._device_info = CAPABILITIES.copy()
    with pytest.raises(RuntimeError, match="blocked before D0/DA"):
        await api.set_frame([0] * 400)
    backend._acquire_mtu.assert_awaited_once()
    bluez_client.write_gatt_char.assert_not_awaited()


@pytest.mark.parametrize("acquire_exc", [BleakError("dbus failed"), TimeoutError("timed out")])
async def test_bluez_acquire_mtu_error_still_fails_closed(api, acquire_exc):
    bluez_client, backend = _make_bluez_client(api, acquire_exc=acquire_exc)
    api._client = bluez_client
    api.state = True
    api._verified_diy_client = bluez_client
    api._verified_diy_source = "local-hci0"
    api._info_client = bluez_client
    api._device_info = CAPABILITIES.copy()
    with pytest.raises(RuntimeError, match="blocked before D0/DA"):
        await api.set_frame([0] * 400)
    backend._acquire_mtu.assert_awaited_once()
    bluez_client.write_gatt_char.assert_not_awaited()


async def test_bluez_acquire_mtu_cancelled_propagates(api):
    bluez_client, _ = _make_bluez_client(api, acquire_exc=asyncio.CancelledError())
    api._client = bluez_client
    api.state = True
    api._verified_diy_client = bluez_client
    api._verified_diy_source = "local-hci0"
    api._info_client = bluez_client
    api._device_info = CAPABILITIES.copy()
    with pytest.raises(asyncio.CancelledError):
        await api.set_frame([0] * 400)
    bluez_client.write_gatt_char.assert_not_awaited()


async def test_unsupported_device_error_reports_device_profile(api, client):
    api._device_info = {
        "firmware": "5.0.0",
        "model": "TREE832",
        "led_count": 832,
        "columns": 32,
        "rows": 26,
        "diy_type": 6,
    }
    api._info_client = client
    with pytest.raises(RuntimeError, match="DIY blocked") as exc_info:
        await api.set_frame([0] * 400)
    msg = str(exc_info.value)
    assert "model=TREE832" in msg
    assert "firmware=5.0.0" in msg
    assert "led_count=832" in msg
    assert "columns=32" in msg
    assert "rows=26" in msg
    assert "diy_type=6" in msg
    assert api.address not in msg
    client.write_gatt_char.assert_not_awaited()


async def test_set_color_rgb_preserves_explicit_brightness(api, client):
    api.state = True
    await api.set_color_rgb(255, 0, 0, brightness=30)
    client.write_gatt_char.assert_awaited_once()
    assert client.write_gatt_char.await_args.args[1] == bytes.fromhex("aa030701000003e8012ccd")
    assert api.brightness == 30


async def test_set_brightness_preserves_preset_mode(api, client):
    api.state = True
    api.mode = 2
    api.current_preset = 18
    api.brightness = 50
    await api.set_brightness(30)
    client.write_gatt_char.assert_awaited_once()
    assert client.write_gatt_char.await_args.args[1] == bytes.fromhex("aa03040212012cf2")
    assert api.mode == 2
    assert api.current_preset == 18
    assert api.brightness == 30


async def test_set_preset_zero_brightness_is_not_coerced_to_50(api, client):
    api.state = True
    api.brightness = 50
    await api.set_preset(3, brightness=0)
    assert client.write_gatt_char.await_args.args[1] == bytes.fromhex("aa030402030000b6")
    assert api.brightness == 0


async def test_non_preset_status_clears_stale_current_preset(api, client):
    api.mode = 2
    api.current_preset = 18
    packet = build_packet(1, [0, 0, 0, 1, 4, 0, 0, 0])
    await api._handle_notification(None, bytearray(packet))
    assert api.mode == 4
    assert api.current_preset is None


def _make_pool_harness(pool, count):
    apis = [
        HelloFairyAPI(
            BLEDevice(f"AA:BB:CC:DD:EE:{i + 1:02X}", f"Curtain {i + 1}", {}),
            lambda: None,
            connection_pool=pool,
        )
        for i in range(count)
    ]
    by_address = {api.address: api for api in apis}
    active = set()
    peak = 0

    async def establish(client_cls, device, address, **kwargs):
        nonlocal peak
        owner = by_address[address]

        async def disconnect():
            client.is_connected = False
            active.discard(address)

        async def write(uuid, packet, response):
            if packet == bytes.fromhex("aa0000aa"):
                await owner._handle_notification(None, bytearray(INFO_PACKET))
            elif packet[1] in (2, 3):
                cmd = packet[1]
                await owner._handle_notification(None, bytearray([170, cmd, 0, (170 + cmd) & 255]))

        client = SimpleNamespace(
            is_connected=True,
            start_notify=AsyncMock(),
            disconnect=AsyncMock(side_effect=disconnect),
            write_gatt_char=AsyncMock(side_effect=write),
        )
        active.add(address)
        peak = max(peak, len(active))
        return client

    return apis, active, lambda: peak, establish


async def test_connection_pool_evicts_lru_idle_curtain_for_four_devices():
    pool = HelloFairyConnectionPool(max_connections=2)
    apis, active, get_peak, establish = _make_pool_harness(pool, 4)
    c1, c2, c3, c4 = apis

    with patch("bleak_retry_connector.establish_connection", AsyncMock(side_effect=establish)):
        await c1.set_power(True)
        await c2.set_power(True)
        assert active == {c1.address, c2.address}

        await c3.set_power(True)
        assert not c1.has_active_connection
        assert active == {c2.address, c3.address}

        await c4.set_power(True)
        assert not c2.has_active_connection
        assert active == {c3.address, c4.address}

        await c1.set_power(False)
        assert not c3.has_active_connection
        assert active == {c4.address, c1.address}

    assert get_peak() == 2


async def test_connection_pool_waits_for_busy_peer_without_interrupting_transfer():
    pool = HelloFairyConnectionPool(max_connections=2)
    apis, active, _, establish = _make_pool_harness(pool, 3)
    c1, c2, c3 = apis

    with patch("bleak_retry_connector.establish_connection", AsyncMock(side_effect=establish)):
        await c1.set_power(True)
        await c2.set_power(True)

        await c1._command_lock.acquire()
        c1._diy_transfer_client = c1._client
        await c2._command_lock.acquire()
        try:
            task = asyncio.create_task(c3.set_power(True))
            await asyncio.sleep(0.02)
            assert not task.done()
            assert c1.has_active_connection
            assert c2.has_active_connection

            c2._command_lock.release()
            await asyncio.wait_for(task, timeout=2.0)

            assert c1.has_active_connection
            assert not c2.has_active_connection
            assert c3.has_active_connection
            assert active == {c1.address, c3.address}
        finally:
            c1._diy_transfer_client = None
            if c1._command_lock.locked():
                c1._command_lock.release()
            if c2._command_lock.locked():
                c2._command_lock.release()


async def test_connection_pool_handles_disconnect_error_and_evicts_next_candidate():
    pool = HelloFairyConnectionPool(max_connections=2)
    apis, active, _, establish = _make_pool_harness(pool, 3)
    c1, c2, c3 = apis

    with patch("bleak_retry_connector.establish_connection", AsyncMock(side_effect=establish)):
        await c1.set_power(True)
        await c2.set_power(True)
        c1._client.disconnect.side_effect = BleakError("disconnect error")

        await c3.set_power(True)

    assert c1._cleanup_pending is not None
    assert not c2.has_active_connection
    assert c3.has_active_connection
    assert active == {c1.address, c3.address}


async def test_connection_pool_releases_connecting_slot_on_connect_failure():
    pool = HelloFairyConnectionPool(max_connections=2)
    apis, active, _, establish = _make_pool_harness(pool, 3)
    c1, c2, c3 = apis

    async def flaky_establish(client_cls, device, address, **kwargs):
        if address == c1.address:
            raise BleakError("boom")
        return await establish(client_cls, device, address, **kwargs)

    with (
        patch("bleak_retry_connector.establish_connection", AsyncMock(side_effect=flaky_establish)),
        patch("custom_components.hello_fairy_ble.api.asyncio.sleep", AsyncMock()),
    ):
        with pytest.raises(ConnectionError, match="3 attempts"):
            await c1._connect()
        assert len(pool._connecting) == 0

        await c2.set_power(True)
        await c3.set_power(True)

    assert active == {c2.address, c3.address}


async def test_prepare_diy_waits_for_cache_refresh_settle_and_uses_uncached_timeout(api, client):
    sleeps: list[float] = []
    timeouts: list[float | None] = []
    events: list[str] = []
    real_timeout = asyncio.timeout

    async def fake_sleep(delay):
        sleeps.append(delay)
        events.append(f"sleep:{delay}")

    def spy_timeout(delay):
        timeouts.append(delay)
        return real_timeout(delay)

    async def fake_disconnect():
        events.append("disconnect")
        api._client = None

    async def fake_establish(client_cls, device, address, **kwargs):
        events.append(f"connect:cache={kwargs.get('use_services_cache')}")
        client.is_connected = True
        client.mtu_size = 512
        return client

    client.mtu_size = 23
    api._device_info = CAPABILITIES.copy()
    api._info_client = client
    with (
        patch.object(api, "_disconnect_transport_locked", AsyncMock(side_effect=fake_disconnect)),
        patch.object(api, "_verify_diy_device_locked", AsyncMock()),
        patch(
            "custom_components.hello_fairy_ble.api.asyncio.sleep", AsyncMock(side_effect=fake_sleep)
        ),
        patch("custom_components.hello_fairy_ble.api.asyncio.timeout", side_effect=spy_timeout),
        patch("bleak_retry_connector.establish_connection", AsyncMock(side_effect=fake_establish)),
    ):
        await api._prepare_diy_locked()

    assert sleeps == [CACHE_REFRESH_SETTLE_DELAY]
    assert events == [
        "disconnect",
        f"sleep:{CACHE_REFRESH_SETTLE_DELAY}",
        "connect:cache=False",
    ]
    assert UNCACHED_CONNECT_TIMEOUT in timeouts


async def test_prepare_diy_reuses_live_connection_when_mtu_already_sufficient(api, client):
    api._device_info = CAPABILITIES.copy()
    api._info_client = client

    await api._prepare_diy_locked()

    assert api._verified_diy_client is client
    assert api._verified_diy_source == "test-proxy"
    client.clear_cache.assert_not_awaited()
    client.disconnect.assert_not_awaited()


async def test_connect_timeout_formats_non_empty_error(api):
    with (
        patch(
            "bleak_retry_connector.establish_connection",
            AsyncMock(side_effect=TimeoutError()),
        ),
        patch("custom_components.hello_fairy_ble.api.asyncio.sleep", AsyncMock()),
    ):
        with pytest.raises(ConnectionError, match="3 attempts.*TimeoutError"):
            await api._connect()


@pytest.mark.parametrize("use_cache,connect_delay", [(True, 0.20), (False, 0.35)])
async def test_setup_budget_allows_connection_before_notification_subscription(
    api: HelloFairyAPI, client: SimpleNamespace, use_cache: bool, connect_delay: float
) -> None:
    api._client = None
    real_timeout = asyncio.timeout
    real_sleep = asyncio.sleep

    async def establish(*args: object, **kwargs: object) -> SimpleNamespace:
        await real_sleep(connect_delay)
        return client

    with (
        patch(
            "custom_components.hello_fairy_ble.api.asyncio.timeout",
            new=lambda delay: real_timeout(delay / 100),
        ),
        patch("bleak_retry_connector.establish_connection", AsyncMock(side_effect=establish)),
        patch("custom_components.hello_fairy_ble.api.asyncio.sleep", AsyncMock()),
    ):
        await api._connect(use_services_cache=use_cache)

    assert api._client is client
    client.start_notify.assert_awaited_once()


async def test_connect_refreshes_ble_device_via_callback():
    stale = BLEDevice("11:11:00:76:0A:88", "Hello Fairy-0A88PPPP", {"source": "stale-scanner"})
    fresh = BLEDevice("11:11:00:76:0A:88", "Hello Fairy-0A88PPPP", {"source": "bt-proxy-01"})
    callback = Mock(return_value=fresh)
    api = HelloFairyAPI(stale, lambda: None, ble_device_callback=callback)
    fake_client = SimpleNamespace(
        is_connected=True,
        start_notify=AsyncMock(),
        disconnect=AsyncMock(),
    )

    with patch(
        "bleak_retry_connector.establish_connection", AsyncMock(return_value=fake_client)
    ) as establish:
        await api._connect()

    assert api._ble_device is fresh
    assert establish.await_args.args[1] is fresh
    assert establish.await_args.kwargs["ble_device_callback"] is callback


async def test_set_speed_wire_command_clamping_and_state_push(api, client):
    callback = Mock()
    api._update_callback = callback
    api.state = True

    await api.set_speed(70)
    call = client.write_gatt_char.await_args
    assert call.args[1] == bytes.fromhex("aa0c0146fd")
    assert call.kwargs["response"] is False
    assert api.current_speed == 70
    callback.assert_called_once()

    await api.set_speed(0)
    assert client.write_gatt_char.await_args.args[1] == bytes.fromhex("aa0c0100b7")
    assert api.current_speed == 0

    await api.set_speed(-5)
    assert client.write_gatt_char.await_args.args[1] == bytes.fromhex("aa0c0100b7")
    assert api.current_speed == 0

    await api.set_speed(150)
    assert client.write_gatt_char.await_args.args[1] == bytes.fromhex("aa0c01641b")
    assert api.current_speed == 100


async def test_set_speed_powers_on_when_off(api, client):
    api.state = False
    with patch("custom_components.hello_fairy_ble.api.asyncio.sleep", AsyncMock()) as sleep_mock:
        await api.set_speed(50)

    assert [c.args[1].hex() for c in client.write_gatt_char.await_args_list] == [
        "aa020101ae",
        "aa0c0132e9",
    ]
    sleep_mock.assert_awaited_once_with(0.1)
    assert api.state is True
    assert api.current_speed == 50


async def test_set_speed_failure_does_not_mutate_cached_speed(api, client):
    api.state = True
    api.current_speed = 40
    client.write_gatt_char.side_effect = BleakError("radio failed")

    with pytest.raises(BleakError):
        await api.set_speed(80)

    assert api.current_speed == 40


async def test_speed_notification_updates_current_speed_without_granting_native_capability(
    api, client
):
    callback = Mock()
    api._update_callback = callback
    await api._handle_notification(None, bytearray(INFO_PACKET))

    await api._handle_notification(None, bytearray(build_packet(0x0C, [65])))
    assert api.current_speed == 65
    callback.assert_called_once()
    assert api.studio_snapshot["native"]["scene_speed_supported"] is False

    for invalid in (
        bytes.fromhex("aa0c016400"),
        build_packet(0x0C, [101]),
    ):
        await api._handle_notification(None, bytearray(invalid))
        assert api.current_speed == 65
    assert callback.call_count == 1

    await api._handle_notification(None, bytearray(bytes.fromhex("aa0c00b6")))
    assert api.current_speed == 65


def _make_reconnectable_harness(api):
    clients = []

    async def establish(client_cls, device, address, **kwargs):
        async def disconnect():
            fake.is_connected = False

        async def write(uuid, packet, response):
            if packet == bytes.fromhex("aa0000aa"):
                await api._handle_notification(None, bytearray(INFO_PACKET))
            elif packet[1] in (2, 3):
                cmd = packet[1]
                await api._handle_notification(None, bytearray([170, cmd, 0, (170 + cmd) & 255]))

        fake = SimpleNamespace(
            is_connected=True,
            start_notify=AsyncMock(),
            disconnect=AsyncMock(side_effect=disconnect),
            write_gatt_char=AsyncMock(side_effect=write),
        )
        clients.append(fake)
        return fake

    return clients, establish


async def test_idle_disconnect_disabled_by_default_keeps_connection(api, client):
    assert api.idle_disconnect_seconds == 0
    await api.set_power(True)
    assert api.has_active_connection
    assert api._idle_disconnect_handle is None
    client.disconnect.assert_not_awaited()


async def test_idle_disconnect_closes_after_delay_and_reconnects_on_next_command():
    api = HelloFairyAPI(
        BLEDevice("AA:BB:CC:DD:EE:01", "Test Strip", {}),
        lambda: None,
        idle_disconnect_seconds=0.04,
    )
    clients, establish = _make_reconnectable_harness(api)

    with patch("bleak_retry_connector.establish_connection", AsyncMock(side_effect=establish)):
        try:
            await api.set_power(True)
            assert len(clients) == 1
            assert api.has_active_connection
            clients[0].disconnect.assert_not_awaited()

            await asyncio.sleep(0.08)
            clients[0].disconnect.assert_awaited_once()
            assert not api.has_active_connection

            await api.set_color_hsv(240, 100, 80)
            assert len(clients) == 2
            assert api.has_active_connection
            assert [call.args[1][1] for call in clients[1].write_gatt_char.await_args_list] == [
                0,
                3,
            ]
            clients[1].disconnect.assert_not_awaited()

            await asyncio.sleep(0.08)
            clients[1].disconnect.assert_awaited_once()
            assert not api.has_active_connection
        finally:
            await api.disconnect()


async def test_idle_disconnect_resets_across_rapid_commands_and_respects_busy_transfer():
    api = HelloFairyAPI(
        BLEDevice("AA:BB:CC:DD:EE:01", "Test Strip", {}),
        lambda: None,
        idle_disconnect_seconds=0.06,
    )
    clients, establish = _make_reconnectable_harness(api)

    with patch("bleak_retry_connector.establish_connection", AsyncMock(side_effect=establish)):
        try:
            await api.set_power(True)
            await asyncio.sleep(0.03)
            assert api.has_active_connection
            clients[0].disconnect.assert_not_awaited()

            await api.set_color_hsv(120, 100, 50)
            assert len(clients) == 1
            await asyncio.sleep(0.03)
            assert api.has_active_connection
            clients[0].disconnect.assert_not_awaited()

            api._diy_transfer_client = clients[0]
            await asyncio.sleep(0.08)
            assert api.has_active_connection
            clients[0].disconnect.assert_not_awaited()

            api._diy_transfer_client = None
            await api.set_color_hsv(180, 100, 50)
            assert len(clients) == 1
            await asyncio.sleep(0.09)
            clients[0].disconnect.assert_awaited_once()
            assert not api.has_active_connection
        finally:
            api._diy_transfer_client = None
            await api.disconnect()


async def test_explicit_disconnect_cancels_pending_idle_timer():
    api = HelloFairyAPI(
        BLEDevice("AA:BB:CC:DD:EE:01", "Test Strip", {}),
        lambda: None,
        idle_disconnect_seconds=30,
    )
    clients, establish = _make_reconnectable_harness(api)

    with patch("bleak_retry_connector.establish_connection", AsyncMock(side_effect=establish)):
        await api.set_power(True)
        assert api._idle_disconnect_handle is not None
        await api.disconnect()
        assert api._idle_disconnect_handle is None
        assert not api.has_active_connection
        clients[0].disconnect.assert_awaited_once()


def _verified_curtain(address, pool=None):
    api = HelloFairyAPI(BLEDevice(address, "Test curtain", {}), lambda: None, connection_pool=pool)
    characteristic = SimpleNamespace(
        handle=9,
        properties=["write-without-response", "write"],
        max_write_without_response_size=509,
    )
    client = SimpleNamespace(
        is_connected=True,
        mtu_size=512,
        _connected_scanner=SimpleNamespace(source="test-proxy"),
        services=SimpleNamespace(get_characteristic=lambda _: characteristic),
        clear_cache=AsyncMock(return_value=True),
        start_notify=AsyncMock(),
        disconnect=AsyncMock(),
        write_gatt_char=AsyncMock(),
    )
    api._client = client
    api.state = True
    api._verified_diy_client = client
    api._verified_diy_source = "test-proxy"
    api._info_client = client
    api._device_info = CAPABILITIES.copy()
    return api, client


IN_STEP_FRAMES = [[[164] * 400, [60] * 400], [[1] * 400, [2] * 400]]
IN_STEP_PLAYBACK = ("animation", "blink", 30, 75)
# Clock, group place, two-picture upload, playback, still picture, playback.
IN_STEP_COMMANDS = [0x05, 0x20, 0xD0, 0xD7, 0xD0, *[0xDA] * 6, 0xD7, 0xD7, *[0xDA] * 6, 0xD7]
IN_STEP_COMMANDS += [0xD0, 0xDC, 0xD0, 0xDC, 0xD0, 0xD0, 0xDC]


async def test_in_step_animation_reaches_curtains_together_with_one_clock():
    pool = HelloFairyConnectionPool()
    a, client_a = _verified_curtain("AA:BB:CC:DD:EE:01", pool)
    b, client_b = _verified_curtain("AA:BB:CC:DD:EE:02", pool)
    writes = []
    for name, client in (("a", client_a), ("b", client_b)):

        async def write(uuid, packet, response, name=name):
            writes.append((name, packet))

        client.write_gatt_char.side_effect = write
    real_sleep = asyncio.sleep

    async def no_wait(delay):
        await real_sleep(0)

    with patch("custom_components.hello_fairy_ble.api.asyncio.sleep", no_wait):
        await set_two_picture_animations_in_step([a, b], IN_STEP_FRAMES, IN_STEP_PLAYBACK)
    # Packet n reaches every curtain before packet n + 1 reaches any of them.
    assert [name for name, _ in writes] == ["a", "b"] * 27
    left = [packet for name, packet in writes if name == "a"]
    right = [packet for name, packet in writes if name == "b"]
    assert left[0] == right[0] and left[0][:3] == bytes.fromhex("aa0507")
    assert left[1] == right[1] == GROUP_ALONE_PACKET
    assert [p[1] for p in left] == [p[1] for p in right] == IN_STEP_COMMANDS
    assert [p for p in left if p[1] == 0xDA] != [p for p in right if p[1] == 0xDA]
    for api, frames in ((a, IN_STEP_FRAMES[0]), (b, IN_STEP_FRAMES[1])):
        snapshot = api.studio_snapshot
        assert snapshot["last_upload"]["frames"] == frames
        assert snapshot["last_playback"]["speed"] == 30
        assert api._diy_transfer_client is None


async def test_in_step_refused_before_writes_when_slots_are_short():
    pool = HelloFairyConnectionPool(max_connections=2)
    curtains = [_verified_curtain(f"AA:BB:CC:DD:EE:{i:02X}", pool) for i in range(1, 4)]
    with pytest.raises(InStepUploadUnavailable, match="connection slots"):
        await set_two_picture_animations_in_step(
            [api for api, _ in curtains], [*IN_STEP_FRAMES, IN_STEP_FRAMES[0]], IN_STEP_PLAYBACK
        )
    for _, client in curtains:
        client.write_gatt_char.assert_not_awaited()


async def test_in_step_refused_before_writes_when_one_curtain_fails_preflight():
    a, client_a = _verified_curtain("AA:BB:CC:DD:EE:01")
    b, client_b = _verified_curtain("AA:BB:CC:DD:EE:02")
    client_b.mtu_size = 23
    with pytest.raises(InStepUploadUnavailable, match="blocked before D0/DA"):
        await set_two_picture_animations_in_step([a, b], IN_STEP_FRAMES, IN_STEP_PLAYBACK)
    client_a.write_gatt_char.assert_not_awaited()
    client_b.write_gatt_char.assert_not_awaited()


async def test_in_step_link_loss_is_not_replayed():
    a, client_a = _verified_curtain("AA:BB:CC:DD:EE:01")
    b, client_b = _verified_curtain("AA:BB:CC:DD:EE:02")

    async def write(uuid, packet, response):
        if packet[1] == 0xDA:
            raise BleakError("radio failed")

    client_b.write_gatt_char.side_effect = write
    with (
        patch("custom_components.hello_fairy_ble.api.asyncio.sleep", AsyncMock()),
        patch("bleak_retry_connector.establish_connection", AsyncMock()) as connect,
    ):
        with pytest.raises(BleakError, match="radio failed"):
            await set_two_picture_animations_in_step([a, b], IN_STEP_FRAMES, IN_STEP_PLAYBACK)
    connect.assert_not_awaited()
    sent = [c.args[1][1] for c in client_b.write_gatt_char.await_args_list]
    assert sent == [0x05, 0x20, 0xD0, 0xD7, 0xD0, 0xDA]
    for api in (a, b):
        assert api._verified_diy_client is None
        assert api.studio_snapshot["last_upload"] is None


async def test_in_step_refuses_the_same_curtain_twice():
    a, client_a = _verified_curtain("AA:BB:CC:DD:EE:01")
    with pytest.raises(InStepUploadUnavailable, match="more than once"):
        async with asyncio.timeout(1):
            await set_two_picture_animations_in_step([a, a], IN_STEP_FRAMES, IN_STEP_PLAYBACK)
    client_a.write_gatt_char.assert_not_awaited()


async def test_in_step_takes_curtain_locks_in_one_order():
    a, _ = _verified_curtain("AA:BB:CC:DD:EE:01")
    b, _ = _verified_curtain("AA:BB:CC:DD:EE:02")
    taken = []
    for name, api in (("a", a), ("b", b)):

        async def acquire(acquire=api._command_lock.acquire, name=name):
            taken.append(name)
            return await acquire()

        api._command_lock.acquire = acquire
    with patch("custom_components.hello_fairy_ble.api.asyncio.sleep", AsyncMock()):
        await set_two_picture_animations_in_step([b, a], IN_STEP_FRAMES, IN_STEP_PLAYBACK)
    # Locks follow the addresses; pictures still follow the layout order.
    assert taken[:2] == ["a", "b"]
    assert b.studio_snapshot["last_upload"]["frames"] == IN_STEP_FRAMES[0]
    assert a.studio_snapshot["last_upload"]["frames"] == IN_STEP_FRAMES[1]


async def test_set_preset_supports_130_pushes_update_and_survives_power_off(api, client):
    seen_presets = []
    api._update_callback = lambda: seen_presets.append(api.current_preset)
    api.state = True
    api.brightness = 50

    await api.set_preset(111)
    assert client.write_gatt_char.await_args.args[1] == bytes.fromhex("aa0304026f01f417")
    assert api.current_preset == 111
    assert seen_presets == [None, 111]

    await api.set_preset(200)
    assert client.write_gatt_char.await_args.args[1] == bytes.fromhex("aa0304028201f42a")
    assert api.current_preset == 130
    assert seen_presets[-1] == 130

    await api.set_power(False)
    assert api.state is False
    assert api.mode is None
    assert api.current_preset == 130


async def test_string_preset_report_updates_high_selected_preset(api, client):
    api.state = True
    api._info_client = client
    api._device_info = {
        "firmware": "3.1.2",
        "model": "M4",
        "led_count": 50,
        "rows": 1,
        "columns": 50,
        "diy_type": 1,
    }
    await api.set_preset(111)
    await api._handle_notification(None, bytearray(build_packet(1, [0, 0, 0, 1, 2, 25, 0, 80])))
    assert api.current_preset == 25
    await api.set_brightness(45)
    assert client.write_gatt_char.await_args.args[1][4] == 25


async def test_curtain_remapped_status_notification_does_not_clobber_selected_preset(api, client):
    api.state = True
    api._info_client = client
    api._device_info = CAPABILITIES.copy()

    await api.set_preset(111)
    assert api.current_preset == 111

    await api._handle_notification(None, bytearray(build_packet(1, [0, 0, 0, 1, 2, 25, 0, 100])))
    assert api.current_preset == 111

    await api._handle_notification(None, bytearray(build_packet(1, [0, 0, 0, 1, 2, 201, 0, 100])))
    assert api.current_preset == 201

    await api._handle_notification(None, bytearray(build_packet(1, [0, 0, 0, 1, 2, 18, 0, 100])))
    assert api.current_preset == 18
