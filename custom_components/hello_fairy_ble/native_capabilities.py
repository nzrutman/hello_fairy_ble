"""Conservative APK capability decoding; unknown extension tags stop parsing.

Generated with aurora@aurora-smart-home (ha-integration-dev skill)
https://github.com/tonylofgren/aurora-smart-home
"""


def _parse_extensions(data: bytes) -> dict | None:
    """GetDeviceInfoCmd's counted, variable-width extension list.

    Unknown fields have no length marker, so skipping them would invent later
    capabilities. Truncation invalidates the entire extension list.
    """
    if (
        len(data) < 31
        or data[:2] != b"\xaa\x00"
        or data[2] != len(data) - 4
        or sum(data[:-1]) & 255 != data[-1]
    ):
        return None
    if len(data) == 31:
        return {}
    p = data[3:-1]
    result = {}
    position = 28
    widths = {1: 1, 2: 0, 3: 1, 4: 2, 7: 0, 8: 1, 9: 6, 10: 13, 12: 1, 13: 1, 14: 1}
    for _ in range(p[27]):
        if position >= len(p):
            return None
        tag = p[position]
        position += 1
        if tag == 11:
            if position >= len(p):
                return None
            width = 1 + p[position]
        elif tag in widths:
            width = widths[tag]
        else:
            return None  # Fail closed: unknown tag length means no reliable list.
        if position + width > len(p):
            return None
        value = p[position : position + width]
        if tag == 2:
            result["scene_loop_advertised"] = True
        elif tag == 8:
            result["music_mode"] = value[0]
        elif tag == 13:
            result["collection_slots_advertised"] = value[0]
        position += width
    if position != len(p):
        return None
    return result


def decode_extensions(data: bytes) -> dict:
    """Return parsed extension tags, or an empty dict on invalid/missing tags."""
    return _parse_extensions(data) or {}


def has_valid_extensions(data: bytes) -> bool:
    """Return True when the AA 00 extension list parsed cleanly without unknown tags."""
    return _parse_extensions(data) is not None


BSL78A_PROFILES = frozenset(
    {
        ("BSL78A", "4.4.1", 400, 20, 20, 3),
        ("BSL78A", "4.5.1", 400, 20, 20, 3),
    }
)

RESEARCHED_PROFILES = (
    frozenset(
        {
            ("25025", "4.6.0", 400, 20, 20, 3),
            ("25025", "4.7.2", 400, 20, 20, 3),
        }
    )
    | BSL78A_PROFILES
)


def _profile_key(info: dict | None) -> tuple | None:
    if info is None:
        return None
    return tuple(
        info.get(k) for k in ("model", "firmware", "led_count", "columns", "rows", "diy_type")
    )


def is_bsl78a_profile(info: dict | None) -> bool:
    """Return True when info matches a verified BSL78A 20x20 curtain profile."""
    return _profile_key(info) in BSL78A_PROFILES


def is_researched_profile(info: dict | None) -> bool:
    """New native controls remain restricted to verified model/firmware profiles."""
    return _profile_key(info) in RESEARCHED_PROFILES


def is_music_supported(
    info: dict | None, extensions: dict, *, extensions_valid: bool = False
) -> bool:
    """Return True when built-in device microphone music mode is supported.

    25025 curtains must advertise extension tag 08 == 3. BSL78A curtains omit
    tag 08 in AA 00 (e.g. ``01 07``) and rely on the app's BSL78A model entry,
    so a cleanly parsed BSL78A AA 00 response grants built-in microphone support
    unless tag 08 explicitly denies it (value 0 or phone-only 2).
    """
    if not is_researched_profile(info):
        return False
    music_mode = extensions.get("music_mode")
    if is_bsl78a_profile(info):
        if music_mode is not None:
            return music_mode in (1, 3)
        return bool(extensions_valid)
    return music_mode == 3
