"""Golden-vector tests for the captured BSL78A curtain profile.

Vectors come from original vendor-app captures kept private to this fork.
These tests assert bytes and strict validation, not visual meaning.
"""

from __future__ import annotations

import pytest

from custom_components.hello_fairy_ble.curtain_protocol import (
    builtin_picture,
    clock_sync,
    decode_builtin_picture,
    decode_control_reply,
    flip,
    flip_query,
    frame,
    group_assign,
    group_release,
    hsv,
    info_query,
    is_bsl78a,
    is_supported_curtain,
    music_command,
    power,
    preset,
    remote,
    remote_query,
    speed_query,
    status_query,
    validate_reply,
)
from custom_components.hello_fairy_ble.diy_controls import decode_device_info

# Original private capture hello-fairy-device-info.pklg, record 827.
INFO_REPLY = bytes.fromhex("aa001d342e352e3142534c37384100000000000000000001901401140203010715")


def test_captured_info_identifies_target_profile():
    info = decode_device_info(INFO_REPLY)
    assert info == {
        "firmware": "4.5.1",
        "model": "BSL78A",
        "led_count": 400,
        "columns": 20,
        "rows": 20,
        "diy_type": 3,
    }
    assert is_bsl78a(info)
    assert is_supported_curtain(info)
    assert not is_bsl78a(
        {
            "firmware": "4.6.0",
            "model": "25025",
            "led_count": 400,
            "columns": 20,
            "rows": 20,
            "diy_type": 3,
        }
    )
    assert not is_supported_curtain(None)


@pytest.mark.parametrize(
    "command,expected",
    [
        (info_query(), "aa0000bb"),
        (status_query(), "aa0100ab"),
        (power(True), "aa020101bb"),
        (power(False), "aa020100bb"),
        (hsv(360, 0, 100), "aa0307010168000003e8bb"),
        (hsv(240, 100, 100), "aa03070100f003e803e8bb"),
        (preset(1, 1000), "aa0304020103e8bb"),
        (preset(2, 1000), "aa0304020203e8bb"),
        (clock_sync(0x6B0B07FC), "aa05076b0b07fc000000bb"),
        (speed_query(), "aa0c00bb"),
        (music_command(4, 1, 100, 0, 100, True), "aa030903410103e8000003e8bb"),
        # Captured 0x02BE is 702 thousandths (70.2%); integer percent truncates.
        (music_command(4, 44, 100, 231, 70, False), "aa030903402c03e800e702bcbb"),
        (remote(True), "aa0f0101bb"),
        (remote(False), "aa0f0100ba"),
        (flip(True), "aae001018c"),
        (flip(False), "aae001008b"),
        (group_assign(1, 2, 1), "aa2003010201bb"),
        (group_assign(0, 2, 1), "aa2003000201bb"),
        (group_release(), "aa2003000100bb"),
        (builtin_picture(0x0E, 0x04, 0x46, 0x04, 0x64), "aad8050e04460464bb"),
        (builtin_picture(0x04, 0x01, 0x46, 0x01, 0x64), "aad8050401460164bb"),
        (builtin_picture(0x09, 0x01, 0x46, 0x00, 0x64), "aad8050901460064bb"),
        (builtin_picture(0x04, 0x01, 0x46, 0x03, 0x64), "aad8050401460364bb"),
        (builtin_picture(0x09, 0x04, 0x19, 0x00, 0x64), "aad8050904190064bb"),
        (builtin_picture(0x09, 0x04, 0x64, 0x00, 0x64), "aad8050904640064bb"),
        (builtin_picture(0x04, 0x01, 0x46, 0x01, 0x17), "aad8050401460117bb"),
    ],
)
def test_captured_command_vectors(command, expected):
    assert frame(command, bsl78a=True).hex() == expected


def test_legacy_profile_keeps_additive_checksum():
    assert frame(power(True), bsl78a=False).hex() == "aa020101ae"
    assert frame(info_query(), bsl78a=False).hex() == "aa0000aa"


@pytest.mark.parametrize(
    "data",
    [
        INFO_REPLY,
        bytes.fromhex("aa0200ac"),
        bytes.fromhex("aa0c0146fd"),
        bytes.fromhex("aa2000ca"),
        bytes.fromhex("aad8050e0446046447"),
    ],
)
def test_reply_validation_accepts_captured_additive_frames(data):
    assert validate_reply(data)


@pytest.mark.parametrize(
    "data",
    [
        b"",
        bytes.fromhex("aa0200ad"),
        bytes.fromhex("aa010b00000001010168000003e80d"),
        bytes.fromhex("aa010b00000001010168000003e80c00"),
        bytes.fromhex("aa0000bb"),
    ],
)
def test_reply_validation_rejects_malformed_or_non_additive_frames(data):
    assert not validate_reply(data)


@pytest.mark.parametrize(
    "command",
    [
        [0xAA, 0xFF, 0x00],
        [0xAA, 0x20, 0x02, 0x03],  # length mismatch
        [0xBB, 0x02, 0x01, 0x01],  # wrong prefix
    ],
)
def test_framing_fails_closed(command):
    with pytest.raises(ValueError):
        frame(command, bsl78a=True)


@pytest.mark.parametrize(
    "build,args",
    [
        (hsv, (-1, 0, 0)),
        (hsv, (361, 0, 0)),
        (hsv, (0, 101, 0)),
        (preset, (0, 100)),
        (preset, (59, 100)),
        (group_assign, (8, 2, 1)),
        (builtin_picture, (0, 0, 101, 0, 100)),
        (clock_sync, (-1,)),
    ],
)
def test_invalid_parameters_are_rejected(build, args):
    with pytest.raises(ValueError):
        build(*args)


@pytest.mark.parametrize(
    "data,expected",
    [
        (
            "aad8050e04460464bb",
            {"primary": 14, "variant": 4, "speed": 70, "direction": 4, "brightness": 100},
        ),
        (
            "aad8050904190064bb",
            {"primary": 9, "variant": 4, "speed": 25, "direction": 0, "brightness": 100},
        ),
        (
            "aad8050904640064bb",
            {"primary": 9, "variant": 4, "speed": 100, "direction": 0, "brightness": 100},
        ),
        (
            "aad805090419006411",
            {"primary": 9, "variant": 4, "speed": 25, "direction": 0, "brightness": 100},
        ),
    ],
)
def test_captured_d8_speed_field_decodes(data, expected):
    assert decode_builtin_picture(bytes.fromhex(data)) == expected


@pytest.mark.parametrize(
    "data", ["", "aad8050e04460464", "aad8050e04460464bc", "aad8050e04650464bb"]
)
def test_d8_decoder_rejects_malformed_frames(data):
    assert decode_builtin_picture(bytes.fromhex(data)) is None


@pytest.mark.parametrize(
    "command,expected",
    [(remote_query(), "aa0f00bb"), (flip_query(), "aae000bb")],
)
def test_captured_control_query_vectors(command, expected):
    assert frame(command, bsl78a=True).hex() == expected


@pytest.mark.parametrize(
    "data,opcode,expected",
    [
        ("aa0f0100ba", 0x0F, False),
        ("aa0f0101bb", 0x0F, True),
        ("aae001008b", 0xE0, False),
        ("aae001018c", 0xE0, True),
        ("aa0f0100bb", 0x0F, None),
        ("aa0f0200ba", 0x0F, None),
    ],
)
def test_control_reply_decoder(data, opcode, expected):
    assert decode_control_reply(bytes.fromhex(data), opcode) is expected
