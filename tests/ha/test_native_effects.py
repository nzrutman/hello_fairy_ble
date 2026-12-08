"""APK-derived framing and strict native-effect notification validation.

Generated with aurora@aurora-smart-home (ha-integration-dev skill)
https://github.com/tonylofgren/aurora-smart-home
"""

import pytest

from custom_components.hello_fairy_ble.diy_controls import decode_device_info
from custom_components.hello_fairy_ble.native_capabilities import (
    decode_extensions,
    has_valid_extensions,
    is_music_supported,
    is_researched_profile,
)
from custom_components.hello_fairy_ble.native_effects import (
    build_music_command,
    build_scene_speed_command,
    build_scene_speed_query,
    decode_music_status,
    decode_scene_speed,
)
from custom_components.hello_fairy_ble.pixel_protocol import build_packet


def test_native_music_exact_wire_bytes_and_forced_auto():
    # 03 music; mode 2 manual; sensitivity 50; 100%=1000; hue360; saturation25%=250.
    command = build_music_command(2, 50, 100, 360, 25, False)
    assert command[:12] == bytes.fromhex("aa030903203203e8016800fa")
    assert command[-1] == sum(command[:-1]) & 255
    assert build_music_command(1, 50, 100, 0, 100, False)[4] == 0x11


@pytest.mark.parametrize(
    "position,value",
    [
        (0, 0),
        (0, 5),
        (0, True),
        (1, 0),
        (1, 101),
        (2, 0),
        (2, 101),
        (3, -1),
        (3, 361),
        (4, 101),
        (4, 1.0),
        (5, 1),
    ],
)
def test_music_invalid_fields_fail_before_transport(position, value):
    fields = [2, 50, 100, 0, 100, False]
    fields[position] = value
    with pytest.raises(ValueError):
        build_music_command(*fields)


def test_scene_speed_query_and_exact_reply():
    assert build_scene_speed_query() == bytes.fromhex("aa0c00b6")
    assert build_scene_speed_command(100) == bytes.fromhex("aa0c01641b")
    assert decode_scene_speed(build_packet(0x0C, [0])) == 0
    assert decode_scene_speed(build_packet(0x0C, [100])) == 100


@pytest.mark.parametrize("speed", [-1, 101, True, 5.0, None])
def test_bad_scene_speed(speed):
    with pytest.raises(ValueError):
        build_scene_speed_command(speed)


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"\xaa\x0c\x01\x64\x00",
        build_packet(0x0C, []),
        build_packet(0x0C, [101]),
        build_packet(0x0C, [50, 0]),
        build_packet(0x03, [50]),
    ],
)
def test_scene_speed_never_confuses_ack_malformed_other_command(data):
    assert decode_scene_speed(data) is None


def test_music_readback_preserves_device_values_and_distinguishes_phone():
    music = bytes.fromhex("21500320007803e8")
    report = decode_music_status(build_packet(1, bytes([0, 0, 0, 1, 3]) + music))
    assert report == {
        "music_mode": 2,
        "microphone": "device",
        "auto_color": True,
        "sensitivity": 80,
        "brightness_raw": 800,
        "brightness_percent": 80,
        "hue": 120,
        "saturation_raw": 1000,
    }
    phone = bytes([0x61]) + music[1:]
    report = decode_music_status(build_packet(1, bytes([0, 0, 0, 1, 3]) + phone))
    assert report["microphone"] == "phone"


@pytest.mark.parametrize(
    "music",
    [
        "01500320007803e8",
        "22500320007803e8",
        "21ff0320007803e8",
        "2150ffff007803e8",
        "21500320ffff03e8",
        "215003200078ffff",
    ],
)
def test_bad_music_status_rejected(music):
    assert (
        decode_music_status(build_packet(1, bytes([0, 0, 0, 1, 3]) + bytes.fromhex(music))) is None
    )


def test_music_status_exact_length_checksum_and_status_type():
    music = bytes.fromhex("21500320007803e8")
    packet = build_packet(1, bytes([0, 0, 0, 1, 3]) + music)
    assert decode_music_status(packet[:-1]) is None
    assert decode_music_status(packet[:-1] + bytes([packet[-1] ^ 1])) is None
    assert decode_music_status(build_packet(3, packet[3:-1])) is None
    assert decode_music_status(build_packet(1, packet[3:-1] + b"\x00")) is None


def test_researched_profiles_and_472_device_info_extensions():
    base = {"model": "25025", "led_count": 400, "columns": 20, "rows": 20, "diy_type": 3}
    assert is_researched_profile({**base, "firmware": "4.6.0"}) is True
    assert is_researched_profile({**base, "firmware": "4.7.2"}) is True
    assert is_researched_profile({**base, "model": "BSL78A", "firmware": "4.4.1"}) is True
    assert is_researched_profile({**base, "model": "BSL78A", "firmware": "4.5.1"}) is True
    assert is_researched_profile({**base, "model": "BSL78A", "firmware": "9.9.9"}) is False
    assert (
        is_researched_profile({**base, "led_count": 300, "model": "BSL78A", "firmware": "4.4.1"})
        is False
    )
    assert is_researched_profile(None) is False

    raw_472 = bytes.fromhex(
        "aa 00 1f 34 2e 37 2e 32 32 35 30 32 35 00 00 00 00 00 00 00 00 00 00 "
        "01 90 14 01 14 02 03 02 07 08 03 93"
    )
    assert decode_extensions(raw_472) == {"music_mode": 3}
    assert has_valid_extensions(raw_472) is True


def test_bsl78a_captured_device_info_and_music_support():
    bsl78a_451_raw = bytes.fromhex(
        "aa001d342e352e3142534c37384100000000000000000001901401140203010715"
    )
    info = decode_device_info(bsl78a_451_raw)
    assert info == {
        "firmware": "4.5.1",
        "model": "BSL78A",
        "led_count": 400,
        "columns": 20,
        "rows": 20,
        "diy_type": 3,
    }
    assert decode_extensions(bsl78a_451_raw) == {}
    assert has_valid_extensions(bsl78a_451_raw) is True

    info_441 = {**info, "firmware": "4.4.1"}
    assert is_music_supported(info_441, {}, extensions_valid=True) is True
    assert is_music_supported(info, {}, extensions_valid=True) is True
    assert is_music_supported(info_441, {"music_mode": 1}, extensions_valid=True) is True
    assert is_music_supported(info_441, {"music_mode": 3}, extensions_valid=True) is True
    assert is_music_supported(info_441, {}, extensions_valid=False) is False
    assert is_music_supported(info_441, {"music_mode": 0}, extensions_valid=True) is False
    assert is_music_supported(info_441, {"music_mode": 2}, extensions_valid=True) is False

    info_25025 = {**info, "model": "25025", "firmware": "4.6.0"}
    assert is_music_supported(info_25025, {}, extensions_valid=True) is False
    assert is_music_supported(info_25025, {"music_mode": 3}, extensions_valid=True) is True
