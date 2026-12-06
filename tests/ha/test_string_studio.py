"""String Studio: pixel text round trip, websocket commands, panel registration."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from homeassistant.components import frontend
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.hello_fairy_ble import RuntimeData, studio
from custom_components.hello_fairy_ble.const import CONF_PATTERNS, DOMAIN
from custom_components.hello_fairy_ble.string_protocol import (
    MAX_PATTERN_TEXT,
    StringPattern,
    parse_tokens,
    pixel_token,
    pixels_to_colors_text,
    render,
)
from custom_components.hello_fairy_ble.string_studio import (
    MAX_EDITOR_LEDS,
    STRING_PANEL_PATH,
    pattern_from_editor,
    render_saved_patterns,
)

from .conftest import ADDRESS

M4_INFO = {
    "firmware": "3.1.2",
    "model": "M4",
    "led_count": 50,
    "columns": 50,
    "rows": 1,
    "diy_type": 1,
}


def _expand(text, led_count):
    return render(parse_tokens(text), led_count)


# ---------------------------------------------------------------------------
# Pixel bytes <-> pattern text
# ---------------------------------------------------------------------------


def test_pixel_tokens():
    assert pixel_token(0) == "h0"
    assert pixel_token(60) == "h120"
    assert pixel_token(180) == "h360"
    assert pixel_token(254) == "off"
    assert pixel_token(255) == "white"
    with pytest.raises(ValueError):
        pixel_token(181)


def test_colors_text_is_run_length_and_round_trips_every_byte():
    pixels = [0] * 5 + [255] * 5 + [254, 60, 60]
    text = pixels_to_colors_text(pixels)
    assert text == "h0*5, white*5, off, h120*2"
    assert _expand(text, len(pixels)) == pixels
    every = list(range(181)) + [254, 255]
    assert _expand(pixels_to_colors_text(every), len(every)) == every


def test_colors_text_rejects_bad_input():
    with pytest.raises(ValueError):
        pixels_to_colors_text([])
    with pytest.raises(ValueError):
        pixels_to_colors_text([200])
    with pytest.raises(ValueError):
        pixels_to_colors_text([True])


def test_editor_maximum_fits_pattern_text_limit():
    # Worst case: no two neighbours alike, longest tokens.
    pixels = [178 + (i % 2) for i in range(MAX_EDITOR_LEDS)]
    text = pixels_to_colors_text(pixels)
    assert len(text) <= MAX_PATTERN_TEXT
    StringPattern(colors=text).validate()


def test_pattern_from_editor_validates():
    pattern = pattern_from_editor([0, 0, 255], "forward", 30, 80)
    assert pattern.as_dict() == {
        "colors": "h0*2, white",
        "fill": "repeat",
        "motion": "forward",
        "speed": 30,
        "brightness": 80,
    }
    for pixels in ([], [0] * (MAX_EDITOR_LEDS + 1), [300], "red"):
        with pytest.raises(ValueError):
            pattern_from_editor(pixels, "still", 50, 100)
    with pytest.raises(ValueError):
        pattern_from_editor([0], "spin", 50, 100)


def test_render_saved_patterns_expands_text_and_reports_bad_ones():
    saved = {
        "b": {"colors": "red*5, white*5", "fill": "repeat"},
        "A": {"colors": "red, green", "fill": "stretch", "motion": "blink"},
        "broken": {"colors": "notacolour"},
    }
    rendered = render_saved_patterns(saved, 10)
    assert [p["name"] for p in rendered] == ["A", "b", "broken"]
    assert rendered[0]["pixels"] == [0] * 5 + [60] * 5
    assert rendered[0]["motion"] == "blink"
    assert rendered[1]["pixels"] == [0] * 5 + [255] * 5
    assert "error" in rendered[2] and "pixels" not in rendered[2]


# ---------------------------------------------------------------------------
# Websocket commands
# ---------------------------------------------------------------------------


async def _setup(hass, *, info=M4_INFO, options=None):
    assert await async_setup_component(hass, "http", {})
    await studio.async_setup_studio(hass)
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Hello Fairy-EEFF",
        unique_id=ADDRESS,
        data={"address": ADDRESS, "name": "Hello Fairy-EEFF"},
        options=options or {},
    )
    entry.add_to_hass(hass)
    coordinator = SimpleNamespace(
        device_address=ADDRESS,
        device_name="Hello Fairy-EEFF",
        studio_snapshot={"device_info": info},
        data=SimpleNamespace(current_pattern="Red/Green"),
    )
    entry.runtime_data = RuntimeData(coordinator, Mock())
    return entry


async def _ws(client, **msg):
    await client.send_json_auto_id(msg)
    return await client.receive_json()


async def test_devices_lists_string_lights_and_patterns(hass, hass_ws_client):
    await _setup(hass, options={CONF_PATTERNS: {"Red/Green": {"colors": "red, green"}}})
    client = await hass_ws_client(hass)
    result = await _ws(client, type="hello_fairy_ble/strings/devices")
    assert result["success"] is True
    light = result["result"]["lights"][0]
    assert light["address"] == ADDRESS
    assert light["profile"] == "string"
    assert light["led_count"] == 50
    assert light["patterns"] == ["Red/Green"]
    assert light["current_pattern"] == "Red/Green"
    assert result["result"]["motions"] == ["still", "forward", "backward", "blink", "breathe"]


@pytest.mark.parametrize(
    ("info", "profile"),
    [(None, "unknown"), ({**M4_INFO, "rows": 20, "led_count": 400}, "other")],
)
async def test_devices_without_string_profile_has_no_led_count(hass, hass_ws_client, info, profile):
    await _setup(hass, info=info)
    client = await hass_ws_client(hass)
    light = (await _ws(client, type="hello_fairy_ble/strings/devices"))["result"]["lights"][0]
    assert light["profile"] == profile
    assert light["led_count"] is None


async def test_patterns_render_for_editor(hass, hass_ws_client):
    await _setup(hass, options={CONF_PATTERNS: {"Red/Green": {"colors": "red*2, green*2"}}})
    client = await hass_ws_client(hass)
    result = await _ws(
        client, type="hello_fairy_ble/strings/patterns", address=ADDRESS.lower(), led_count=6
    )
    assert result["success"] is True
    assert result["result"]["patterns"][0]["pixels"] == [0, 0, 60, 60, 0, 0]
    missing = await _ws(
        client, type="hello_fairy_ble/strings/patterns", address="AA:AA:AA:AA:AA:AA", led_count=6
    )
    assert missing["error"]["code"] == "not_found"


async def test_save_update_and_delete(hass, hass_ws_client):
    entry = await _setup(hass, options={"other": 1})
    client = await hass_ws_client(hass)
    save = dict(
        type="hello_fairy_ble/strings/save_pattern",
        address=ADDRESS,
        name="  Deck  ",
        pixels=[0] * 25 + [255] * 25,
        motion="breathe",
        speed=40,
        brightness=70,
    )
    result = await _ws(client, **save)
    assert result["success"] is True, result
    assert result["result"]["name"] == "Deck"
    assert entry.options["other"] == 1
    stored = entry.options[CONF_PATTERNS]["Deck"]
    assert stored == {
        "colors": "h0*25, white*25",
        "fill": "repeat",
        "motion": "breathe",
        "speed": 40,
        "brightness": 70,
    }
    assert StringPattern.from_dict(stored).pixels(50) == [0] * 25 + [255] * 25

    # Same name again needs overwrite, so the editor can ask first.
    exists = await _ws(client, **{**save, "pixels": [254] * 50})
    assert exists["success"] is False and exists["error"]["code"] == "exists"
    assert entry.options[CONF_PATTERNS]["Deck"]["colors"] == "h0*25, white*25"
    updated = await _ws(client, **{**save, "pixels": [254] * 50, "overwrite": True})
    assert updated["success"] is True
    assert entry.options[CONF_PATTERNS]["Deck"]["colors"] == "off*50"

    deleted = await _ws(
        client, type="hello_fairy_ble/strings/delete_pattern", address=ADDRESS, name="Deck"
    )
    assert deleted["success"] is True
    assert entry.options[CONF_PATTERNS] == {}
    again = await _ws(
        client, type="hello_fairy_ble/strings/delete_pattern", address=ADDRESS, name="Deck"
    )
    assert again["error"]["code"] == "not_found"


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"name": "   "}, "invalid"),
        ({"name": "Xmas"}, "invalid"),
        ({"name": "x" * 65}, "invalid"),
        ({"pixels": [999]}, "invalid"),
        ({"pixels": []}, "invalid"),
        ({"motion": "spin"}, "invalid"),
        ({"speed": 101}, "invalid_format"),
        ({"address": "AA:AA:AA:AA:AA:AA"}, "invalid"),
    ],
)
async def test_save_rejects_bad_input(hass, hass_ws_client, change, code):
    entry = await _setup(hass)
    client = await hass_ws_client(hass)
    result = await _ws(
        client,
        **{
            "type": "hello_fairy_ble/strings/save_pattern",
            "address": ADDRESS,
            "name": "Deck",
            "pixels": [0] * 50,
            "motion": "still",
            "speed": 50,
            "brightness": 100,
            **change,
        },
    )
    assert result["success"] is False
    assert result["error"]["code"] == code
    assert CONF_PATTERNS not in entry.options


async def test_save_caps_number_of_patterns(hass, hass_ws_client):
    full = {f"p{i}": {"colors": "red"} for i in range(100)}
    entry = await _setup(hass, options={CONF_PATTERNS: full})
    client = await hass_ws_client(hass)
    msg = dict(
        type="hello_fairy_ble/strings/save_pattern",
        address=ADDRESS,
        pixels=[0],
        motion="still",
        speed=50,
        brightness=100,
    )
    result = await _ws(client, **msg, name="new")
    assert result["error"]["code"] == "invalid"
    assert "new" not in entry.options[CONF_PATTERNS]
    # Updating an existing one is still allowed at the cap.
    assert (await _ws(client, **msg, name="p1", overwrite=True))["success"] is True


@pytest.mark.parametrize(
    "msg",
    [
        {"type": "hello_fairy_ble/strings/devices"},
        {"type": "hello_fairy_ble/strings/patterns", "address": ADDRESS, "led_count": 50},
        {
            "type": "hello_fairy_ble/strings/save_pattern",
            "address": ADDRESS,
            "name": "Deck",
            "pixels": [0],
            "motion": "still",
            "speed": 50,
            "brightness": 100,
        },
        {"type": "hello_fairy_ble/strings/delete_pattern", "address": ADDRESS, "name": "x"},
    ],
)
async def test_non_admin_is_refused(hass, hass_ws_client, hass_read_only_access_token, msg):
    entry = await _setup(hass, options={CONF_PATTERNS: {"x": {"colors": "red"}}})
    client = await hass_ws_client(hass, access_token=hass_read_only_access_token)
    result = await _ws(client, **msg)
    assert result["success"] is False
    assert result["error"]["code"] == "unauthorized"
    assert entry.options[CONF_PATTERNS] == {"x": {"colors": "red"}}


async def test_string_panel_registered_admin_only_and_removed(hass):
    assert await async_setup_component(hass, "http", {})
    assert await async_setup_component(hass, "frontend", {})
    await studio.async_setup_studio(hass)
    await studio.async_register_studio_panel(hass)
    panels = hass.data[frontend.DATA_PANELS]
    panel = panels[STRING_PANEL_PATH]
    assert panel.require_admin is True
    assert panel.sidebar_title == "String Studio"
    assert panel.config["_panel_custom"]["module_url"].endswith(
        f"/string-studio.js?v={studio.VERSION}"
    )
    studio.async_remove_studio_if_unused(hass)
    assert STRING_PANEL_PATH not in hass.data[frontend.DATA_PANELS]
