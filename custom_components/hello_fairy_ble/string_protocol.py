"""Picture DIY for Hello Fairy *string* lights (linear DIY type 1, plus M60 DIY type 5).

Home Assistant independent so packet construction can be unit-tested.

Sources:
- vfxsoup/fairy-lights (hardware-tested on 300-LED strings, firmware 3.0.2, DIY type 1):
  `FairyProtocol.swift`, `Store.swift` `uploadOne`/`sendStored`.
- nzrutman/hello_fairy_ble `PROTOCOL_CURTAIN.md` (D0/DA framing, APK vectors) and this
  package's `pixel_protocol.py` (colour byte encoding).
- AndreasScheicher/fairyctl `docs/protocol.md`: status scene 201 while a DIY picture shows.

Upload sequence (string firmware):
    D0(00, bri, speed, 03)  clear            wait 0.02 s
    D0(00, bri, speed, 00)  begin drawing    wait 0.25 s
    DA(01, idx_hi, idx_lo, colour, ...)      wait 0.30 s after each packet
                                             wait 1.20 s for the light to take the pixels
    D0(00, bri, speed, 04)  commit           wait 0.02 s
    D0(motion, bri, speed, 01)  show         wait 0.20 s
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass

from .pixel_protocol import PIXEL_OFF, PIXEL_WHITE, build_packet, rgb_to_pixel_byte

CMD_DIY_MODE = 0xD0
CMD_DIY_PIXELS = 0xDA

D0_SHOW = 0x01
D0_BEGIN = 0x00
D0_CLEAR = 0x03
D0_COMMIT = 0x04

DIY_SLOT = 0x01
MAX_PIXELS_PER_PACKET = 79  # 242-byte GATT value, as the official app sends
MIN_PIXELS_PER_PACKET = 20  # refuse tiny-packet uploads (unverified on strings)
MAX_STRING_LEDS = 1024
MAX_PATTERN_TEXT = 4096
MAX_SAVED_PATTERNS = 100
MAX_NAME_LENGTH = 64

# Scene number the controller reports while a DIY picture is showing (fairyctl).
STORED_PICTURE_SCENE = 201

# Hardware-tested on string firmware (vfxsoup): 1-4 scroll with wrap-around,
# 5 blink, 6 breathe. Curtain loop codes 7-10 do nothing on strings.
MOTIONS: dict[str, int] = {
    "still": 0,
    "forward": 4,
    "backward": 3,
    "blink": 5,
    "breathe": 6,
}
FILL_MODES = ("repeat", "stretch")

# Pacing copied from the hardware-tested string upload.
DELAY_CLEAR = 0.02
DELAY_BEGIN = 0.25
DELAY_PIXEL_PACKET = 0.30
DELAY_SETTLE = 1.20
DELAY_COMMIT = 0.02
DELAY_SHOW = 0.20

_TOKEN = re.compile(r"^(?P<color>[^*]+?)\s*(?:\*\s*(?P<count>\d+))?$")


def _is_string_diy(info: dict) -> bool:
    """DIY type 1, or the M60 tree string: type 5, same D0/DA packets in an app capture."""
    diy_type = info.get("diy_type")
    return diy_type == 1 or (diy_type == 5 and info.get("model") == "M60")


def is_string_profile(info: dict | None) -> bool:
    """True for a device-reported linear string with a known picture upload."""
    if not isinstance(info, dict):
        return False
    led_count = info.get("led_count")
    rows = info.get("rows")
    columns = info.get("columns")
    return (
        _is_string_diy(info)
        and type(led_count) is int
        and 1 <= led_count <= MAX_STRING_LEDS
        and type(rows) is int
        and (
            0 <= rows <= 1
            or (type(columns) is int and columns == 1 and rows == led_count)
        )
    )


def _percent(name: str, value: int) -> int:
    if type(value) is not int or not 0 <= value <= 100:
        raise ValueError(f"{name} must be an integer 0..100")
    return value


def build_d0(direction: int, brightness: int, speed: int, action: int) -> bytes:
    """D0 picture settings: direction/motion, brightness 0-100, speed 0-100, action."""
    if type(direction) is not int or not 0 <= direction <= 10:
        raise ValueError("motion code must be 0..10")
    return build_packet(
        CMD_DIY_MODE,
        [direction, _percent("brightness", brightness), _percent("speed", speed), action],
    )


def pixels_per_packet(max_write: int) -> int:
    """Pixel entries that fit one write of max_write bytes (5 framing bytes + 3 per pixel)."""
    return max(1, min(MAX_PIXELS_PER_PACKET, (max_write - 5) // 3))


def build_pixel_packets(
    pixels: Sequence[int], *, per_packet: int = MAX_PIXELS_PER_PACKET
) -> list[bytes]:
    """DA packets with plain big-endian LED indexes, slot 1."""
    if not 1 <= per_packet <= MAX_PIXELS_PER_PACKET:
        raise ValueError(f"per_packet must be 1..{MAX_PIXELS_PER_PACKET}")
    packets: list[bytes] = []
    for start in range(0, len(pixels), per_packet):
        payload = [DIY_SLOT]
        for index in range(start, min(len(pixels), start + per_packet)):
            payload += [(index >> 8) & 0xFF, index & 0xFF, validate_pixel(pixels[index])]
        packets.append(build_packet(CMD_DIY_PIXELS, payload))
    return packets


def validate_pixel(value: int) -> int:
    if type(value) is not int or not (0 <= value <= 180 or value in (PIXEL_OFF, PIXEL_WHITE)):
        raise ValueError("pixel byte must be 0..180 (hue/2), 254 (off) or 255 (white)")
    return value


def build_upload_sequence(
    pixels: Sequence[int],
    *,
    motion: str,
    speed: int,
    brightness: int,
    per_packet: int = MAX_PIXELS_PER_PACKET,
) -> list[tuple[str, bytes, float]]:
    """(label, packet, wait-after) steps for one committed string picture."""
    if motion not in MOTIONS:
        raise ValueError(f"motion must be one of: {', '.join(MOTIONS)}")
    if not pixels:
        raise ValueError("a pattern needs at least one pixel")
    packets = build_pixel_packets(pixels, per_packet=per_packet)
    steps = [
        ("D0 clear", build_d0(0, brightness, speed, D0_CLEAR), DELAY_CLEAR),
        ("D0 begin", build_d0(0, brightness, speed, D0_BEGIN), DELAY_BEGIN),
    ]
    for number, packet in enumerate(packets, 1):
        wait = DELAY_PIXEL_PACKET if number < len(packets) else DELAY_SETTLE
        steps.append((f"DA {number}/{len(packets)}", packet, wait))
    steps += [
        ("D0 commit", build_d0(0, brightness, speed, D0_COMMIT), DELAY_COMMIT),
        ("D0 show", build_d0(MOTIONS[motion], brightness, speed, D0_SHOW), DELAY_SHOW),
    ]
    return steps


# ---------------------------------------------------------------------------
# Pattern text -> pixel bytes
# ---------------------------------------------------------------------------


def _default_name_to_rgb(name: str) -> tuple[int, int, int]:
    from homeassistant.util.color import color_name_to_rgb

    return tuple(color_name_to_rgb(name))  # type: ignore[return-value]


def parse_color(
    value: object, name_to_rgb: Callable[[str], tuple[int, int, int]] | None = None
) -> int:
    """One colour: #RRGGBB, [r,g,b], off/black, white, hNNN (hue degrees) or a CSS colour name."""
    if isinstance(value, bool):
        raise ValueError("boolean is not a colour")
    if isinstance(value, (list, tuple)):
        if len(value) != 3 or any(type(v) is not int or not 0 <= v <= 255 for v in value):
            raise ValueError("RGB colours must be three integers 0..255")
        return rgb_to_pixel_byte(*value)
    if not isinstance(value, str):
        raise ValueError(f"unsupported colour {value!r}")
    text = value.strip().lower().replace(" ", "")
    if text in ("off", "black", "none"):
        return PIXEL_OFF
    if text == "white":
        return PIXEL_WHITE
    if re.fullmatch(r"#[0-9a-f]{6}", text):
        return rgb_to_pixel_byte(int(text[1:3], 16), int(text[3:5], 16), int(text[5:7], 16))
    if re.fullmatch(r"h\d{1,3}", text):
        hue = int(text[1:])
        if hue > 360:
            raise ValueError("hue must be 0..360 degrees")
        return min(180, round(hue / 2))
    try:
        rgb = (name_to_rgb or _default_name_to_rgb)(text)
    except ValueError as err:
        raise ValueError(f"unknown colour {value!r}") from err
    return rgb_to_pixel_byte(*rgb)


def parse_tokens(
    colors: str | Iterable[object],
    name_to_rgb: Callable[[str], tuple[int, int, int]] | None = None,
) -> list[tuple[int, int]]:
    """Pattern text or list -> [(pixel byte, count)].

    Text: comma-separated colours, each optionally followed by `*N` for N LEDs,
    for example `red*3, white, #00ff00*2, off`.
    """
    if isinstance(colors, str):
        if len(colors) > MAX_PATTERN_TEXT:
            raise ValueError(f"pattern text is limited to {MAX_PATTERN_TEXT} characters")
        items: list[object] = [part for part in colors.split(",") if part.strip()]
    else:
        items = list(colors)
    if not items:
        raise ValueError("a pattern needs at least one colour")
    if len(items) > MAX_STRING_LEDS:
        raise ValueError(f"a pattern is limited to {MAX_STRING_LEDS} colours")
    tokens: list[tuple[int, int]] = []
    total = 0
    for item in items:
        count = 1
        if isinstance(item, str):
            match = _TOKEN.match(item.strip())
            if not match:
                raise ValueError(f"cannot read colour {item!r}")
            if match["count"] is not None:
                count = int(match["count"])
            item = match["color"]
        total += count
        if count < 1 or total > MAX_STRING_LEDS:
            raise ValueError(f"a pattern is limited to {MAX_STRING_LEDS} LEDs in total")
        tokens.append((parse_color(item, name_to_rgb), count))
    return tokens


def render(tokens: Sequence[tuple[int, int]], led_count: int, fill: str = "repeat") -> list[int]:
    """Expand tokens to exactly led_count pixel bytes.

    repeat:  the sequence is tiled along the string (cut at the end).
    stretch: the sequence is scaled to cover the string once, keeping proportions.
    """
    if not 1 <= led_count <= MAX_STRING_LEDS:
        raise ValueError(f"led_count must be 1..{MAX_STRING_LEDS}")
    if fill not in FILL_MODES:
        raise ValueError(f"fill must be one of: {', '.join(FILL_MODES)}")
    unit = [byte for byte, count in tokens for _ in range(count)]
    if not unit:
        raise ValueError("a pattern needs at least one colour")
    if fill == "repeat":
        return [unit[i % len(unit)] for i in range(led_count)]
    return [unit[i * len(unit) // led_count] for i in range(led_count)]


def pixel_token(value: int) -> str:
    """One pixel byte as pattern text: hNNN (hue degrees), white or off."""
    value = validate_pixel(value)
    if value == PIXEL_OFF:
        return "off"
    if value == PIXEL_WHITE:
        return "white"
    return f"h{value * 2}"


def pixels_to_colors_text(pixels: Sequence[int]) -> str:
    """Exact pixel bytes -> compact pattern text with *N runs; parse_tokens reverses it."""
    if not pixels:
        raise ValueError("a pattern needs at least one pixel")
    if len(pixels) > MAX_STRING_LEDS:
        raise ValueError(f"a pattern is limited to {MAX_STRING_LEDS} LEDs")
    runs: list[list[int]] = []
    for value in pixels:
        validate_pixel(value)
        if runs and runs[-1][0] == value:
            runs[-1][1] += 1
        else:
            runs.append([value, 1])
    text = ", ".join(
        pixel_token(value) + (f"*{count}" if count > 1 else "") for value, count in runs
    )
    if len(text) > MAX_PATTERN_TEXT:
        raise ValueError(f"pattern text is limited to {MAX_PATTERN_TEXT} characters")
    return text


@dataclass(frozen=True)
class StringPattern:
    """A pattern as the user wrote it; rendered against the light's reported LED count."""

    colors: str | tuple[object, ...]
    fill: str = "repeat"
    motion: str = "still"
    speed: int = 50
    brightness: int = 100

    def validate(self, name_to_rgb: Callable[[str], tuple[int, int, int]] | None = None) -> None:
        if self.motion not in MOTIONS:
            raise ValueError(f"motion must be one of: {', '.join(MOTIONS)}")
        if self.fill not in FILL_MODES:
            raise ValueError(f"fill must be one of: {', '.join(FILL_MODES)}")
        _percent("speed", self.speed)
        _percent("brightness", self.brightness)
        parse_tokens(self.colors, name_to_rgb)

    def pixels(
        self, led_count: int, name_to_rgb: Callable[[str], tuple[int, int, int]] | None = None
    ) -> list[int]:
        return render(parse_tokens(self.colors, name_to_rgb), led_count, self.fill)

    @classmethod
    def from_dict(cls, data: dict) -> StringPattern:
        colors = data["colors"]
        if isinstance(colors, list):
            colors = tuple(tuple(c) if isinstance(c, list) else c for c in colors)
        return cls(
            colors=colors,
            fill=data.get("fill", "repeat"),
            motion=data.get("motion", "still"),
            speed=int(data.get("speed", 50)),
            brightness=int(data.get("brightness", 100)),
        )

    def colors_text(self) -> str:
        """The colours as editable text (RGB lists become #rrggbb)."""
        if isinstance(self.colors, str):
            return self.colors
        return ", ".join(
            "#{:02x}{:02x}{:02x}".format(*c) if isinstance(c, (list, tuple)) else str(c)
            for c in self.colors
        )

    def as_dict(self) -> dict:
        return {
            "colors": self.colors_text(),
            "fill": self.fill,
            "motion": self.motion,
            "speed": self.speed,
            "brightness": self.brightness,
        }
