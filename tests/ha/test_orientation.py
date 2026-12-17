"""Installation transforms preserve pixels and framing (ha-integration-dev skill).
https://github.com/tonylofgren/aurora-smart-home
"""

import pytest

from custom_components.hello_fairy_ble.orientation import (
    transform_frame,
    validate_orientation,
    visible_area,
)


@pytest.mark.parametrize("rotation,index", [(0, 0), (90, 19), (180, 399), (270, 380)])
def test_corner_rotation(rotation, index):
    frame = [254] * 400
    frame[0] = 0
    result = transform_frame(frame, {"rotation": rotation})
    assert result[index] == 0
    assert result.count(0) == 1
    assert frame[0] == 0
    assert frame.count(0) == 1


@pytest.mark.parametrize("flip,index", [("flip_h", 19), ("flip_v", 380)])
def test_installation_flips(flip, index):
    frame = [254] * 400
    frame[0] = 255
    assert transform_frame(frame, {flip: True})[index] == 255


def test_rotation_then_flips_and_four_turns():
    frame = [i % 181 for i in range(400)]
    result = frame[:]
    for _ in range(4):
        result = transform_frame(result, {"rotation": 90})
    assert result == frame
    result = transform_frame(frame, {"rotation": 90, "flip_h": True})
    assert result[0] == frame[0]
    assert sorted(result) == sorted(frame)


@pytest.mark.parametrize("bad", [{"rotation": True}, {"rotation": 45}, {"flip_h": 1}, []])
def test_invalid_orientation_rejected(bad):
    with pytest.raises(ValueError):
        validate_orientation(bad)


def test_hidden_edges_validate_and_omit_zero():
    assert validate_orientation({"hide_left": 0}) == {
        "rotation": 0,
        "flip_h": False,
        "flip_v": False,
    }
    assert validate_orientation({"hide_left": 2, "hide_bottom": 6})["hide_bottom"] == 6


@pytest.mark.parametrize(
    "bad",
    [
        {"hide_left": -1},
        {"hide_top": 20},
        {"hide_right": 1.5},
        {"hide_bottom": True},
        {"hide_left": 10, "hide_right": 10},
        {"hide_top": 19, "hide_bottom": 1},
    ],
)
def test_invalid_hidden_edges_rejected(bad):
    with pytest.raises(ValueError):
        validate_orientation(bad)


def test_hidden_leds_stay_off_before_flip():
    """A curtain cut to 18 x 14, viewed mirrored: artwork columns 0-1 and rows 14-19 hidden."""
    frame = [0] * 400
    result = transform_frame(frame, {"flip_h": True, "hide_left": 2, "hide_bottom": 6})
    assert result.count(0) == 18 * 14
    # Artwork x 2..19 lands on physical x 17..0 after the flip; rows 14..19 stay off.
    assert result[0] == 0 and result[17] == 0
    assert result[18] == 254 and result[19] == 254
    assert result[14 * 20] == 254


def test_visible_area_across_curtains():
    assert visible_area([None]) == (0, 0, 20, 20)
    assert visible_area([{"hide_left": 2, "hide_top": 1}, {"hide_right": 3, "hide_bottom": 6}]) == (
        2,
        1,
        35,
        13,
    )
    assert visible_area([{"hide_right": 2}, None]) == (20, 0, 20, 20)
    assert visible_area([{"hide_bottom": 12}, {"hide_top": 12}]) == (0, 0, 20, 8)
    assert visible_area([None, {"hide_right": 5}, None]) == (0, 0, 35, 20)
