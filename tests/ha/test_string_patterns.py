"""String-light patterns: packet vectors, upload sequence, actions and the options editor.

Byte vectors come from vfxsoup/fairy-lights `Tests/FairyCoreTests/ProtocolTests.swift`
and its hardware-tested string upload (`Store.swift` `uploadOne`), plus the APK D0
vectors in this repository's PROTOCOL_CURTAIN.md.
"""

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
import voluptuous as vol
from bleak.backends.device import BLEDevice
from homeassistant.core import Context
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import ServiceValidationError, Unauthorized
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components import hello_fairy_ble as integration
from custom_components.hello_fairy_ble.const import CONF_PATTERNS, DOMAIN, EFFECT_PRESETS
from custom_components.hello_fairy_ble.coordinator import HelloFairyApiData
from custom_components.hello_fairy_ble.light import HelloFairyLight
from custom_components.hello_fairy_ble.pixel_protocol import build_packet
from custom_components.hello_fairy_ble.string_protocol import (
    MAX_NAME_LENGTH,
    MAX_SAVED_PATTERNS,
    MOTIONS,
    StringPattern,
    build_d0,
    build_pixel_packets,
    build_upload_sequence,
    is_string_profile,
    parse_color,
    parse_tokens,
    pixels_per_packet,
    render,
)

from .conftest import ADDRESS

M4_PROFILE = {
    "firmware": "3.1.2",
    "model": "M4",
    "led_count": 50,
    "columns": 50,
    "rows": 1,
    "diy_type": 1,
}

PLINED99_PROFILE = {
    "firmware": "4.0.1",
    "model": "PLined99",
    "led_count": 99,
    "columns": 1,
    "rows": 99,
    "diy_type": 1,
}


def _info_packet(firmware=b"3.1.2", model=b"M4", leds=50, columns=50, rows=1, diy_type=1):
    payload = bytearray(28)
    payload[0:5] = firmware
    payload[5 : 5 + len(model)] = model
    payload[20:22] = leds.to_bytes(2, "big")
    payload[22] = columns
    payload[24] = rows
    payload[26] = diy_type
    return build_packet(0x00, list(payload))


M4_INFO_PACKET = _info_packet()
PLINED99_INFO_PACKET = _info_packet(
    firmware=b"4.0.1", model=b"PLined99", leds=99, columns=1, rows=99, diy_type=1
)
SCENE_201_STATUS = bytes.fromhex("aa01080000000102c90064e3")  # captured, scene 201, raw 100


def _status(scene: int, raw_brightness: int = 100) -> bytes:
    return build_packet(0x01, [0, 0, 0, 1, 2, scene, raw_brightness >> 8, raw_brightness & 255])


# ---------------------------------------------------------------------------
# Packet vectors
# ---------------------------------------------------------------------------


def test_d0_vectors_match_apk_and_vfxsoup():
    assert build_d0(3, 100, 20, 1).hex() == "aad00403641401fa"
    assert build_d0(1, 75, 30, 2).hex() == "aad004014b1e02ea"


def test_captured_single_pixel_da_vector():
    # Captured: AA DA 04 01 00 E2 00 6B -> index 226, colour 0
    pixels = [0xFE] * 227
    pixels[226] = 0
    assert build_pixel_packets(pixels, per_packet=1)[226].hex() == "aada040100e2006b"


def test_pixel_chunking_matches_vfxsoup():
    packets = build_pixel_packets([10] * 300, per_packet=79)
    assert [len(p) for p in packets] == [242, 242, 242, 3 * 63 + 5]
    last = packets[-1]
    assert int.from_bytes(last[-4:-2], "big") == 299
    assert pixels_per_packet(182) == 59
    assert pixels_per_packet(512) == 79
    assert pixels_per_packet(20) == 5


def test_m4_pattern_fits_one_packet():
    packets = build_pixel_packets([0] * 50, per_packet=pixels_per_packet(509))
    assert [len(p) for p in packets] == [155]


def test_upload_sequence_matches_hardware_tested_string_upload():
    """vfxsoup Store.uploadOne: clear, begin, pixels, 1.2 s settle, commit, show-with-motion."""
    pixels = [0] * 25  # one 25-pixel string, as on the tested 300-LED strings
    steps = build_upload_sequence(pixels, motion="forward", speed=50, brightness=80)
    assert [(label, packet.hex(), wait) for label, packet, wait in steps] == [
        ("D0 clear", "aad0040050320303", 0.02),
        ("D0 begin", "aad0040050320000", 0.25),
        ("DA 1/1", build_pixel_packets(pixels)[0].hex(), 1.20),
        ("D0 commit", "aad0040050320404", 0.02),
        ("D0 show", "aad0040450320105", 0.20),
    ]


def test_multi_packet_sequence_waits_between_packets():
    steps = build_upload_sequence([0] * 50, motion="still", speed=50, brightness=100, per_packet=25)
    assert [(label, wait) for label, _, wait in steps] == [
        ("D0 clear", 0.02),
        ("D0 begin", 0.25),
        ("DA 1/2", 0.30),
        ("DA 2/2", 1.20),
        ("D0 commit", 0.02),
        ("D0 show", 0.20),
    ]
    assert int.from_bytes(steps[3][1][4:6], "big") == 25  # second packet starts at LED 25


def test_string_motion_codes():
    assert MOTIONS == {"still": 0, "forward": 4, "backward": 3, "blink": 5, "breathe": 6}


def test_rgb_approximation_matches_vfxsoup():
    assert parse_color([0, 255, 0]) == 60
    assert parse_color([0, 0, 255]) == 120
    assert parse_color("#ffffff") == 0xFF
    assert parse_color("#000000") == 0xFE
    assert parse_color("off") == 0xFE
    assert parse_color("h120") == 60
    assert parse_color("red") == 0
    with pytest.raises(ValueError):
        parse_color("notacolour")


def test_render_repeat_and_stretch():
    # vfxsoup testRepeatingRendersAnyLength / testPaintedResample
    assert render(parse_tokens("red*2, white*2"), 5) == [0, 0, 255, 255, 0]
    assert render(parse_tokens("red, green, blue"), 6, "stretch") == [0, 0, 60, 60, 120, 120]
    assert len(render(parse_tokens(["red", [0, 0, 255]]), 50)) == 50
    with pytest.raises(ValueError):
        parse_tokens("")
    with pytest.raises(ValueError, match="in total"):
        parse_tokens("red*1000, blue*1000")
    with pytest.raises(ValueError, match="characters"):
        parse_tokens("red," * 2000)


def test_profile_gate():
    assert is_string_profile(M4_PROFILE)
    assert is_string_profile(PLINED99_PROFILE)
    assert is_string_profile({**M4_PROFILE, "rows": 0})
    assert not is_string_profile({**PLINED99_PROFILE, "columns": 3, "rows": 33})
    assert not is_string_profile({**PLINED99_PROFILE, "rows": 50})
    assert not is_string_profile({**M4_PROFILE, "rows": -1})
    assert not is_string_profile({**M4_PROFILE, "rows": True})
    assert not is_string_profile({"led_count": 400, "columns": 20, "rows": 20, "diy_type": 3})
    assert not is_string_profile(None)


def test_pattern_round_trip_as_text():
    pattern = StringPattern(colors=("red", (0, 0, 255)), motion="breathe")
    stored = pattern.as_dict()
    assert stored["colors"] == "red, #0000ff"
    assert StringPattern.from_dict(stored).pixels(4) == [0, 120, 0, 120]


# ---------------------------------------------------------------------------
# API: upload over a simulated link
# ---------------------------------------------------------------------------


def _make_api(info_packet=M4_INFO_PACKET, capacity=509):
    from custom_components.hello_fairy_ble.api import HelloFairyAPI

    api = HelloFairyAPI(BLEDevice(ADDRESS, "Hello Fairy-EEFF", {}), lambda: None)
    characteristic = SimpleNamespace(
        handle=9,
        properties=["write-without-response", "write"],
        max_write_without_response_size=capacity,
    )
    written: list[bytes] = []

    async def write(uuid, packet, response):
        written.append(bytes(packet))
        if packet[:3] == b"\xaa\x00\x00":
            await api._handle_notification(None, bytearray(info_packet))
        elif packet[1] in (2, 3):
            cmd = packet[1]
            await api._handle_notification(None, bytearray([170, cmd, 0, (170 + cmd) & 255]))

    api._client = SimpleNamespace(
        is_connected=True,
        mtu_size=512,
        _connected_scanner=SimpleNamespace(source="test-proxy"),
        services=SimpleNamespace(get_characteristic=lambda _: characteristic),
        write_gatt_char=AsyncMock(side_effect=write),
    )
    return api, written


@pytest.fixture
def no_sleep():
    with patch("custom_components.hello_fairy_ble.api.asyncio.sleep", AsyncMock()) as sleep:
        yield sleep


async def test_set_string_pattern_uploads_full_pattern(no_sleep):
    api, written = _make_api()
    api.state = True
    pattern = StringPattern(colors="red*25, blue*25", motion="forward", speed=50, brightness=80)

    result = await api.set_string_pattern(pattern, name="Deck")

    assert result == {"led_count": 50, "packets": 1}
    # Profile identification probes the captured framing first, then legacy.
    assert written[0].hex() in ("aa0000bb", "aa0000aa")
    sent = [p.hex() for p in written[1:]]
    expected_pixels = build_pixel_packets([0] * 25 + [120] * 25)[0].hex()
    assert sent == [
        "aad0040050320303",
        "aad0040050320000",
        expected_pixels,
        "aad0040050320404",
        "aad0040450320105",
    ]
    assert api.current_pattern == "Deck"
    assert api.current_preset == 201
    # The light reports scene 201 while the picture shows: the name stays.
    await api._handle_notification(None, bytearray(SCENE_201_STATUS))
    assert api.current_pattern == "Deck"
    # Single-row DIY type 1 reports brightness in percent (raw 100 = 100 %).
    assert api.brightness == 100
    # The remote or app switching to a built-in scene clears it.
    await api._handle_notification(None, bytearray(_status(5)))
    assert api.current_pattern is None


async def test_set_string_pattern_powers_on_first(no_sleep):
    api, written = _make_api()
    api.state = False
    await api.set_string_pattern(StringPattern(colors="red"))
    assert written[1].hex() == "aa020101ae"


async def test_set_string_pattern_uploads_single_column_plined99(no_sleep):
    api, _written = _make_api(info_packet=PLINED99_INFO_PACKET)
    api.state = True
    result = await api.set_string_pattern(StringPattern(colors="red*33, green*33, blue*33"))
    assert result == {"led_count": 99, "packets": 2}


async def test_curtain_profile_is_refused(no_sleep):
    from .conftest import INFO_PACKET

    api, written = _make_api(info_packet=INFO_PACKET)
    api.state = True
    with pytest.raises(RuntimeError) as exc_info:
        await api.set_string_pattern(StringPattern(colors="red"))
    msg = str(exc_info.value)
    assert "single-row or single-column DIY type 1" in msg
    assert "columns=20, rows=20, diy_type=3" in msg
    assert [p[1] for p in written] == [0x00]  # nothing but the info query


async def test_bluez_acquired_mtu_unblocks_string_pattern(no_sleep):
    api, _written = _make_api(capacity=20)
    bluez_cls = type(
        "BleakClientBlueZDBus", (), {"__module__": "bleak.backends.bluezdbus.client"}
    )
    backend = bluez_cls()
    backend._mtu_size = 512
    api._client._backend = backend
    api.state = True
    result = await api.set_string_pattern(StringPattern(colors="red"))
    assert result == {"led_count": 50, "packets": 1}


async def test_small_write_capacity_is_refused(no_sleep):
    api, written = _make_api(capacity=20)
    api.state = True
    with pytest.raises(RuntimeError, match="at least 20"):
        await api.set_string_pattern(StringPattern(colors="red"))
    assert [p[1] for p in written] == [0x00]


async def test_invalid_pattern_sends_nothing(no_sleep):
    api, written = _make_api()
    with pytest.raises(ValueError):
        await api.set_string_pattern(StringPattern(colors="red", motion="spin"))
    assert written == []


async def test_brightness_on_app_pattern_does_not_switch_to_preset_58(no_sleep):
    api, written = _make_api()
    api.state = True
    await api._handle_notification(None, bytearray(SCENE_201_STATUS))
    assert api.current_preset == 201
    with pytest.raises(RuntimeError, match="Hello Fairy app"):
        await api.set_brightness(40)
    assert not any(p[1] == 0x03 for p in written)


async def test_brightness_on_ha_pattern_reuploads_with_new_brightness(no_sleep):
    api, written = _make_api()
    api.state = True
    await api.set_string_pattern(StringPattern(colors="red", brightness=100), name="Deck")
    written.clear()
    await api.set_brightness(40)
    assert written[-1].hex() == build_d0(0, 40, 50, 1).hex()
    assert api.current_pattern == "Deck"


async def test_pattern_upload_reports_its_speed(no_sleep):
    api, _written = _make_api()
    api.state = True
    await api.set_string_pattern(StringPattern(colors="red", motion="forward", speed=30))
    assert api.current_speed == 30


async def test_speed_entity_change_is_kept_by_brightness_reupload(no_sleep):
    # 0x0C changes a showing pattern's motion speed on the lights (M4, fw 3.1.2).
    api, written = _make_api()
    api.state = True
    await api.set_string_pattern(
        StringPattern(colors="red", motion="forward", speed=30), name="Deck"
    )
    await api.set_speed(80)
    assert written[-1].hex() == "aa0c015007"
    assert api.current_pattern == "Deck"
    written.clear()
    await api.set_brightness(40)
    assert written[-1].hex() == build_d0(4, 40, 80, 1).hex()
    assert api.current_speed == 80


async def test_color_and_effect_clear_the_pattern_name(no_sleep):
    api, _written = _make_api()
    api.state = True
    await api.set_string_pattern(StringPattern(colors="red"), name="Deck")
    await api.set_color_hsv(120, 100, 50)
    assert api.current_pattern is None
    assert not api._ha_owns_string_pattern

    await api.set_string_pattern(StringPattern(colors="red"), name="Deck")
    await api.set_preset(5)
    assert api.current_pattern is None

    await api.set_string_pattern(StringPattern(colors="red"), name="Deck")
    await api.set_effect(next(iter(EFFECT_PRESETS)))
    assert api.current_pattern is None
    assert not api._ha_owns_string_pattern


async def test_curtain_picture_dims_with_the_preset_command(no_sleep):
    from .conftest import INFO_PACKET

    # A curtain showing a Studio picture also reports scene 201; it is not a string
    # light, so brightness keeps the curtain's existing preset path.
    api, written = _make_api(info_packet=INFO_PACKET)
    api.state = True
    await api._handle_notification(None, bytearray(SCENE_201_STATUS))
    await api.set_brightness(40)
    assert written[-1][1] == 0x03
    assert not any(p[1] == 0xD0 for p in written)


async def test_released_unnamed_pattern_is_not_reuploaded(no_sleep):
    api, written = _make_api()
    api.state = True
    await api.set_string_pattern(StringPattern(colors="red"))
    assert api.current_pattern is None
    assert api._ha_owns_string_pattern
    # The app takes over: a built-in scene, then its own DIY picture (scene 201).
    await api._handle_notification(None, bytearray(_status(5)))
    await api._handle_notification(None, bytearray(SCENE_201_STATUS))
    assert not api._ha_owns_string_pattern
    written.clear()
    with pytest.raises(RuntimeError, match="Hello Fairy app"):
        await api.set_brightness(40)
    assert written == []


# ---------------------------------------------------------------------------
# Light entity and actions
# ---------------------------------------------------------------------------


def _light_coordinator(hass, patterns, current_pattern=None):
    return SimpleNamespace(
        hass=hass,
        device_address=ADDRESS,
        device_name="Deck lights",
        device_discovered=True,
        last_update_success=True,
        data=HelloFairyApiData(
            state=True,
            brightness=100,
            mode=2,
            current_preset=201,
            available_effects=["Xmas", *patterns],
            current_pattern=current_pattern,
        ),
        saved_patterns=patterns,
        apply_saved_pattern=AsyncMock(),
        set_power=AsyncMock(),
        set_effect=AsyncMock(),
        async_request_refresh=AsyncMock(),
    )


async def test_light_effect_uploads_saved_pattern(hass):
    patterns = {"Deck": {"colors": "red, white"}}
    coordinator = _light_coordinator(hass, patterns, current_pattern="Deck")
    light = HelloFairyLight(coordinator)
    light.hass = hass

    assert "Deck" in light.effect_list
    assert light.effect == "Deck"
    await light.async_turn_on(effect="Deck", brightness=128)
    coordinator.apply_saved_pattern.assert_awaited_once_with("Deck", brightness=50)
    coordinator.set_effect.assert_not_awaited()

    await light.async_turn_on(effect="Xmas")
    coordinator.set_effect.assert_awaited_once()


def test_light_effect_only_names_presets_in_preset_mode(hass):
    coordinator = _light_coordinator(hass, {"Deck": {"colors": "red"}}, current_pattern="Deck")
    light = HelloFairyLight(coordinator)
    assert light.effect == "Deck"
    coordinator.data.mode = 1
    coordinator.data.current_pattern = "Deck"  # stale name must not show in colour mode
    assert light.effect is None


async def test_set_string_pattern_action_and_save_as(hass):
    entry = MockConfigEntry(domain=DOMAIN, data={"address": ADDRESS, "name": "Deck"}, options={})
    entry.add_to_hass(hass)

    class FakeCoordinator:
        config_entry = entry
        set_string_pattern = AsyncMock()

        @property
        def saved_patterns(self):
            return dict(entry.options.get(CONF_PATTERNS, {}))

    coordinator = FakeCoordinator()
    with (
        patch.object(integration, "async_setup_studio", AsyncMock()),
        patch.object(integration, "_coordinator_for_address", return_value=coordinator),
    ):
        assert await integration.async_setup(hass, {})
        await hass.services.async_call(
            DOMAIN,
            "set_string_pattern",
            {
                "address": ADDRESS,
                "colors": "red*3, white*2",
                "motion": "breathe",
                "save_as": "Candy",
            },
            blocking=True,
        )
        pattern = coordinator.set_string_pattern.await_args.args[0]
        assert pattern.pixels(5) == [0, 0, 0, 255, 255]
        assert coordinator.set_string_pattern.await_args.kwargs == {"name": "Candy"}
        assert entry.options[CONF_PATTERNS]["Candy"]["motion"] == "breathe"

        await hass.services.async_call(
            DOMAIN,
            "set_string_pattern",
            {"address": ADDRESS, "pattern": "Candy", "brightness": 30},
            blocking=True,
        )
        pattern = coordinator.set_string_pattern.await_args.args[0]
        assert (pattern.brightness, pattern.motion) == (30, "breathe")

        with pytest.raises(ServiceValidationError, match="built-in effect"):
            await hass.services.async_call(
                DOMAIN,
                "set_string_pattern",
                {"address": ADDRESS, "colors": "red", "save_as": "Xmas"},
                blocking=True,
            )

        with pytest.raises(ServiceValidationError, match="built-in effect"):
            await hass.services.async_call(
                DOMAIN,
                "set_string_pattern",
                {"address": ADDRESS, "colors": "red", "save_as": " Xmas "},
                blocking=True,
            )
        with pytest.raises(vol.Invalid):
            await hass.services.async_call(
                DOMAIN,
                "set_string_pattern",
                {"address": ADDRESS, "colors": "red", "save_as": "   "},
                blocking=True,
            )
        await hass.services.async_call(
            DOMAIN,
            "set_string_pattern",
            {"address": ADDRESS, "colors": "red", "save_as": "  Padded  "},
            blocking=True,
        )
        assert "Padded" in entry.options[CONF_PATTERNS]
        assert "  Padded  " not in entry.options[CONF_PATTERNS]
        assert "   " not in entry.options[CONF_PATTERNS]
        await hass.auth.async_create_user("owner", group_ids=["system-admin"])
        user = await hass.auth.async_create_user("viewer", group_ids=["system-users"])
        assert not user.is_admin
        with pytest.raises(Unauthorized):
            await hass.services.async_call(
                DOMAIN,
                "set_string_pattern",
                {"address": ADDRESS, "colors": "red", "save_as": "Mine"},
                blocking=True,
                context=Context(user_id=user.id),
            )
        assert "Mine" not in entry.options[CONF_PATTERNS]

        with pytest.raises(ServiceValidationError, match="No saved pattern"):
            await hass.services.async_call(
                DOMAIN,
                "set_string_pattern",
                {"address": ADDRESS, "pattern": "Missing"},
                blocking=True,
            )
        with pytest.raises(ServiceValidationError, match="unknown colour"):
            await hass.services.async_call(
                DOMAIN,
                "set_string_pattern",
                {"address": ADDRESS, "colors": "red, sparkly"},
                blocking=True,
            )


# ---------------------------------------------------------------------------
# Options flow: the pattern editor
# ---------------------------------------------------------------------------

PATTERN_INPUT = {
    "name": "Deck",
    "colors": "red*5, white*5",
    "fill": "repeat",
    "motion": "forward",
    "speed": 40,
    "brightness": 90,
}


async def _open(hass, entry, step):
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.MENU
    return await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": step}
    )


async def test_options_flow_add_edit_delete(hass):
    entry = MockConfigEntry(domain=DOMAIN, data={"address": ADDRESS, "name": "Deck"})
    entry.add_to_hass(hass)

    result = await _open(hass, entry, "add_pattern")
    assert result["step_id"] == "pattern"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {**PATTERN_INPUT, "colors": "red, sparkly"}
    )
    assert result["errors"] == {"colors": "invalid_pattern"}
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {**PATTERN_INPUT, "name": "Xmas"}
    )
    assert result["errors"] == {"name": "name_is_builtin"}
    result = await hass.config_entries.options.async_configure(result["flow_id"], PATTERN_INPUT)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options[CONF_PATTERNS] == {
        "Deck": {
            "colors": "red*5, white*5",
            "fill": "repeat",
            "motion": "forward",
            "speed": 40,
            "brightness": 90,
        }
    }

    result = await _open(hass, entry, "edit_pattern")
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"name": "Deck"})
    assert result["step_id"] == "pattern"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {**PATTERN_INPUT, "name": "Deck 2", "motion": "still"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert list(entry.options[CONF_PATTERNS]) == ["Deck 2"]
    assert entry.options[CONF_PATTERNS]["Deck 2"]["motion"] == "still"

    result = await _open(hass, entry, "delete_pattern")
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"name": ["Deck 2"]}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options[CONF_PATTERNS] == {}


async def test_options_flow_enforces_name_length_and_pattern_limit(hass):
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"address": ADDRESS, "name": "Deck"},
        options={
            CONF_PATTERNS: {
                f"P{i}": {k: v for k, v in PATTERN_INPUT.items() if k != "name"}
                for i in range(MAX_SAVED_PATTERNS - 1)
            }
        },
    )
    entry.add_to_hass(hass)

    result = await _open(hass, entry, "add_pattern")
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {**PATTERN_INPUT, "name": "x" * (MAX_NAME_LENGTH + 1)}
    )
    assert result["errors"] == {"name": "name_too_long"}
    result = await hass.config_entries.options.async_configure(result["flow_id"], PATTERN_INPUT)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert len(entry.options[CONF_PATTERNS]) == MAX_SAVED_PATTERNS

    result = await _open(hass, entry, "add_pattern")
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {**PATTERN_INPUT, "name": "One more"}
    )
    assert result["errors"] == {"base": "too_many_patterns"}

    # Editing an existing pattern at the limit still works.
    result = await _open(hass, entry, "edit_pattern")
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"name": "Deck"})
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {**PATTERN_INPUT, "motion": "still"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options[CONF_PATTERNS]["Deck"]["motion"] == "still"
