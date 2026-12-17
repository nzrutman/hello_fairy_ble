"""Unit and integration tests for 30x30 (900-LED) curtains such as BSL96 / 4.8.0."""

from __future__ import annotations

from datetime import datetime
from unittest.mock import patch

import pytest

from custom_components.hello_fairy_ble.animation_protocol import (
    animation_frame_limit,
    build_animation_sequence,
)
from custom_components.hello_fairy_ble.diy_controls import decode_device_info
from custom_components.hello_fairy_ble.library import validate_design
from custom_components.hello_fairy_ble.native_capabilities import (
    decode_extensions,
    is_bsl96_music_profile,
    is_music_supported,
    is_researched_profile,
)
from custom_components.hello_fairy_ble.orientation import (
    transform_frame,
    validate_orientation,
    visible_area,
)
from custom_components.hello_fairy_ble.pixel_protocol import (
    PIXEL_OFF,
    build_packet,
    curtain_dimensions,
    expected_da_packet_lengths,
    is_supported_diy_curtain,
    iter_pixel_update_packets,
    pixel_index,
    row_major_frame_to_updates,
    split_virtual_frame,
)
from custom_components.hello_fairy_ble.rendering import render_clock, render_pages

BSL96_INFO = {
    "firmware": "4.8.0",
    "model": "BSL96",
    "led_count": 900,
    "columns": 30,
    "rows": 30,
    "diy_type": 3,
}

# Exact info and status packets captured from BSL96 / 4.8.0.
BSL96_INFO_PACKET = bytes.fromhex(
    "aa001d342e382e3042534c39360000000000000000000003841e011e02030107e0"
)
BSL96_STATUS_PACKET = bytes.fromhex("aa010800000000021b006434")


def _build_info_packet(info: dict) -> bytes:
    firmware = info["firmware"].encode("ascii").ljust(5, b"\x00")[:5]
    model = info["model"].encode("ascii").ljust(15, b"\x00")[:15]
    led_count = int(info["led_count"]).to_bytes(2, "big")
    payload = (
        firmware
        + model
        + led_count
        + bytes([info["columns"], 0, info["rows"], 0, info["diy_type"], 0])
    )
    return build_packet(0x00, list(payload))


def test_bsl96_profile_detection_and_packet_lengths():
    assert is_supported_diy_curtain(BSL96_INFO) is True
    assert curtain_dimensions(BSL96_INFO) == (30, 30)
    assert expected_da_packet_lengths(400) == [242] * 5 + [20]
    assert expected_da_packet_lengths(900) == [242] * 11 + [98]
    assert decode_device_info(_build_info_packet(BSL96_INFO)) == BSL96_INFO
    assert decode_device_info(BSL96_INFO_PACKET) == BSL96_INFO
    assert animation_frame_limit(BSL96_INFO) == 2
    extensions = decode_extensions(BSL96_INFO_PACKET)
    assert extensions == {}
    assert is_researched_profile(BSL96_INFO) is False
    assert is_bsl96_music_profile(BSL96_INFO) is True
    assert is_music_supported(BSL96_INFO, extensions) is True


def test_pixel_protocol_30x30_indexing_and_packets():
    assert pixel_index(0, 0, width=30, height=30) == 0
    assert pixel_index(0, 29, width=30, height=30) == 29
    assert pixel_index(1, 0, width=30, height=30) == 30
    assert pixel_index(29, 29, width=30, height=30) == 899

    frame = [i % 181 for i in range(900)]
    updates = sorted(
        row_major_frame_to_updates(frame, width=30, height=30),
        key=lambda p: p[0] * 30 + p[1],
    )
    packets = list(iter_pixel_update_packets(updates, width=30, height=30))
    assert [len(p) for p in packets] == [242] * 11 + [98]
    # First entry index 0x0000; last entry of 12th packet index 899 = 0x0383.
    assert packets[0][4:6] == b"\x00\x00"
    assert packets[-1][-4:-2] == (899).to_bytes(2, "big")


def test_split_virtual_frame_30x30():
    canvas = [10 if (i % 60) < 30 else 20 for i in range(60 * 30)]
    left, right = split_virtual_frame(canvas, 2, tile_width=30, tile_height=30)
    assert left == [10] * 900
    assert right == [20] * 900


def test_animation_sequence_30x30():
    frames = [[164] * 900, [60] * 900]
    sequence = build_animation_sequence(frames, width=30, height=30)
    da_packets = [pkt for stage, pkt, _ in sequence if "DA" in stage]
    assert len(da_packets) == 24
    assert [len(p) for p in da_packets[:12]] == [242] * 11 + [98]
    assert [len(p) for p in da_packets[12:]] == [242] * 11 + [98]


def test_orientation_and_hidden_edges_30x30():
    frame = [PIXEL_OFF] * 900
    frame[0] = 0  # top-left (0, 0)
    rotated = transform_frame(frame, {"rotation": 90, "flip_h": False, "flip_v": False})
    assert len(rotated) == 900
    assert rotated[29] == 0  # top-right (29, 0)
    flipped = transform_frame(frame, {"rotation": 0, "flip_h": False, "flip_v": True})
    assert flipped[29 * 30] == 0  # bottom-left (0, 29)

    assert validate_orientation({"hide_bottom": 25}, width=30, height=30)["hide_bottom"] == 25
    with pytest.raises(ValueError):
        validate_orientation({"hide_bottom": 30}, width=30, height=30)

    lit = [0] * 900
    masked = transform_frame(lit, {"flip_h": True, "hide_left": 2, "hide_bottom": 6})
    assert masked.count(0) == 28 * 24
    assert masked[0] == 0 and masked[27] == 0
    assert masked[28] == 254 and masked[29] == 254
    assert masked[24 * 30] == 254

    assert visible_area([None], tile_width=30, tile_height=30) == (0, 0, 30, 30)
    assert visible_area(
        [{"hide_left": 2, "hide_top": 1}, {"hide_right": 3, "hide_bottom": 6}],
        tile_width=30,
        tile_height=30,
    ) == (2, 1, 55, 23)


def test_rendering_and_design_validation_30x30():
    area = (2, 1, 28, 23)
    pages = render_pages(
        "HI", width=30, height=30, color_byte=0, background_byte=254, icon="heart", area=area
    )
    assert len(pages) == 1
    assert len(pages[0]) == 900
    lit = [(i % 30, i // 30) for i, p in enumerate(pages[0]) if p == 0]
    assert lit and all(2 <= x < 30 and 1 <= y < 24 for x, y in lit)

    clock = render_clock(datetime(2026, 12, 16, 13, 5), width=30, height=30, area=area)
    assert len(clock) == 900

    design = validate_design(
        {
            "format": "hello-fairy-pattern",
            "version": 2,
            "width": 30,
            "height": 30,
            "kind": "picture",
            "frames": [[0] * 900],
            "settings": {"movement": "still", "speed": 100, "brightness": 100},
        }
    )
    assert design["width"] == 30
    assert design["height"] == 30

    anim = validate_design(
        {
            "format": "hello-fairy-pattern",
            "version": 2,
            "width": 30,
            "height": 30,
            "kind": "animation",
            "frames": [[0] * 900, [60] * 900],
            "settings": {"movement": "blink", "speed": 100, "brightness": 100},
        }
    )
    assert len(anim["frames"]) == 2

    with pytest.raises(ValueError):
        validate_design(
            {
                "format": "hello-fairy-pattern",
                "version": 2,
                "width": 30,
                "height": 30,
                "kind": "animation",
                "frames": [[0] * 900, [60] * 900, [120] * 900],
                "settings": {"movement": "blink", "speed": 100, "brightness": 100},
            }
        )


async def test_bsl96_status_brightness_uses_percent_not_legacy_divisor(api, client):
    await api._handle_notification(None, bytearray(_build_info_packet(BSL96_INFO)))
    assert api.studio_snapshot["diy_supported"] is True
    assert api.studio_snapshot["animation_max_frames"] == 2
    assert api.curtain_dimensions == (30, 30)

    await api._handle_notification(None, bytearray(BSL96_STATUS_PACKET))
    assert api.brightness == 100
    assert api.studio_snapshot["reported"]["brightness_percent"] == 100.0
    assert api.current_preset == 27


async def test_bsl96_set_frame_and_animation_30x30(api, client):
    await api._handle_notification(None, bytearray(_build_info_packet(BSL96_INFO)))
    api._verified_diy_client = client
    api._verified_diy_source = client._connected_scanner.source
    api.state = True

    with pytest.raises(ValueError, match="device reported 30x30"):
        await api.set_frame([0] * 400)
    with pytest.raises(ValueError, match="More than two pictures"):
        await api.set_two_picture_animation([[0] * 900, [60] * 900, [120] * 900])
    client.write_gatt_char.assert_not_awaited()

    with patch("custom_components.hello_fairy_ble.api.asyncio.sleep", return_value=None):
        await api.set_frame([60] * 900)

    sent = [call.args[1] for call in client.write_gatt_char.await_args_list]
    da_writes = [pkt for pkt in sent if pkt[1] == 0xDA]
    assert [len(p) for p in da_writes] == [242] * 11 + [98]
    assert len(api.studio_snapshot["last_upload"]["frames"][0]) == 900
