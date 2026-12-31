"""Pixel/DIY protocol helpers for 20x20 (400-LED), 20x27 (540-LED) and 30x30 (900-LED) Hello Fairy curtain lights.

Protocol details are based on captures from the Hello Fairy app, the
reverse-engineering work in yamatt/curtains, and live hardware verification
on a 30x30 (BSL96 / 4.8.0) curtain. These helpers are intentionally
Home-Assistant independent so packet construction can be unit-tested.
Generated with aurora@aurora-smart-home
(ha-integration-dev skill) https://github.com/tonylofgren/aurora-smart-home
"""

from __future__ import annotations

import colorsys
from collections.abc import Iterable, Sequence

HEADER = 0xAA
MATRIX_WIDTH = 20
MATRIX_HEIGHT = 20
PIXEL_COUNT = MATRIX_WIDTH * MATRIX_HEIGHT
SUPPORTED_CURTAIN_DIMENSIONS: frozenset[tuple[int, int]] = frozenset({(20, 20), (20, 27), (30, 30)})

PACKET_PIXEL_MODE = 0xD0
PACKET_PIXEL_BULK_UPDATE = 0xDA
PACKET_PIXEL_UPDATE = PACKET_PIXEL_BULK_UPDATE  # DIY writes captured from the official Android app

PIXEL_OFF = 0xFE
PIXEL_WHITE = 0xFF
MAX_PIXEL_UPDATES_PER_PACKET = 79  # Android full-frame chunk: 242-byte GATT value


def is_supported_diy_curtain(info: dict | None) -> bool:
    """Return True when GetDeviceInfo reports a supported DIY type 3 curtain."""
    if not isinstance(info, dict):
        return False
    columns = info.get("columns")
    rows = info.get("rows")
    return (
        info.get("diy_type") == 3
        and isinstance(columns, int)
        and isinstance(rows, int)
        and (columns, rows) in SUPPORTED_CURTAIN_DIMENSIONS
        and info.get("led_count") == columns * rows
    )


def curtain_dimensions(info: dict | None) -> tuple[int, int]:
    """Return (columns, rows) for a supported curtain profile, defaulting to 20x20."""
    if is_supported_diy_curtain(info):
        assert info is not None
        return (int(info["columns"]), int(info["rows"]))
    return (MATRIX_WIDTH, MATRIX_HEIGHT)


def expected_da_packet_lengths(pixel_count: int) -> list[int]:
    """Return expected full-frame DA packet lengths for a pixel count (79 px/packet)."""
    if pixel_count < 1:
        raise ValueError("pixel_count must be >= 1")
    full, rem = divmod(pixel_count, MAX_PIXEL_UPDATES_PER_PACKET)
    lengths = [5 + MAX_PIXEL_UPDATES_PER_PACKET * 3] * full
    if rem:
        lengths.append(5 + rem * 3)
    return lengths


def checksum(data: Iterable[int]) -> int:
    """Return Hello Fairy's additive checksum."""
    return sum(data) & 0xFF


def build_packet(packet_type: int, payload: Sequence[int]) -> bytes:
    """Build AA + type + payload length + payload + checksum packet."""
    if not 0 <= packet_type <= 0xFF:
        raise ValueError("packet_type must be 0..255")
    if len(payload) > 0xFF:
        raise ValueError("payload too large for one-byte length field")

    body = [HEADER, packet_type, len(payload), *payload]
    return bytes([*body, checksum(body)])


def build_d0_packet(action: int) -> bytes:
    """Build a D0 sub-command seen in the Android official-app trace."""
    if action not in (0x00, 0x01, 0x03, 0x04):
        raise ValueError("unsupported D0 sub-command")
    return build_packet(PACKET_PIXEL_MODE, [0x00, 0x64, 0x64, action])


def build_draw_mode_packet() -> bytes:
    """Enter the controller's DIY/drawing mode."""
    return build_d0_packet(0x00)


def build_clear_packet() -> bytes:
    """Clear the DIY matrix."""
    return build_d0_packet(0x03)


def pixel_index(x: int, y: int, *, width: int = MATRIX_WIDTH, height: int = MATRIX_HEIGHT) -> int:
    """Map x/y to the controller's column-major pixel index (0..width*height-1)."""
    if not 0 <= x < width:
        raise ValueError(f"x must be 0..{width - 1}")
    if not 0 <= y < height:
        raise ValueError(f"y must be 0..{height - 1}")
    return x * height + y


def validate_color_byte(color_byte: int) -> int:
    if type(color_byte) is not int or not (0 <= color_byte <= 180 or color_byte in (254, 255)):
        raise ValueError("color byte must be an integer 0..180, 254 (off), or 255 (white)")
    return color_byte


def rgb_to_pixel_byte(r: int, g: int, b: int) -> int:
    """Approximate an RGB color using the curtain's one-byte DIY color format.

    Observed protocol behavior:
    - 0xFE = off/black
    - 0xFF = white
    - 0x00..0xB4 ~= hue 0..360 degrees compressed by a factor of 2

    The DIY protocol does not appear to carry per-pixel saturation/brightness,
    so non-white RGB colors are represented by their hue.
    """
    r = max(0, min(255, int(r)))
    g = max(0, min(255, int(g)))
    b = max(0, min(255, int(b)))

    h, s, v = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)

    if v <= 0.05:
        return PIXEL_OFF
    if s <= 0.10:
        return PIXEL_WHITE

    hue_degrees = h * 360.0
    # Captures show green -> 0x3C (60), blue -> 0x78 (120), i.e. hue / 2.
    return min(0xB4, max(0, round(hue_degrees / 2.0)))


def build_pixel_update_packet(
    updates: Sequence[tuple[int, int, int]],
    *,
    width: int = MATRIX_WIDTH,
    height: int = MATRIX_HEIGHT,
) -> bytes:
    """Build one Android-app-compatible DA packet (slot 1) with up to 79 pixels.

    Official Pixel 8 Pro capture, 2026-10-14:
      AA DA 04 01 00 E2 00 6B  -> index 226, color 0x00
    DA payload = [slot (1), index_hi, index_lo, raw_color, ...].
    Full chunks require a confirmed ATT MTU of at least 245; API preflight gates them.
    """
    if not 1 <= len(updates) <= MAX_PIXEL_UPDATES_PER_PACKET:
        raise ValueError(f"one pixel packet must contain 1..{MAX_PIXEL_UPDATES_PER_PACKET} updates")

    payload: list[int] = [0x01]  # DIY canvas/slot ID observed in app capture
    for x, y, color_byte in updates:
        index = pixel_index(x, y, width=width, height=height)
        color = validate_color_byte(color_byte)
        payload.extend([(index >> 8) & 0xFF, index & 0xFF, color])

    return build_packet(PACKET_PIXEL_UPDATE, payload)


def iter_pixel_update_packets(
    updates: Sequence[tuple[int, int, int]],
    *,
    width: int = MATRIX_WIDTH,
    height: int = MATRIX_HEIGHT,
) -> Iterable[bytes]:
    """Yield verified-format DA packets, batching updates 79 pixels at a time."""
    for offset in range(0, len(updates), MAX_PIXEL_UPDATES_PER_PACKET):
        batch = updates[offset : offset + MAX_PIXEL_UPDATES_PER_PACKET]
        if batch:
            yield build_pixel_update_packet(batch, width=width, height=height)


def row_major_frame_to_updates(
    pixels: Sequence[int],
    *,
    width: int = MATRIX_WIDTH,
    height: int = MATRIX_HEIGHT,
) -> list[tuple[int, int, int]]:
    """Convert width*height row-major color bytes to controller x/y updates."""
    expected = width * height
    if len(pixels) != expected:
        raise ValueError(f"frame must contain exactly {expected} pixels")

    updates: list[tuple[int, int, int]] = []
    for y in range(height):
        for x in range(width):
            color = validate_color_byte(pixels[y * width + x])
            updates.append((x, y, color))
    return updates


def split_virtual_frame(
    pixels: Sequence[int],
    curtain_count: int,
    *,
    tile_width: int = MATRIX_WIDTH,
    tile_height: int = MATRIX_HEIGHT,
) -> list[list[int]]:
    """Split one (tile_width * N) x tile_height row-major canvas into N frames.

    Curtains are ordered left-to-right. Each returned frame is row-major tile_width x tile_height.
    """
    if curtain_count < 1:
        raise ValueError("curtain_count must be >= 1")

    virtual_width = tile_width * curtain_count
    expected = virtual_width * tile_height
    if len(pixels) != expected:
        raise ValueError(
            f"virtual frame for {curtain_count} curtains must contain {expected} pixels"
        )

    frames = [[] for _ in range(curtain_count)]
    for y in range(tile_height):
        row_offset = y * virtual_width
        for curtain in range(curtain_count):
            start = row_offset + curtain * tile_width
            end = start + tile_width
            frames[curtain].extend(validate_color_byte(value) for value in pixels[start:end])
    return frames
