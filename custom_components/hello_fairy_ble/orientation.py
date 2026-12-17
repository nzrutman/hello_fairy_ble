"""Per-curtain installation transforms, applied only at the transport boundary.

Generated with aurora@aurora-smart-home (ha-integration-dev skill)
https://github.com/tonylofgren/aurora-smart-home
"""

from __future__ import annotations

from .pixel_protocol import PIXEL_COUNT, validate_color_byte

# Edge columns/rows that cannot be seen (a shortened curtain, a window frame),
# counted in the editor's artwork coordinates, before rotation and flips.
HIDE_KEYS = ("hide_left", "hide_right", "hide_top", "hide_bottom")


def validate_orientation(value: dict | None = None) -> dict:
    """Normalize one installation correction: clockwise rotation, flips, hidden edges."""
    if value is None:
        value = {}
    if not isinstance(value, dict):
        raise ValueError("Curtain orientation must be an object")
    rotation = value.get("rotation", 0)
    flip_h, flip_v = value.get("flip_h", False), value.get("flip_v", False)
    if type(rotation) is not int or rotation not in (0, 90, 180, 270):
        raise ValueError("Curtain rotation must be 0, 90, 180 or 270 degrees")
    if type(flip_h) is not bool or type(flip_v) is not bool:
        raise ValueError("Curtain flip settings must be true or false")
    result = {"rotation": rotation, "flip_h": flip_h, "flip_v": flip_v}
    hidden = {key: value.get(key, 0) for key in HIDE_KEYS}
    if any(type(n) is not int or not 0 <= n <= 19 for n in hidden.values()):
        raise ValueError("Hidden edges must be 0–19 columns or rows")
    if hidden["hide_left"] + hidden["hide_right"] > 19:
        raise ValueError("At least one column must stay visible")
    if hidden["hide_top"] + hidden["hide_bottom"] > 19:
        raise ValueError("At least one row must stay visible")
    # Zero edges are omitted so stored corrections stay unchanged for full curtains.
    result.update({key: n for key, n in hidden.items() if n})
    return result


def _visible_bounds(correction: dict) -> tuple[int, int, int, int]:
    """Return the inclusive start and exclusive end of the visible columns and rows."""
    return (
        correction.get("hide_left", 0),
        correction.get("hide_top", 0),
        20 - correction.get("hide_right", 0),
        20 - correction.get("hide_bottom", 0),
    )


def visible_area(orientations: list[dict | None]) -> tuple[int, int, int, int]:
    """Fit the largest rectangle of visible LEDs, favoring the leftmost on ties."""
    tiles = [_visible_bounds(validate_orientation(o)) for o in orientations] or [(0, 0, 20, 20)]
    best = (0, 0, 0, 0)
    for start, (left, top, right, bottom) in enumerate(tiles):
        x = start * 20 + left
        for end in range(start, len(tiles)):
            if end > start:
                next_left, next_top, next_right, next_bottom = tiles[end]
                if right != 20 or next_left != 0:
                    break
                top, bottom = max(top, next_top), min(bottom, next_bottom)
                if top >= bottom:
                    break
                right = next_right
            width, height = end * 20 + right - x, bottom - top
            if width * height > best[2] * best[3]:
                best = (x, top, width, height)
    return best


def transform_frame(frame: list[int], orientation: dict | None = None) -> list[int]:
    """Transform a row-major 20x20 tile without changing device index framing."""
    if len(frame) != PIXEL_COUNT:
        raise ValueError("Orientation requires a complete 20×20 curtain frame")
    for color in frame:
        validate_color_byte(color)
    correction = validate_orientation(orientation)
    turns = correction["rotation"] // 90
    left, top, right, bottom = _visible_bounds(correction)
    result = [254] * PIXEL_COUNT
    for i, color in enumerate(frame):
        x, y = i % 20, i // 20
        if not (left <= x < right and top <= y < bottom):
            continue  # hidden LEDs stay off
        for _ in range(turns):
            x, y = 19 - y, x
        if correction["flip_h"]:
            x = 19 - x
        if correction["flip_v"]:
            y = 19 - y
        result[y * 20 + x] = color
    return result
