"""Conservative APK capability decoding; unknown extension tags stop parsing.

Generated with aurora@aurora-smart-home (ha-integration-dev skill)
https://github.com/tonylofgren/aurora-smart-home
"""

from .curtain_protocol import is_bsl78a


def decode_extensions(data: bytes) -> dict | None:
    """GetDeviceInfoCmd's counted, variable-width extension list.

    Unknown fields have no length marker, so skipping them would invent later
    capabilities. Return None for malformed replies and an empty dict for
    valid replies with no recognized capabilities.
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


RESEARCHED_PROFILES = frozenset(
    {
        ("25025", "4.6.0", 400, 20, 20, 3),
        ("25025", "4.7.2", 400, 20, 20, 3),
        ("25025", "4.8.0", 400, 20, 20, 3),
    }
)
BSL78A_441_PROFILE = ("BSL78A", "4.4.1", 400, 20, 20, 3)
BSL96_480_PROFILE = ("BSL96", "4.8.0", 900, 30, 30, 3)


def _profile_key(info: dict | None) -> tuple | None:
    if info is None:
        return None
    return tuple(
        info.get(k) for k in ("model", "firmware", "led_count", "columns", "rows", "diy_type")
    )


def is_bsl78a_music_profile(info: dict | None) -> bool:
    """Match the two BSL78A profiles with device-microphone support."""
    return _profile_key(info) == BSL78A_441_PROFILE or is_bsl78a(info)


def is_bsl96_music_profile(info: dict | None) -> bool:
    """Match the physically verified BSL96 / 4.8.0 30x30 profile for mic music."""
    return _profile_key(info) == BSL96_480_PROFILE


def is_researched_profile(info: dict | None) -> bool:
    """New native controls remain restricted to verified model/firmware profiles."""
    return _profile_key(info) in RESEARCHED_PROFILES


def is_music_supported(info: dict | None, extensions: dict | None) -> bool:
    """Return True when built-in device microphone music mode is supported.

    The BSL78A profiles and the verified BSL96 (4.8.0) 30x30 curtain support
    the built-in mic without advertising extension tag 08.
    """
    if extensions is None:
        return False
    music_mode = extensions.get("music_mode")
    if is_bsl78a_music_profile(info) or is_bsl96_music_profile(info):
        return music_mode in (None, 1, 3)
    return is_researched_profile(info) and music_mode == 3
