"""Per-curtain installation transforms, applied only at the transport boundary.

Generated with aurora@aurora-smart-home (ha-integration-dev skill)
https://github.com/tonylofgren/aurora-smart-home
"""

from __future__ import annotations

from .pixel_protocol import (
    MATRIX_HEIGHT,
    MATRIX_WIDTH,
    SUPPORTED_CURTAIN_DIMENSIONS,
    validate_color_byte,
)

# Edge columns/rows that cannot be seen (a shortened curtain, a window frame),
# counted in the editor's artwork coordinates, before rotation and flips.
HIDE_KEYS = ("hide_left", "hide_right", "hide_top", "hide_bottom")


def validate_orientation(
    value: dict | None = None,
    *,
    width: int = MATRIX_WIDTH,
    height: int = MATRIX_HEIGHT,
) -> dict:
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
    max_x, max_y = width - 1, height - 1
    bad_x = any(
        type(hidden[k]) is not int or not 0 <= hidden[k] <= max_x
        for k in ("hide_left", "hide_right")
    )
    bad_y = any(
        type(hidden[k]) is not int or not 0 <= hidden[k] <= max_y
        for k in ("hide_top", "hide_bottom")
    )
    if bad_x or bad_y:
        raise ValueError(f"Hidden edges must be 0–{max_x} columns or 0–{max_y} rows")
    if hidden["hide_left"] + hidden["hide_right"] > max_x:
        raise ValueError("At least one column must stay visible")
    if hidden["hide_top"] + hidden["hide_bottom"] > max_y:
        raise ValueError("At least one row must stay visible")
    # Zero edges are omitted so stored corrections stay unchanged for full curtains.
    result.update({key: n for key, n in hidden.items() if n})
    return result


def _visible_bounds(
    correction: dict,
    *,
    width: int = MATRIX_WIDTH,
    height: int = MATRIX_HEIGHT,
) -> tuple[int, int, int, int]:
    """Return the inclusive start and exclusive end of the visible columns and rows."""
    return (
        correction.get("hide_left", 0),
        correction.get("hide_top", 0),
        width - correction.get("hide_right", 0),
        height - correction.get("hide_bottom", 0),
    )


def visible_area(
    orientations: list[dict | None],
    *,
    tile_width: int = MATRIX_WIDTH,
    tile_height: int = MATRIX_HEIGHT,
) -> tuple[int, int, int, int]:
    """Fit the largest rectangle of visible LEDs, favoring the leftmost on ties."""
    tiles = [
        _visible_bounds(
            validate_orientation(o, width=tile_width, height=tile_height),
            width=tile_width,
            height=tile_height,
        )
        for o in orientations
    ] or [(0, 0, tile_width, tile_height)]
    best = (0, 0, 0, 0)
    for start, (left, top, right, bottom) in enumerate(tiles):
        x = start * tile_width + left
        for end in range(start, len(tiles)):
            if end > start:
                next_left, next_top, next_right, next_bottom = tiles[end]
                if right != tile_width or next_left != 0:
                    break
                top, bottom = max(top, next_top), min(bottom, next_bottom)
                if top >= bottom:
                    break
                right = next_right
            width, height = end * tile_width + right - x, bottom - top
            if width * height > best[2] * best[3]:
                best = (x, top, width, height)
    return best


def _dimensions_for_frame(
    frame: list[int], width: int | None, height: int | None
) -> tuple[int, int]:
    if width is not None or height is not None:
        w = MATRIX_WIDTH if width is None else width
        h = MATRIX_HEIGHT if height is None else height
        if len(frame) != w * h:
            raise ValueError(f"Orientation requires a complete {w}×{h} curtain frame")
        return w, h
    for w, h in SUPPORTED_CURTAIN_DIMENSIONS:
        if len(frame) == w * h:
            return w, h
    raise ValueError("Orientation requires a complete 20×20 or 30×30 curtain frame")


def transform_frame(
    frame: list[int],
    orientation: dict | None = None,
    *,
    width: int | None = None,
    height: int | None = None,
) -> list[int]:
    """Transform a row-major square curtain tile without changing device index framing."""
    w, h = _dimensions_for_frame(frame, width, height)
    if w != h:
        raise ValueError("Orientation requires a square curtain frame")
    for color in frame:
        validate_color_byte(color)
    correction = validate_orientation(orientation, width=w, height=h)
    turns = correction["rotation"] // 90
    left, top, right, bottom = _visible_bounds(correction, width=w, height=h)
    last = w - 1
    result = [254] * (w * h)
    for i, color in enumerate(frame):
        x, y = i % w, i // w
        if not (left <= x < right and top <= y < bottom):
            continue  # hidden LEDs stay off
        for _ in range(turns):
            x, y = last - y, x
        if correction["flip_h"]:
            x = last - x
        if correction["flip_v"]:
            y = last - y
        result[y * w + x] = color
    return result
