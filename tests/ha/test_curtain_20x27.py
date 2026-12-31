"""Tests for 20x27 (540-LED) curtains."""

from unittest.mock import patch

import pytest

from custom_components.hello_fairy_ble.rendering import render_pages

# Replies from a physical curtain, the status one after setting brightness to 5.
INFO_PACKET = bytes.fromhex(
    "aa001f342e352e3132302a323700000000000000000000021c14011b0203020708031b"
)
STATUS_PACKET = bytes.fromhex("aa01080000000102c9000584")


async def test_device_info_and_brightness_percent(api, client):
    await api._handle_notification(None, bytearray(INFO_PACKET))
    await api._handle_notification(None, bytearray(STATUS_PACKET))
    assert api.curtain_dimensions == (20, 27)
    assert api.studio_snapshot["diy_supported"] is True
    assert api.studio_snapshot["reported"]["brightness_percent"] == 5


async def test_set_frame(api, client):
    await api._handle_notification(None, bytearray(INFO_PACKET))
    api._verified_diy_client = client
    api._verified_diy_source = client._connected_scanner.source
    api.state = True

    frame = [254] * 540
    frame[26 * 20] = 60  # bottom-left
    with patch("custom_components.hello_fairy_ble.api.asyncio.sleep", return_value=None):
        await api.set_frame(frame)
    writes = [call.args[1] for call in client.write_gatt_char.await_args_list]
    da = [packet for packet in writes if packet[1] == 0xDA]
    assert [len(packet) for packet in da] == [242] * 6 + [203]
    assert da[0][4 + 26 * 3 : 4 + 27 * 3] == bytes([0, 26, 60])


def test_messages_still_need_a_square_curtain():
    with pytest.raises(ValueError):
        render_pages("HI", width=20, height=27)
