"""Captured native animation uploads for Hello Fairy curtains.

Generated with aurora@aurora-smart-home (ha-integration-dev skill)
https://github.com/tonylofgren/aurora-smart-home
"""

from __future__ import annotations

from collections.abc import Sequence

from .curtain_protocol import profile_key
from .pixel_protocol import (
    MATRIX_HEIGHT,
    MATRIX_WIDTH,
    build_packet,
    expected_da_packet_lengths,
    iter_pixel_update_packets,
    row_major_frame_to_updates,
)

MAX_ANIMATION_FRAMES = 8
EIGHT_PICTURE_PROFILES = frozenset(
    {
        ("25025", "4.7.2", 400, 20, 20, 3),
        ("25025", "4.8.0", 400, 20, 20, 3),
    }
)


def animation_frame_limit(info: dict | None) -> int:
    """Return the largest captured picture count for the reported curtain."""
    return MAX_ANIMATION_FRAMES if profile_key(info) in EIGHT_PICTURE_PROFILES else 2


def build_animation_sequence(
    frames: Sequence[Sequence[int]],
    *,
    width: int = MATRIX_WIDTH,
    height: int = MATRIX_HEIGHT,
) -> list[tuple[str, bytes, float]]:
    """Keep captured command/slot order with conservative upload pacing.

    The multi-picture sequence comes from the capture and hardware test in #37.
    DA waits use the verified 300ms still-image upload cadence.
    """
    count = len(frames)
    if not 2 <= count <= MAX_ANIMATION_FRAMES:
        raise ValueError("Animations require two to eight complete pictures")
    pixel_count = width * height
    checked = []
    for frame in frames:
        if len(frame) != pixel_count or any(
            type(p) is not int or not (0 <= p <= 180 or p in (254, 255)) for p in frame
        ):
            raise ValueError(
                f"each picture needs exactly {pixel_count} supported integer colors"
            )
        checked.append(list(frame))

    expected_lengths = expected_da_packet_lengths(pixel_count)
    sequence = []
    if count > 2:
        sequence.append(("D0 picture count", build_packet(0xD0, [5, 100, 100, count]), 0.30))
    sequence.append(("captured D0 initialization", bytes.fromhex("aad0040564640752"), 0.025))
    for slot, frame in enumerate(checked, 1):
        sequence.append((f"slot {slot} begin", build_packet(0xD7, [slot, 0]), 0.025))
        if slot == 1 and count == 2:
            sequence.append(
                ("captured D0 upload settings", bytes.fromhex("aad004056464004b"), 0.25)
            )
        updates = sorted(
            row_major_frame_to_updates(frame, width=width, height=height),
            key=lambda p: p[0] * height + p[1],
        )
        packets = [
            build_packet(0xDA, [slot, *packet[4:-1]])
            for packet in iter_pixel_update_packets(updates, width=width, height=height)
        ]
        if [len(p) for p in packets] != expected_lengths:
            raise RuntimeError("animation framing invariant failed")
        sequence.extend(
            (f"slot {slot} DA {number}/{len(packets)}", packet, 0.30)
            for number, packet in enumerate(packets, 1)
        )
        sequence.append((f"slot {slot} end", build_packet(0xD7, [slot, 2]), 0.025))
    sequence.extend(
        [
            ("captured D0 playback", bytes.fromhex("aad004056464024d"), 0.025),
            ("captured trailing DC command", bytes.fromhex("aadc010087"), 0.20),
        ]
    )
    return sequence
