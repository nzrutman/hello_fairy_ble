"""Profile-scoped codecs for the BSL78A curtain controllers.

All vectors in this module come from original PacketLogger captures kept
private to this fork. The upstream ``25025`` / ``4.6.0`` profile uses an
additive checksum for outgoing frames; the captured BSL78A / ``4.5.1`` profile
uses a fixed ``BB`` terminator for most opcodes and an additive checksum for a
small, explicitly listed set. Replies use an additive checksum in both cases.

This module deliberately fails closed: an opcode without captured framing is
never sent using a guessed trailer, and no catalogue or direction semantics are
invented where only byte structure was observed.
"""

from __future__ import annotations

from collections.abc import Sequence

from .native_effects import build_music_command
from .pixel_protocol import rgb_to_pixel_byte

# (model, firmware, led_count, columns, rows, diy_type)
LEGACY_PROFILE = ("25025", "4.6.0", 400, 20, 20, 3)
CURTAIN_PROFILE = ("BSL78A", "4.5.1", 400, 20, 20, 3)
SUPPORTED_PROFILES = (LEGACY_PROFILE, CURTAIN_PROFILE)

OP_INFO = 0x00
OP_STATUS = 0x01
OP_POWER = 0x02
OP_COLOR = 0x03
OP_CLOCK = 0x05
OP_SCENE_SPEED = 0x0C
OP_REMOTE = 0x0F
OP_GROUP = 0x20
OP_BUILTIN_PICTURE = 0xD8
OP_FLIP = 0xE0
OP_NATIVE_TEXT_CONFIG = 0xD3
OP_NATIVE_TEXT = 0xDD
OP_STATIC_INIT = 0xD0
OP_STATIC_DATA = 0xDA
OP_PALETTE = 0xA6

# Opcodes whose BSL78A outgoing frames end in a captured fixed BB terminator.
_FIXED_BB = frozenset(
    {
        OP_INFO,
        OP_POWER,
        OP_COLOR,
        OP_CLOCK,
        OP_SCENE_SPEED,
        OP_GROUP,
        OP_BUILTIN_PICTURE,
        OP_NATIVE_TEXT_CONFIG,
        OP_NATIVE_TEXT,
        OP_STATIC_INIT,
        OP_STATIC_DATA,
    }
)
# Opcodes that still use an additive checksum on BSL78A outgoing frames.
_SELECTIVE = frozenset({OP_STATUS, OP_REMOTE, OP_FLIP, OP_PALETTE})
# Other operation values observed in the individual-control captures.
_OTHER_KNOWN = frozenset({0x0A, 0x04, 0x06, 0x07})


def profile_key(info: dict | None) -> tuple | None:
    """Return the evidence-backed profile tuple for an info dict, or None."""
    if not info:
        return None
    return tuple(
        info.get(key) for key in ("model", "firmware", "led_count", "columns", "rows", "diy_type")
    )


def is_supported_curtain(info: dict | None) -> bool:
    """True only for profiles with captured curtain behaviour."""
    return profile_key(info) in SUPPORTED_PROFILES


def is_bsl78a(info: dict | None) -> bool:
    """True only for the target BSL78A / 4.5.1 curtain profile."""
    return profile_key(info) == CURTAIN_PROFILE


def validate_reply(data: bytes) -> bool:
    """Validate an AA-framed reply with an additive checksum and declared length."""
    return (
        len(data) >= 4
        and data[0] == 0xAA
        and data[2] == len(data) - 4
        and sum(data[:-1]) & 0xFF == data[-1]
    )


def frame(command: Sequence[int], *, bsl78a: bool) -> bytes:
    """Append the evidence-backed trailer for one command.

    ``command`` is ``[0xAA, opcode, payload_length, *payload]``. The payload
    length is checked against the supplied bytes; mismatches are rejected
    rather than repaired.
    """
    if len(command) < 3 or command[0] != 0xAA:
        raise ValueError("command must be an AA-prefixed frame with a length byte")
    opcode = command[1]
    payload_length = command[2]
    if not 0 <= payload_length <= 255 or len(command) != 3 + payload_length:
        raise ValueError("declared payload length does not match the command")
    if any(not 0 <= byte <= 255 for byte in command):
        raise ValueError("command bytes must be 0..255")

    if bsl78a:
        known = _FIXED_BB | _SELECTIVE | _OTHER_KNOWN
        if opcode not in known:
            raise ValueError(f"no captured BSL78A framing for opcode 0x{opcode:02x}")
        if opcode in _FIXED_BB:
            trailer = 0xBB
        elif opcode == OP_STATUS:
            # Status query is additive even with an empty payload (AA 01 00 AB).
            trailer = sum(command) & 0xFF
        elif opcode in _SELECTIVE and payload_length == 0:
            # 0F/E0 queries were captured with the fixed BB terminator;
            # their setters use an additive checksum.
            trailer = 0xBB
        else:
            trailer = sum(command) & 0xFF
    else:
        # Preserve every existing legacy opcode exactly as upstream sends it.
        trailer = sum(command) & 0xFF
    return bytes([*command, trailer])


def _command(opcode: int, payload: Sequence[int]) -> list[int]:
    return [0xAA, opcode, len(payload), *payload]


def info_query() -> list[int]:
    return _command(OP_INFO, [])


def status_query() -> list[int]:
    return _command(OP_STATUS, [])


def power(enabled: bool) -> list[int]:
    return _command(OP_POWER, [1 if enabled else 0])


def hsv(hue: int, saturation: int, value: int) -> list[int]:
    """HSV in HA units: hue 0..360, saturation/value 0..100 percent."""
    if not 0 <= hue <= 360 or not 0 <= saturation <= 100 or not 0 <= value <= 100:
        raise ValueError("HSV values out of range")
    saturated = saturation * 10
    valued = value * 10
    return _command(
        OP_COLOR,
        [
            0x01,
            hue >> 8,
            hue & 0xFF,
            saturated >> 8,
            saturated & 0xFF,
            valued >> 8,
            valued & 0xFF,
        ],
    )


def preset(number: int, brightness: int) -> list[int]:
    """Captured preset setter: mode 02, one-byte preset, BE16 brightness 0..1000."""
    if not 1 <= number <= 58 or not 0 <= brightness <= 1000:
        raise ValueError("preset or brightness out of range")
    return _command(OP_COLOR, [0x02, number, brightness >> 8, brightness & 0xFF])


def clock_sync(epoch_seconds: int, *, sign: int = 0, offset_minutes: int = 0) -> list[int]:
    """Captured clock payload: BE32 epoch followed by three offset bytes.

    All captured target-profile clocks use zeros for the three trailing bytes;
    non-zero offsets are accepted only as a last-requested value and must not
    be claimed as verified device behaviour.
    """
    if not 0 <= epoch_seconds <= 0xFFFFFFFF:
        raise ValueError("epoch seconds out of range")
    if sign not in (0, 1) or not 0 <= offset_minutes <= 0xFFFF:
        raise ValueError("clock offset out of range")
    return _command(
        OP_CLOCK,
        [
            (epoch_seconds >> 24) & 0xFF,
            (epoch_seconds >> 16) & 0xFF,
            (epoch_seconds >> 8) & 0xFF,
            epoch_seconds & 0xFF,
            sign,
            (offset_minutes >> 8) & 0xFF,
            offset_minutes & 0xFF,
        ],
    )


def speed_query() -> list[int]:
    return _command(OP_SCENE_SPEED, [])


def remote(enabled: bool) -> list[int]:
    return _command(OP_REMOTE, [1 if enabled else 0])


def remote_query() -> list[int]:
    """Captured `AA 0F 00 BB` query."""
    return _command(OP_REMOTE, [])


def flip_query() -> list[int]:
    """Captured `AA E0 00 BB` query."""
    return _command(OP_FLIP, [])


def decode_control_reply(data: bytes, opcode: int) -> bool | None:
    """Decode `AA <opcode> 01 <0|1> <checksum>` from a query or write echo."""
    if (
        len(data) != 5
        or data[0] != 0xAA
        or data[1] != opcode
        or data[2] != 1
        or data[3] not in (0, 1)
        or sum(data[:-1]) & 0xFF != data[-1]
    ):
        return None
    return bool(data[3])


def flip(enabled: bool) -> list[int]:
    return _command(OP_FLIP, [1 if enabled else 0])


def group_assign(role: int, count: int = 2, flag: int = 1) -> list[int]:
    """Captured native group configuration command."""
    if not 0 <= role <= 7 or not 1 <= count <= 8 or flag not in (0, 1):
        raise ValueError("group parameters out of range")
    return _command(OP_GROUP, [role, count, flag])


def group_release() -> list[int]:
    """Captured leave-group vector (role 0, size 1, flag 0)."""
    return _command(OP_GROUP, [0x00, 0x01, 0x00])


def music_command(
    mode: int,
    sensitivity: int,
    brightness: int,
    hue: int,
    saturation: int,
    auto_color: bool,
) -> list[int]:
    """Captured `03/09` device-microphone payload with target-profile framing.

    The payload builder is shared with the researched profile; only the frame
    trailer is profile-scoped. Phone microphone modes are rejected upstream.
    """
    built = build_music_command(mode, sensitivity, brightness, hue, saturation, auto_color)
    return list(built[:-1])


def builtin_picture(
    primary: int, variant: int, speed: int, direction: int, brightness: int
) -> list[int]:
    """Captured D8/05 payload, five independent byte fields.

    Offsets: 0 primary picture ID, 1 variant ID, 2 speed 0..100, 3 direction,
    4 brightness 0..100. Speed changes must retransmit all five fields; there
    is deliberately no 0x0C setter for this profile.
    """
    if not 0 <= primary <= 255 or not 0 <= variant <= 255:
        raise ValueError("picture IDs must be bytes 0..255")
    if any(
        type(value) is not int or not 0 <= value <= 100 for value in (speed, direction, brightness)
    ):
        raise ValueError("speed, direction and brightness must be integers 0..100")
    return _command(OP_BUILTIN_PICTURE, [primary, variant, speed, direction, brightness])


# Captured native-text sequence parameters from custom-picture.pklg.
TEXT_SETUP_FIELDS = (0x00, 0x06, 0x0C)
TEXT_ACTIVATE_FIELDS = (0x04, 0x00)
TEXT_FIXED_FIELDS = (0x03, 0x64, 0x32, 0xFE)
CAPTURED_TEXT_COLOURS = ((0x96, 0x78, 0x5A), (0x1E, 0x3C, 0x5A), (0x1E, 0x00, 0x96))
MAX_TEXT_CODE_UNITS = 15


def validate_native_text(text: str) -> str:
    """Accept only the BMP ASCII glyph range observed in the original capture."""
    if not isinstance(text, str) or not text:
        raise ValueError("native text must be a non-empty string")
    if len(text) > MAX_TEXT_CODE_UNITS:
        raise ValueError(f"native text exceeds {MAX_TEXT_CODE_UNITS} code units")
    if any(not 0x20 <= ord(char) <= 0x7E for char in text):
        raise ValueError("only ASCII printable glyphs observed in the capture are supported")
    if len(text.encode("utf-16-le")) // 2 != len(text):
        raise ValueError("supplementary-plane characters are not supported")
    return text


def text_setup() -> list[int]:
    """Captured DD/03 setup preceding every native text upload."""
    return _command(OP_NATIVE_TEXT, list(TEXT_SETUP_FIELDS))


def text_activate() -> list[int]:
    """Captured DD/02 activation following a complete text upload."""
    return _command(OP_NATIVE_TEXT, list(TEXT_ACTIVATE_FIELDS))


def text_payload(text: str) -> list[int]:
    """Captured DD/03 text frame: mode 03, code-unit count, UTF-16LE units."""
    validate_native_text(text)
    return _command(
        OP_NATIVE_TEXT,
        [0x03, len(text), *text.encode("utf-16-le")],
    )


def text_config(colour: tuple[int, int, int] | list[int]) -> list[int]:
    """Captured D3/07 display configuration with one observed colour triplet."""
    triplet = tuple(colour)
    if triplet not in CAPTURED_TEXT_COLOURS:
        raise ValueError("display colour is not one of the captured D3 configurations")
    return _command(OP_NATIVE_TEXT_CONFIG, [*TEXT_FIXED_FIELDS, *triplet])


# Captured static-image transfer from custom-picture.pklg.
STATIC_PIXELS = 400
STATIC_RECORDS_PER_PACKET = 30
STATIC_LEADING_BYTE = 0
PALETTE_VALUES = bytes(range(0xB2))  # A6 payload 00..B1, additive trailer 8B
STATIC_INIT_FIELDS = (0x00, 0x64, 0x46, 0x06)
STATIC_BEGIN_FIELDS = (0x0A, 0x64, 0x64, 0x03)
STATIC_PREPARE_FIELDS = (0x0A, 0x64, 0x64, 0x00)
STATIC_COMMIT_FIELDS = (0x0A, 0x64, 0x64, 0x04)
STATIC_APPLY_FIELDS = (0x0A, 0x64, 0x64, 0x01)
STATIC_FINAL_FIELDS = (0x00, 0x64, 0x46, 0x05)


def palette_command() -> list[int]:
    """Captured A6 palette frame; it uses an additive checksum, not BB."""
    return _command(OP_PALETTE, list(PALETTE_VALUES))


def static_init() -> list[int]:
    return _command(OP_STATIC_INIT, list(STATIC_INIT_FIELDS))


def static_begin() -> list[int]:
    return _command(OP_STATIC_INIT, list(STATIC_BEGIN_FIELDS))


def static_prepare() -> list[int]:
    return _command(OP_STATIC_INIT, list(STATIC_PREPARE_FIELDS))


def static_commit() -> list[int]:
    return _command(OP_STATIC_INIT, list(STATIC_COMMIT_FIELDS))


def static_apply() -> list[int]:
    return _command(OP_STATIC_INIT, list(STATIC_APPLY_FIELDS))


def static_final() -> list[int]:
    return _command(OP_STATIC_INIT, list(STATIC_FINAL_FIELDS))


def validate_static_pixels(frame: Sequence[int]) -> list[int]:
    """Validate one complete 20x20 row-major frame of protocol colour bytes."""
    if len(frame) != STATIC_PIXELS:
        raise ValueError(f"static frame must contain exactly {STATIC_PIXELS} pixels")
    result: list[int] = []
    for value in frame:
        if type(value) is not int or not (0 <= value <= 180 or value in (254, 255)):
            raise ValueError("static pixel must be 0..180, 254 (off) or 255 (white)")
        result.append(value)
    return result


def static_colour(r: int, g: int, b: int) -> int:
    """Convert RGB to the captured one-byte hue/white/off representation."""
    return rgb_to_pixel_byte(r, g, b)


def frame_to_wire(frame: Sequence[int]) -> list[int]:
    """Convert one row-major tile to the controller's column-major addressing."""
    pixels = validate_static_pixels(frame)
    return [pixels[(index % 20) * 20 + index // 20] for index in range(STATIC_PIXELS)]


def static_data_packets(frame: Sequence[int]) -> list[list[int]]:
    """Build the captured 13x30 + 10 record DA packets for one complete frame."""
    wire = frame_to_wire(frame)
    packets: list[list[int]] = []
    for start in range(0, STATIC_PIXELS, STATIC_RECORDS_PER_PACKET):
        chunk = wire[start : start + STATIC_RECORDS_PER_PACKET]
        payload = [STATIC_LEADING_BYTE]
        for offset, colour in enumerate(chunk):
            index = start + offset
            payload.extend((index >> 8, index & 0xFF, colour))
        packets.append(_command(OP_STATIC_DATA, payload))
    return packets


def decode_static_packet(data: bytes) -> dict | None:
    """Decode a captured DA packet, accepting either BB or additive trailers."""
    if (
        len(data) < 7
        or data[0] != 0xAA
        or data[1] != OP_STATIC_DATA
        or data[2] != len(data) - 4
        or data[-1] not in (0xBB, sum(data[:-1]) & 0xFF)
    ):
        return None
    payload = data[3:-1]
    if (len(payload) - 1) % 3:
        return None
    records = [
        (int.from_bytes(payload[i : i + 2], "big"), payload[i + 2])
        for i in range(1, len(payload), 3)
    ]
    return {"leading_byte": payload[0], "records": records}


def decode_builtin_picture(data: bytes) -> dict | None:
    """Decode a captured D8/05 write or its additive-checksum echo."""
    if (
        len(data) != 9
        or data[0] != 0xAA
        or data[1] != OP_BUILTIN_PICTURE
        or data[2] != 5
        or data[8] not in (0xBB, sum(data[:-1]) & 0xFF)
    ):
        return None
    primary, variant, speed, direction, brightness = data[3:8]
    if any(value > 100 for value in (speed, direction, brightness)):
        return None
    return {
        "primary": primary,
        "variant": variant,
        "speed": speed,
        "direction": direction,
        "brightness": brightness,
    }
