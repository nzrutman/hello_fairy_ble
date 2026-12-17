"""Small deterministic notification rendering (ha-integration-dev skill).
https://github.com/tonylofgren/aurora-smart-home
"""

from .pixel_protocol import SUPPORTED_CURTAIN_DIMENSIONS, validate_color_byte

# A self-authored 3×5 font, avoiding bundled vendor art or external font files.
_ROWS = {
    "A": "010101111101101",
    "B": "110101110101110",
    "C": "011100100100011",
    "D": "110101101101110",
    "E": "111100110100111",
    "F": "111100110100100",
    "G": "011100101101011",
    "H": "101101111101101",
    "I": "111010010010111",
    "J": "001001001101010",
    "K": "101101110101101",
    "L": "100100100100111",
    "M": "101111111101101",
    "N": "101111111111101",
    "O": "010101101101010",
    "P": "110101110100100",
    "Q": "010101101111011",
    "R": "110101110101101",
    "S": "011100010001110",
    "T": "111010010010010",
    "U": "101101101101111",
    "V": "101101101101010",
    "W": "101101111111101",
    "X": "101101010101101",
    "Y": "101101010010010",
    "Z": "111001010100111",
    "0": "111101101101111",
    "1": "010110010010111",
    "2": "110001010100111",
    "3": "110001010001110",
    "4": "101101111001001",
    "5": "111100110001110",
    "6": "011100110101010",
    "7": "111001010010010",
    "8": "010101010101010",
    "9": "010101011001110",
    " ": "000000000000000",
    ":": "000010000010000",
    "-": "000000111000000",
    ".": "000000000000010",
    "!": "010010010000010",
    "?": "110001010000010",
}
_ICONS = {
    "heart": ["01010", "11111", "11111", "01110", "00100"],
    "bell": ["00100", "01110", "01110", "11111", "00100"],
    "door": ["11111", "10001", "10011", "10001", "11111"],
}


def _frame_area(width, area, height=20):
    if (
        type(height) is not int
        or (height, height) not in SUPPORTED_CURTAIN_DIMENSIONS
        or type(width) is not int
        or width not in range(height, height * 8 + 1, height)
    ):
        raise ValueError("Choose one to eight curtains")
    x, y, columns, rows = area if area is not None else (0, 0, width, height)
    if not (0 <= x and 0 <= y and 0 < columns and 0 < rows):
        raise ValueError("Visible area is invalid")
    if x + columns > width or y + rows > height:
        raise ValueError("Visible area is larger than the curtains")
    return x, y, columns, rows


def _draw_line(frame, width, text, x, columns, top, color_byte, *, compact_colon=False):
    glyphs = [_ROWS[char][1::3] if compact_colon and char == ":" else _ROWS[char] for char in text]
    line_width = sum(len(glyph) // 5 for glyph in glyphs) + len(glyphs) - 1
    left = x + (columns - line_width) // 2
    for glyph in glyphs:
        stride = len(glyph) // 5
        for offset, bit in enumerate(glyph):
            if bit == "1":
                frame[(top + offset // stride) * width + left + offset % stride] = color_byte
        left += stride + 1


def render_pages(
    text, width=20, color_byte=0, background_byte=254, icon="none", area=None, *, height=20
):
    """Render centered messages, paging text and icons when space is limited."""
    validate_color_byte(color_byte)
    validate_color_byte(background_byte)
    x, y, columns, rows = _frame_area(width, area, height)
    if not isinstance(text, str) or len(text) > 160 or not text and icon == "none":
        raise ValueError("Enter 1–160 characters or choose a notification icon")
    text = text.upper()
    if any(c not in _ROWS for c in text):
        raise ValueError("Use letters A–Z, digits, spaces, colon, dash, period, ! or ?")
    if icon not in ("none", *_ICONS):
        raise ValueError("Choose none, bell, heart or door")
    if rows < 5 or columns < (5 if icon != "none" else 3):
        raise ValueError("The visible area is too small for this message")

    pages = []
    background = [background_byte] * (width * height)
    centered_top = y + (rows - 5) // 2
    stacked = icon != "none" and bool(text) and rows >= 13
    # Retain the original icon at row 2 and text at row 10 on a full 20x20 curtain.
    icon_top = y + max(0, (rows - 16) // 2) if stacked else centered_top
    icon_frame = background.copy()
    if icon != "none":
        icon_left = x + (columns - 5) // 2
        for dy, row in enumerate(_ICONS[icon]):
            for dx, bit in enumerate(row):
                if bit == "1":
                    icon_frame[(icon_top + dy) * width + icon_left + dx] = color_byte
        if not stacked:
            pages.append(icon_frame)

    per_page = (columns + 1) // 4
    top = icon_top + 8 if stacked else centered_top
    base = icon_frame if stacked else background
    for start in range(0, len(text), per_page):
        frame = base.copy()
        _draw_line(frame, width, text[start : start + per_page], x, columns, top, color_byte)
        pages.append(frame)
    return pages


def render_clock(
    now, width=20, clock_format="24h", color_byte=0, background_byte=254, area=None, *, height=20
):
    """Render minute precision, with 12h mode using 1–12 without an AM/PM suffix."""
    if clock_format not in ("24h", "12h"):
        raise ValueError("Clock format must be 24h or 12h")
    validate_color_byte(color_byte)
    validate_color_byte(background_byte)
    x, y, columns, rows = _frame_area(width, area, height)
    if columns < 17 or rows < 5:
        raise ValueError("The clock requires a visible area at least 17 columns by 5 rows")
    hour = now.hour if clock_format == "24h" else now.hour % 12 or 12
    frame = [background_byte] * (width * height)
    _draw_line(
        frame,
        width,
        f"{hour:02d}:{now.minute:02d}",
        x,
        columns,
        y + (rows - 5) // 2,
        color_byte,
        compact_colon=columns < 19,
    )
    return frame
