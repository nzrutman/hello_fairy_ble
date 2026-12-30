"""M60 tree string (52 pixels, DIY type 5), checked against an official-app capture."""

from custom_components.hello_fairy_ble.diy_controls import decode_device_info, decode_status
from custom_components.hello_fairy_ble.string_protocol import (
    StringPattern,
    build_upload_sequence,
    is_string_profile,
)

INFO = bytes.fromhex(
    "aa0023302e302e314d3630000000000000000000000000003434340100050402033a08010c0067"
)

# The owner's saved app design, read back from the capture.
TREE = (
    "h0, h60, h120, h180, h240, h300, h0, h60, h120, h0, "
    "h240, h300, h0, h60, h120, h0, h240, h300, h0, h60, "
    "h120, h180, h240, h300, h0, h60, h120, h180, h240, h300, "
    "h0, h60, h120, h0, h240, h300, h0, h60, h120, h0, "
    "h240, h300, h0, h60, h120, h0, h240, h300, h0, h60, "
    "h120, h0"
)


def _packets(colors):
    pattern = StringPattern(colors=colors, speed=100, brightness=50)
    steps = build_upload_sequence(pattern.pixels(52), motion="still", speed=100, brightness=50)
    return [packet.hex() for _, packet, _ in steps]


def _capture(pixels):
    body = "".join(f"00{i:02x}{p:02x}" for i, p in enumerate(pixels))
    frame = bytes.fromhex("aada9d01" + body)
    pixel_packet = (frame + bytes([sum(frame) & 255])).hex()
    return [
        "aad0040032640317",
        "aad0040032640014",
        pixel_packet,
        "aad0040032640418",
        "aad0040032640115",
    ]


def test_m60_is_recognised_from_its_own_reply():
    info = decode_device_info(INFO)
    assert (info["model"], info["led_count"], info["diy_type"]) == ("M60", 52, 5)
    assert is_string_profile(info)
    assert not is_string_profile({**info, "model": "OTHER"})


def test_uploads_match_the_app_byte_for_byte():
    red = _packets("red")
    assert red == _capture([0] * 52)
    assert red[2].endswith("0050")
    blue_first = _packets("h240, h0*51")
    assert blue_first == _capture([120] + [0] * 51)
    assert blue_first[2].endswith("c8")
    tree = _packets(TREE)
    body = bytes.fromhex(tree[2])
    assert tree == _capture(list(body[6:-1:3]))
    assert body[4 + 3 * 3 + 2 + 18] == 0  # pixel 10 is red in the captured design
    assert tree[2].endswith("f8")


def test_scene_brightness_is_already_percent():
    report = decode_status(bytes.fromhex("aa01080000000102c90032b1"), scene_divisor=1)
    assert report["scene"] == 201
    assert report["brightness_percent"] == 50


def test_single_column_plined99_profile_gate():
    payload = bytearray(28)
    payload[0:5] = b"4.0.1"
    payload[5:13] = b"PLined99"
    payload[20:22] = (99).to_bytes(2, "big")
    payload[22] = 1
    payload[24] = 99
    payload[26] = 1
    body = bytes([0xAA, 0x00, len(payload), *payload])
    info = decode_device_info(body + bytes([sum(body) & 0xFF]))
    assert info == {
        "firmware": "4.0.1",
        "model": "PLined99",
        "led_count": 99,
        "columns": 1,
        "rows": 99,
        "diy_type": 1,
    }
    assert is_string_profile(info)
    assert not is_string_profile({**info, "columns": 3, "rows": 33})
    assert not is_string_profile({**info, "rows": 50})
    assert not is_string_profile({**info, "rows": -1})
    assert not is_string_profile({**info, "rows": True})
