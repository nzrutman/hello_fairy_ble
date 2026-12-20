"""Hello Fairy BLE integration with built-in Hello Fairy Studio v2.5.0.

Generated with aurora@aurora-smart-home (ha-integration-dev skill)
https://github.com/tonylofgren/aurora-smart-home
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from functools import wraps
from typing import Any

import homeassistant.helpers.config_validation as cv
import voluptuous as vol
from bleak import BleakError
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError, Unauthorized
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .animation_protocol import MAX_ANIMATION_FRAMES
from .const import (
    CONF_DEVICE_PROFILE,
    CONF_IDLE_DISCONNECT_SECONDS,
    CONF_PATTERNS,
    DEFAULT_IDLE_DISCONNECT_SECONDS,
    DOMAIN,
    EFFECT_PRESETS,
)
from .coordinator import HelloFairyCoordinator
from .curtain_protocol import static_colour
from .diy_controls import build_playback_commands
from .group_state import ensure_group_state, loaded_device_entries
from .orientation import transform_frame, validate_orientation
from .pixel_protocol import (
    MATRIX_HEIGHT,
    MATRIX_WIDTH,
    PIXEL_OFF,
    SUPPORTED_CURTAIN_DIMENSIONS,
    rgb_to_pixel_byte,
    split_virtual_frame,
    validate_color_byte,
)
from .string_protocol import (
    FILL_MODES,
    MAX_NAME_LENGTH,
    MAX_SAVED_PATTERNS,
    MOTIONS,
    StringPattern,
    is_string_profile,
)
from .studio import async_register_studio_panel, async_remove_studio_if_unused, async_setup_studio

_LOGGER = logging.getLogger(__name__)

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

PLATFORMS: list[Platform] = [
    Platform.LIGHT,
    Platform.NUMBER,
    Platform.BUTTON,
    Platform.SWITCH,
    Platform.SELECT,
    Platform.BINARY_SENSOR,
]

SERVICE_ENTER_DRAW_MODE = "enter_draw_mode"
SERVICE_CLEAR_MATRIX = "clear_matrix"
SERVICE_SET_PIXEL = "set_pixel"
SERVICE_SET_FRAME = "set_frame"
SERVICE_SET_VIRTUAL_FRAME = "set_virtual_frame"
SERVICE_TEST_PATTERN = "test_pattern"
SERVICE_REFRESH_STATUS = "refresh_status"
SERVICE_CURTAIN_CLOCK = "curtain_sync_clock"
SERVICE_CURTAIN_PICTURE = "curtain_set_builtin_picture"
SERVICE_CURTAIN_MUSIC = "curtain_set_music"
SERVICE_NATIVE_TEXT = "native_text"
SERVICE_STATIC_IMAGE = "static_image"
SERVICE_STATIC_GROUP_IMAGE = "static_group_image"
SERVICE_GROUP_POWER = "curtain_group_power"
SERVICE_GROUP_PICTURE = "curtain_group_picture"
SERVICE_GROUP_TIMER = "curtain_group_timer"
SERVICE_GROUP_MODE = "curtain_group_mode"
SERVICE_CURTAIN_GROUP = "curtain_configure_group"
SERVICE_CURTAIN_UNGROUP = "curtain_release_group"

ATTR_ADDRESS = "address"
ATTR_ADDRESSES = "addresses"
ATTR_X = "x"
ATTR_Y = "y"
ATTR_RGB = "rgb"
ATTR_COLOR_BYTE = "color_byte"
ATTR_PIXELS = "pixels"

ADDRESS_SCHEMA = vol.Schema({vol.Required(ATTR_ADDRESS): cv.string})
SET_PIXEL_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_ADDRESS): cv.string,
        vol.Required(ATTR_X): vol.All(vol.Coerce(int), vol.Range(min=0, max=29)),
        vol.Required(ATTR_Y): vol.All(vol.Coerce(int), vol.Range(min=0, max=29)),
        vol.Optional(ATTR_RGB): vol.All(cv.ensure_list, vol.Length(min=3, max=3)),
        vol.Optional(ATTR_COLOR_BYTE): vol.All(vol.Coerce(int), vol.Range(min=0, max=255)),
    }
)
SET_FRAME_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_ADDRESS): cv.string,
        vol.Required(ATTR_PIXELS): cv.ensure_list,
    }
)
SET_VIRTUAL_FRAME_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_ADDRESSES): vol.All(cv.ensure_list, vol.Length(min=1, max=8)),
        vol.Required(ATTR_PIXELS): cv.ensure_list,
    }
)
TWO_PICTURE_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_ADDRESS): cv.string,
        vol.Required("frames"): vol.All(
            cv.ensure_list, vol.Length(min=2, max=MAX_ANIMATION_FRAMES)
        ),
        vol.Required("experimental"): True,
    }
)
PLAYBACK_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_ADDRESS): cv.string,
        vol.Required("kind"): cv.string,
        vol.Required("movement"): cv.string,
        vol.Required("speed"): vol.All(vol.Coerce(int), vol.Range(min=0, max=100)),
        vol.Required("brightness"): vol.All(vol.Coerce(int), vol.Range(min=0, max=100)),
    }
)
TEST_PATTERN_SCHEMA = vol.Schema({vol.Required(ATTR_ADDRESS): cv.string})
CURTAIN_CLOCK_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_ADDRESS): cv.string,
        vol.Optional("epoch"): vol.All(vol.Coerce(int), vol.Range(min=0, max=0xFFFFFFFF)),
        vol.Optional("sign"): vol.In((0, 1)),
        vol.Optional("offset_minutes"): vol.All(vol.Coerce(int), vol.Range(min=0, max=1439)),
    }
)
CURTAIN_PICTURE_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_ADDRESS): cv.string,
        vol.Required("primary"): vol.All(vol.Coerce(int), vol.Range(min=0, max=255)),
        vol.Required("variant"): vol.All(vol.Coerce(int), vol.Range(min=0, max=255)),
        vol.Required("speed"): vol.All(vol.Coerce(int), vol.Range(min=0, max=100)),
        vol.Required("direction"): vol.All(vol.Coerce(int), vol.Range(min=0, max=100)),
        vol.Required("brightness"): vol.All(vol.Coerce(int), vol.Range(min=0, max=100)),
    }
)
CURTAIN_MUSIC_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_ADDRESS): cv.string,
        vol.Required("mode"): vol.All(vol.Coerce(int), vol.Range(min=1, max=4)),
        vol.Required("sensitivity"): vol.All(vol.Coerce(int), vol.Range(min=1, max=100)),
        vol.Required("brightness"): vol.All(vol.Coerce(int), vol.Range(min=1, max=100)),
        vol.Required("hue"): vol.All(vol.Coerce(int), vol.Range(min=0, max=360)),
        vol.Required("saturation"): vol.All(vol.Coerce(int), vol.Range(min=0, max=100)),
        vol.Required("auto_color"): cv.boolean,
    }
)
_RGB_TRIPLE = vol.All(cv.ensure_list, vol.Length(min=3, max=3), [vol.Coerce(int)])

GROUP_POWER_SCHEMA = vol.Schema(
    {
        vol.Required("addresses"): vol.All(cv.ensure_list, vol.Length(min=1, max=8)),
        vol.Required("state"): cv.boolean,
        vol.Optional("force", default=True): cv.boolean,
    }
)
GROUP_TIMER_SCHEMA = vol.Schema(
    {
        vol.Required("addresses"): vol.All(cv.ensure_list, vol.Length(min=1, max=8)),
        vol.Required("seconds"): vol.All(vol.Coerce(int), vol.Range(min=0, max=86400)),
    }
)

GROUP_MODE_SCHEMA = vol.Schema(
    {
        vol.Required("addresses"): vol.All(cv.ensure_list, vol.Length(min=1, max=8)),
        vol.Required("mode"): vol.In(("Color", "Picture", "Sound")),
        vol.Optional("primary", default=1): vol.All(vol.Coerce(int), vol.Range(min=0, max=255)),
        vol.Optional("variant", default=1): vol.All(vol.Coerce(int), vol.Range(min=0, max=255)),
        vol.Optional("speed", default=100): vol.All(vol.Coerce(int), vol.Range(min=0, max=100)),
        vol.Optional("direction", default=4): vol.All(vol.Coerce(int), vol.Range(min=0, max=100)),
        vol.Optional("brightness", default=100): vol.All(
            vol.Coerce(int), vol.Range(min=0, max=100)
        ),
        vol.Optional("hue", default=0): vol.All(vol.Coerce(int), vol.Range(min=0, max=360)),
        vol.Optional("saturation", default=0): vol.All(vol.Coerce(int), vol.Range(min=0, max=100)),
        vol.Optional("value", default=100): vol.All(vol.Coerce(int), vol.Range(min=0, max=100)),
        vol.Optional("music_mode", default=4): vol.All(vol.Coerce(int), vol.Range(min=1, max=4)),
        vol.Optional("music_sensitivity", default=50): vol.All(
            vol.Coerce(int), vol.Range(min=1, max=100)
        ),
        vol.Optional("auto_color", default=True): cv.boolean,
    }
)

GROUP_PICTURE_SCHEMA = vol.Schema(
    {
        vol.Required("addresses"): vol.All(cv.ensure_list, vol.Length(min=1, max=8)),
        vol.Required("primary"): vol.All(vol.Coerce(int), vol.Range(min=0, max=255)),
        vol.Required("variant"): vol.All(vol.Coerce(int), vol.Range(min=0, max=255)),
        vol.Required("speed"): vol.All(vol.Coerce(int), vol.Range(min=0, max=100)),
        vol.Required("direction"): vol.All(vol.Coerce(int), vol.Range(min=0, max=100)),
        vol.Required("brightness"): vol.All(vol.Coerce(int), vol.Range(min=0, max=100)),
    }
)

STATIC_IMAGE_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_ADDRESS): cv.string,
        vol.Exclusive("pixels", "image"): vol.All(
            cv.ensure_list, vol.Length(min=400, max=400), [vol.Coerce(int)]
        ),
        vol.Exclusive("rgb", "image"): vol.All(
            cv.ensure_list, vol.Length(min=400, max=400), [_RGB_TRIPLE]
        ),
        vol.Optional("orientation"): vol.Schema(dict),
    }
)
STATIC_GROUP_IMAGE_SCHEMA = vol.Schema(
    {
        vol.Required("addresses"): vol.All(cv.ensure_list, vol.Length(min=1, max=8)),
        vol.Exclusive("pixels", "image"): vol.All(
            cv.ensure_list, vol.Length(min=800, max=800), [vol.Coerce(int)]
        ),
        vol.Exclusive("rgb", "image"): vol.All(
            cv.ensure_list, vol.Length(min=800, max=800), [_RGB_TRIPLE]
        ),
        vol.Optional("orientations"): [vol.Schema(dict)],
    }
)

NATIVE_TEXT_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_ADDRESS): cv.string,
        vol.Required("text"): cv.string,
        vol.Required("colour"): vol.All(
            cv.ensure_list,
            vol.Length(min=3, max=3),
            [vol.All(vol.Coerce(int), vol.Range(min=0, max=255))],
        ),
    }
)
CURTAIN_GROUP_SCHEMA = vol.Schema(
    {
        vol.Required("addresses"): vol.All(cv.ensure_list, vol.Length(min=1, max=8)),
        vol.Optional("flag"): vol.In((0, 1)),
    }
)
SERVICE_SET_STRING_PATTERN = "set_string_pattern"
SET_STRING_PATTERN_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_ADDRESS): cv.string,
        vol.Exclusive("colors", "source"): vol.Any(cv.string, list),
        vol.Exclusive("pattern", "source"): cv.string,
        vol.Optional("fill"): vol.In(FILL_MODES),
        vol.Optional("motion"): vol.In(list(MOTIONS)),
        vol.Optional("speed"): vol.All(vol.Coerce(int), vol.Range(min=0, max=100)),
        vol.Optional("brightness"): vol.All(vol.Coerce(int), vol.Range(min=0, max=100)),
        # Stripped like Configure and the Studio, so " Xmas " can't dodge the built-in check.
        vol.Optional("save_as"): vol.All(
            cv.string,
            str.strip,
            vol.Length(min=1, msg="save_as needs a name"),
            vol.Length(max=MAX_NAME_LENGTH),
        ),
    }
)


@dataclass
class RuntimeData:
    """Class to hold Hello Fairy runtime data."""

    coordinator: HelloFairyCoordinator
    cancel_update_listener: Callable
    is_string: bool = False


@callback
def _remove_string_curtain_entities(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Remove obsolete curtain controls for a confirmed string."""
    registry = er.async_get(hass)
    controls = {
        Platform.BINARY_SENSOR: ("in_group",),
        Platform.NUMBER: (
            "picture_primary",
            "picture_variant",
            "picture_speed",
            "picture_direction",
            "music_sensitivity",
            "music_hue",
            "music_saturation",
            "timer",
        ),
        Platform.SELECT: ("operating_mode", "effect", "music_style"),
        Platform.SWITCH: ("flip", "remote", "music_auto_colour"),
    }
    for platform, keys in controls.items():
        for key in keys:
            entity_id = registry.async_get_entity_id(
                platform, DOMAIN, f"{entry.data['address']}_{key}"
            )
            if entity_id and registry.entities[entity_id].config_entry_id == entry.entry_id:
                registry.async_remove(entity_id)


def _normalize_address(address: str) -> str:
    return address.strip().upper()


def _coordinator_for_address(hass: HomeAssistant, address: str) -> HelloFairyCoordinator:
    wanted = _normalize_address(address)
    for entry in loaded_device_entries(hass):
        runtime = entry.runtime_data
        if isinstance(runtime, RuntimeData):
            coordinator = runtime.coordinator
            if _normalize_address(coordinator.device_address) == wanted:
                return coordinator
    raise ValueError(
        f"Hello Fairy device {address!r} is not configured. Add it in Settings > Devices & services first."
    )


def _static_pixels(data: dict, count: int) -> list[int]:
    """Convert bounded RGB triples or protocol colour bytes to one frame."""
    if "rgb" in data:
        return [static_colour(*triple) for triple in data["rgb"]]
    if "pixels" in data:
        pixels = list(data["pixels"])
        if len(pixels) != count:
            raise ValueError(f"expected {count} pixel values, got {len(pixels)}")
        return pixels
    raise ValueError("provide exactly one of pixels or rgb")


def _normalize_color(value: Any) -> int:
    """Convert service input to the controller's one-byte DIY color."""
    if isinstance(value, bool):
        raise ValueError("boolean is not a valid pixel color")

    if isinstance(value, int):
        return validate_color_byte(value)

    if isinstance(value, (list, tuple)) and len(value) == 3:
        if any(type(v) is not int or not 0 <= v <= 255 for v in value):
            raise ValueError("RGB channels must be integers 0..255")
        r, g, b = value
        return rgb_to_pixel_byte(r, g, b)

    if isinstance(value, str):
        text = value.strip().lower()
        named = {
            "off": PIXEL_OFF,
            "black": PIXEL_OFF,
            "white": 0xFF,
            "red": rgb_to_pixel_byte(255, 0, 0),
            "green": rgb_to_pixel_byte(0, 255, 0),
            "blue": rgb_to_pixel_byte(0, 0, 255),
            "yellow": rgb_to_pixel_byte(255, 255, 0),
            "orange": rgb_to_pixel_byte(255, 128, 0),
            "purple": rgb_to_pixel_byte(128, 0, 255),
            "pink": rgb_to_pixel_byte(255, 0, 128),
        }
        if text in named:
            return named[text]

        if text.startswith("#"):
            text = text[1:]
        if len(text) == 6:
            try:
                r = int(text[0:2], 16)
                g = int(text[2:4], 16)
                b = int(text[4:6], 16)
            except ValueError as err:
                raise ValueError(f"invalid hex RGB color: {value!r}") from err
            return rgb_to_pixel_byte(r, g, b)

    raise ValueError(
        "pixel colors must be a supported device byte (0..180, 254, 255), [r,g,b], #RRGGBB, or a basic color name"
    )


def _coordinator_dimensions(coordinator: HelloFairyCoordinator) -> tuple[int, int]:
    dims = getattr(coordinator, "curtain_dimensions", None)
    if isinstance(dims, tuple) and dims in SUPPORTED_CURTAIN_DIMENSIONS:
        return dims
    return (MATRIX_WIDTH, MATRIX_HEIGHT)


def _normalize_frame(values: list[Any], expected: int) -> list[int]:
    if not isinstance(values, (list, tuple)):
        raise ValueError("pixels must be a list of colors")
    if len(values) != expected:
        raise ValueError(f"expected {expected} pixels, got {len(values)}")
    return [_normalize_color(value) for value in values]


def _service_handler(handler):
    """Turn expected validation/transport errors into normal HA action errors."""

    @wraps(handler)
    async def wrapped(call):
        try:
            return await handler(call)
        except ValueError as err:
            raise ServiceValidationError(str(err)) from err
        except (ConnectionError, TimeoutError, RuntimeError, BleakError) as err:
            raise HomeAssistantError(str(err)) from err

    return wrapped


async def _stop_playlist(hass: HomeAssistant) -> None:
    """Prevent background playback from overwriting a deliberate Studio action."""
    if hass.services.has_service(DOMAIN, "stop_playlist"):
        await hass.services.async_call(DOMAIN, "stop_playlist", {}, blocking=True)


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    """Set up domain-level DIY services."""

    @_service_handler
    async def handle_enter_draw_mode(call: ServiceCall) -> None:
        coordinator = _coordinator_for_address(hass, call.data[ATTR_ADDRESS])
        await _stop_playlist(hass)
        await coordinator.enter_draw_mode()

    @_service_handler
    async def handle_clear_matrix(call: ServiceCall) -> None:
        coordinator = _coordinator_for_address(hass, call.data[ATTR_ADDRESS])
        await _stop_playlist(hass)
        await coordinator.clear_pixels()

    @_service_handler
    async def handle_set_pixel(call: ServiceCall) -> None:
        coordinator = _coordinator_for_address(hass, call.data[ATTR_ADDRESS])
        has_rgb = ATTR_RGB in call.data
        has_byte = ATTR_COLOR_BYTE in call.data
        if has_rgb == has_byte:
            raise ValueError("provide exactly one of rgb or color_byte")

        if has_rgb:
            rgb = call.data[ATTR_RGB]
            color = _normalize_color(rgb)
        else:
            color = validate_color_byte(call.data[ATTR_COLOR_BYTE])

        await _stop_playlist(hass)
        await coordinator.set_pixel(call.data[ATTR_X], call.data[ATTR_Y], color)

    @_service_handler
    async def handle_set_frame(call: ServiceCall) -> None:
        coordinator = _coordinator_for_address(hass, call.data[ATTR_ADDRESS])
        width, height = _coordinator_dimensions(coordinator)
        pixels = _normalize_frame(call.data[ATTR_PIXELS], width * height)
        await _stop_playlist(hass)
        await coordinator.set_frame(pixels)

    @_service_handler
    async def handle_two_picture_animation(call: ServiceCall) -> None:
        if call.data.get("experimental") is not True:
            raise ValueError("experimental must be true for capture-derived playback")
        values = call.data["frames"]
        if not isinstance(values, list) or not 2 <= len(values) <= MAX_ANIMATION_FRAMES:
            raise ValueError("Animations require two to eight complete pictures")
        coordinator = _coordinator_for_address(hass, call.data[ATTR_ADDRESS])
        width, height = _coordinator_dimensions(coordinator)
        frames = [_normalize_frame(frame, width * height) for frame in values]
        await _stop_playlist(hass)
        await coordinator.set_two_picture_animation(frames)

    @_service_handler
    async def handle_diy_playback(call: ServiceCall) -> None:
        data = call.data
        build_playback_commands(data["kind"], data["movement"], data["speed"], data["brightness"])
        coordinator = _coordinator_for_address(hass, data[ATTR_ADDRESS])
        await _stop_playlist(hass)
        await coordinator.set_diy_playback(
            data["kind"], data["movement"], data["speed"], data["brightness"]
        )

    @_service_handler
    async def handle_set_virtual_frame(call: ServiceCall) -> None:
        addresses = [_normalize_address(a) for a in call.data[ATTR_ADDRESSES]]
        if len(set(addresses)) != len(addresses):
            raise ValueError("addresses must be unique and ordered left-to-right")

        coordinators = [_coordinator_for_address(hass, a) for a in addresses]
        dims = {_coordinator_dimensions(c) for c in coordinators}
        if len(dims) != 1:
            raise ValueError("all curtains in a virtual frame must have the same dimensions")
        tile_w, tile_h = next(iter(dims))
        virtual_pixel_count = tile_w * tile_h * len(coordinators)
        pixels = _normalize_frame(call.data[ATTR_PIXELS], virtual_pixel_count)
        frames = split_virtual_frame(
            pixels, len(coordinators), tile_width=tile_w, tile_height=tile_h
        )

        await _stop_playlist(hass)
        for coordinator, frame in zip(coordinators, frames, strict=True):
            await coordinator.set_frame(frame)

    @_service_handler
    async def handle_test_pattern(call: ServiceCall) -> None:
        coordinator = _coordinator_for_address(hass, call.data[ATTR_ADDRESS])
        width, height = _coordinator_dimensions(coordinator)
        pixels = [PIXEL_OFF] * (width * height)

        # Border plus four distinctive corner colors. This is intentionally
        # simple and makes orientation/mirroring obvious on the physical curtain.
        for y in range(height):
            for x in range(width):
                if x in (0, width - 1) or y in (0, height - 1):
                    pixels[y * width + x] = 0xFF

        pixels[0] = rgb_to_pixel_byte(255, 0, 0)  # top-left red
        pixels[width - 1] = rgb_to_pixel_byte(0, 255, 0)  # top-right green
        pixels[(height - 1) * width] = rgb_to_pixel_byte(0, 0, 255)  # bottom-left blue
        pixels[-1] = 0xFF  # bottom-right white
        await _stop_playlist(hass)
        await coordinator.set_frame(pixels)

    @_service_handler
    async def handle_set_string_pattern(call: ServiceCall) -> None:
        coordinator = _coordinator_for_address(hass, call.data[ATTR_ADDRESS])
        overrides = {
            key: call.data[key]
            for key in ("fill", "motion", "speed", "brightness")
            if key in call.data
        }
        name = call.data.get("pattern")
        if name is not None:
            if "save_as" in call.data:
                raise ValueError("save_as needs colors, not a saved pattern")
            if name not in coordinator.saved_patterns:
                raise ValueError(f"No saved pattern named {name!r}")
            base = dict(coordinator.saved_patterns[name])
        elif "colors" in call.data:
            base = {"colors": call.data["colors"]}
            name = call.data.get("save_as")
            if name is not None:
                # Saving changes the config entry: same rights and checks as Configure.
                if call.context.user_id is not None:
                    user = await hass.auth.async_get_user(call.context.user_id)
                    if user is None or not user.is_admin:
                        raise Unauthorized(context=call.context)
                if name in EFFECT_PRESETS:
                    raise ValueError(f"{name!r} is a built-in effect name")
                saved = coordinator.saved_patterns
                if name not in saved and len(saved) >= MAX_SAVED_PATTERNS:
                    raise ValueError(f"at most {MAX_SAVED_PATTERNS} patterns can be saved")
        else:
            raise ValueError("Give either colors or the name of a saved pattern")
        base.update(overrides)
        pattern = StringPattern.from_dict(base)
        pattern.validate()
        await _stop_playlist(hass)
        await coordinator.set_string_pattern(pattern, name=name)
        if "save_as" in call.data:
            entry = coordinator.config_entry
            patterns = dict(entry.options.get(CONF_PATTERNS, {}))
            patterns[call.data["save_as"]] = pattern.as_dict()
            hass.config_entries.async_update_entry(
                entry, options={**entry.options, CONF_PATTERNS: patterns}
            )

    @_service_handler
    async def handle_refresh_status(call: ServiceCall) -> None:
        coordinator = _coordinator_for_address(hass, call.data[ATTR_ADDRESS])
        await coordinator.request_status()

    @_service_handler
    async def handle_curtain_clock(call: ServiceCall) -> None:
        coordinator = _coordinator_for_address(hass, call.data[ATTR_ADDRESS])
        epoch = call.data.get("epoch")
        if epoch is None:
            epoch = int(dt_util.utcnow().timestamp())
        await coordinator.sync_curtain_clock(
            epoch,
            sign=call.data.get("sign", 0),
            offset_minutes=call.data.get("offset_minutes", 0),
        )

    @_service_handler
    async def handle_curtain_picture(call: ServiceCall) -> None:
        coordinator = _coordinator_for_address(hass, call.data[ATTR_ADDRESS])
        await coordinator.set_builtin_picture(
            call.data["primary"],
            call.data["variant"],
            call.data["speed"],
            call.data["direction"],
            call.data["brightness"],
        )

    @_service_handler
    async def handle_curtain_music(call: ServiceCall) -> None:
        coordinator = _coordinator_for_address(hass, call.data[ATTR_ADDRESS])
        await coordinator.set_curtain_music(
            call.data["mode"],
            call.data["sensitivity"],
            call.data["brightness"],
            call.data["hue"],
            call.data["saturation"],
            call.data["auto_color"],
        )

    @_service_handler
    async def handle_native_text(call: ServiceCall) -> None:
        coordinator = _coordinator_for_address(hass, call.data[ATTR_ADDRESS])
        await coordinator.set_native_text(call.data["text"], tuple(call.data["colour"]))

    @_service_handler
    async def handle_static_image(call: ServiceCall) -> None:
        coordinator = _coordinator_for_address(hass, call.data[ATTR_ADDRESS])
        frame = _static_pixels(call.data, 400)
        orientation = validate_orientation(call.data.get("orientation"))
        await coordinator.upload_static_frame(transform_frame(frame, orientation))

    @_service_handler
    async def handle_static_group_image(call: ServiceCall) -> None:
        addresses = [address.strip().upper() for address in call.data["addresses"]]
        if len(set(addresses)) != len(addresses):
            raise ServiceValidationError("Group members must be distinct devices")
        if len(addresses) != 2:
            raise ValueError("the captured group canvas supports exactly two curtains")
        # 40x20 row-major canvas: schema enforces exactly 800 colour values.
        canvas = _static_pixels(call.data, 800)
        frames = split_virtual_frame(canvas, 2)
        orientations = call.data.get("orientations", [{} for _ in addresses])
        if len(orientations) != len(addresses):
            raise ValueError("orientations must match the address count")
        completed: list[str] = []
        for role, (address, tile) in enumerate(zip(addresses, frames)):
            coordinator = _coordinator_for_address(hass, address)
            corrected = transform_frame(tile, validate_orientation(orientations[role]))
            try:
                await coordinator.upload_static_frame(corrected)
            except Exception as err:
                raise ServiceValidationError(
                    f"Static group upload partially completed; sent to {completed}; "
                    f"failed at {address}: {err}"
                ) from err
            completed.append(address)

    @_service_handler
    async def handle_group_mode(call: ServiceCall) -> None:
        completed: list[str] = []
        mode = call.data["mode"]
        for address in call.data["addresses"]:
            coordinator = _coordinator_for_address(hass, address)
            try:
                if mode == "Color":
                    await coordinator.set_color_hsv(
                        call.data["hue"], call.data["saturation"], call.data["value"]
                    )
                elif mode == "Picture":
                    await coordinator.set_builtin_picture(
                        call.data["primary"],
                        call.data["variant"],
                        call.data["speed"],
                        call.data["direction"],
                        call.data["brightness"],
                    )
                else:
                    await coordinator.set_curtain_music(
                        call.data["music_mode"],
                        call.data["music_sensitivity"],
                        call.data["brightness"],
                        call.data["hue"],
                        call.data["saturation"],
                        call.data["auto_color"],
                    )
            except Exception as err:
                raise ServiceValidationError(
                    f"Group mode partially applied; completed {completed}; "
                    f"failed at {address}: {err}"
                ) from err
            completed.append(address)

    @_service_handler
    async def handle_group_timer(call: ServiceCall) -> None:
        completed: list[str] = []
        for address in call.data["addresses"]:
            coordinator = _coordinator_for_address(hass, address)
            try:
                await coordinator.set_native(
                    "countdown", {"seconds": call.data["seconds"], "power": True}
                )
            except Exception as err:
                raise ServiceValidationError(
                    f"Group timer partially applied; completed {completed}; "
                    f"failed at {address}: {err}"
                ) from err
            completed.append(address)

    @_service_handler
    async def handle_group_power(call: ServiceCall) -> None:
        completed: list[str] = []
        for address in call.data["addresses"]:
            coordinator = _coordinator_for_address(hass, address)
            try:
                await coordinator.set_power(call.data["state"], force=call.data.get("force", True))
                if call.data["state"]:
                    request_status = getattr(coordinator, "request_status", None)
                    if callable(request_status):
                        try:
                            await request_status()
                        except (TimeoutError, ConnectionError, RuntimeError) as err:
                            _LOGGER.debug(
                                "Status refresh after group power-on failed on %s: %s",
                                address,
                                err,
                            )
            except Exception as err:
                raise ServiceValidationError(
                    f"Group power partially applied; completed {completed}; "
                    f"failed at {address}: {err}"
                ) from err
            completed.append(address)

    @_service_handler
    async def handle_group_picture(call: ServiceCall) -> None:
        completed: list[str] = []
        fields = (
            "primary",
            "variant",
            "speed",
            "direction",
            "brightness",
        )
        for address in call.data["addresses"]:
            coordinator = _coordinator_for_address(hass, address)
            try:
                await coordinator.set_builtin_picture(*(call.data[key] for key in fields))
            except Exception as err:
                raise ServiceValidationError(
                    f"Group picture partially applied; completed {completed}; "
                    f"failed at {address}: {err}"
                ) from err
            completed.append(address)

    @_service_handler
    async def handle_curtain_group(call: ServiceCall) -> None:
        addresses = [address.strip().upper() for address in call.data["addresses"]]
        if len(set(addresses)) != len(addresses):
            raise ServiceValidationError("Group members must be distinct devices")
        coordinators = [_coordinator_for_address(hass, address) for address in addresses]
        flag = call.data.get("flag", 1)
        # Stable input order defines roles; members are configured sequentially
        # so the shared proxy connection slots are never over-subscribed.
        completed: list[str] = []
        for role, member in enumerate(coordinators):
            try:
                await member.configure_native_group(role, len(coordinators), flag)
            except Exception as err:
                raise ServiceValidationError(
                    f"Native group partially configured; completed {completed}; "
                    f"failed at {addresses[role]}: {err}"
                ) from err
            completed.append(addresses[role])
        for member in coordinators:
            entry = getattr(member, "config_entry", None)
            if entry is not None:
                hass.config_entries.async_update_entry(
                    entry,
                    options={**entry.options, "group_members": addresses},
                )

    @_service_handler
    async def handle_curtain_ungroup(call: ServiceCall) -> None:
        addresses = [address.strip().upper() for address in call.data["addresses"]]
        completed: list[str] = []
        for address in addresses:
            coordinator = _coordinator_for_address(hass, address)
            try:
                await coordinator.release_native_group()
            except Exception as err:
                raise ServiceValidationError(
                    f"Native group partially released; completed {completed}; "
                    f"failed at {address}: {err}"
                ) from err
            completed.append(address)
            entry = getattr(coordinator, "config_entry", None)
            if entry is not None and entry.options.get("group_members"):
                hass.config_entries.async_update_entry(
                    entry,
                    options={**entry.options, "group_members": []},
                )

    hass.services.async_register(
        DOMAIN, SERVICE_CURTAIN_CLOCK, handle_curtain_clock, schema=CURTAIN_CLOCK_SCHEMA
    )
    hass.services.async_register(
        DOMAIN, SERVICE_CURTAIN_PICTURE, handle_curtain_picture, schema=CURTAIN_PICTURE_SCHEMA
    )
    hass.services.async_register(
        DOMAIN, SERVICE_CURTAIN_MUSIC, handle_curtain_music, schema=CURTAIN_MUSIC_SCHEMA
    )
    hass.services.async_register(
        DOMAIN, SERVICE_NATIVE_TEXT, handle_native_text, schema=NATIVE_TEXT_SCHEMA
    )
    hass.services.async_register(
        DOMAIN, SERVICE_GROUP_MODE, handle_group_mode, schema=GROUP_MODE_SCHEMA
    )
    hass.services.async_register(
        DOMAIN, SERVICE_GROUP_TIMER, handle_group_timer, schema=GROUP_TIMER_SCHEMA
    )
    hass.services.async_register(
        DOMAIN, SERVICE_GROUP_POWER, handle_group_power, schema=GROUP_POWER_SCHEMA
    )
    hass.services.async_register(
        DOMAIN, SERVICE_GROUP_PICTURE, handle_group_picture, schema=GROUP_PICTURE_SCHEMA
    )
    hass.services.async_register(
        DOMAIN, SERVICE_STATIC_IMAGE, handle_static_image, schema=STATIC_IMAGE_SCHEMA
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_STATIC_GROUP_IMAGE,
        handle_static_group_image,
        schema=STATIC_GROUP_IMAGE_SCHEMA,
    )
    hass.services.async_register(
        DOMAIN, SERVICE_CURTAIN_GROUP, handle_curtain_group, schema=CURTAIN_GROUP_SCHEMA
    )
    hass.services.async_register(
        DOMAIN, SERVICE_CURTAIN_UNGROUP, handle_curtain_ungroup, schema=CURTAIN_GROUP_SCHEMA
    )

    hass.services.async_register(
        DOMAIN, SERVICE_ENTER_DRAW_MODE, handle_enter_draw_mode, schema=ADDRESS_SCHEMA
    )
    hass.services.async_register(
        DOMAIN, SERVICE_CLEAR_MATRIX, handle_clear_matrix, schema=ADDRESS_SCHEMA
    )
    hass.services.async_register(
        DOMAIN, SERVICE_SET_PIXEL, handle_set_pixel, schema=SET_PIXEL_SCHEMA
    )
    hass.services.async_register(
        DOMAIN, SERVICE_SET_FRAME, handle_set_frame, schema=SET_FRAME_SCHEMA
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_SET_VIRTUAL_FRAME,
        handle_set_virtual_frame,
        schema=SET_VIRTUAL_FRAME_SCHEMA,
    )
    hass.services.async_register(
        DOMAIN, SERVICE_TEST_PATTERN, handle_test_pattern, schema=TEST_PATTERN_SCHEMA
    )
    hass.services.async_register(
        DOMAIN, SERVICE_REFRESH_STATUS, handle_refresh_status, schema=ADDRESS_SCHEMA
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_SET_STRING_PATTERN,
        handle_set_string_pattern,
        schema=SET_STRING_PATTERN_SCHEMA,
    )

    hass.services.async_register(
        DOMAIN,
        "set_two_picture_animation",
        handle_two_picture_animation,
        schema=TWO_PICTURE_SCHEMA,
    )

    hass.services.async_register(
        DOMAIN, "set_diy_playback", handle_diy_playback, schema=PLAYBACK_SCHEMA
    )

    await async_setup_studio(hass)
    return True


class _GroupRuntimeCoordinator:
    """Minimal runtime object for a virtual group entry."""

    async def async_shutdown(self) -> None:
        return None


async def _apply_native_group_intent(hass: HomeAssistant, addresses: list[str]) -> None:
    """Apply the persisted native group intent after identity checks."""
    completed: list[str] = []
    for role, address in enumerate(addresses):
        try:
            coordinator = _coordinator_for_address(hass, address)
            await coordinator.configure_native_group(role, len(addresses), 1)
        except Exception as err:
            _LOGGER.warning(
                "Native group intent partially applied on %s after %s: %s",
                address,
                completed,
                err,
            )
            return
        completed.append(address)


async def async_setup_entry(hass: HomeAssistant, config_entry: ConfigEntry) -> bool:
    """Set up Hello Fairy integration from a config entry."""
    cancel_update_listener = config_entry.add_update_listener(_async_update_listener)
    is_group = config_entry.data.get("entry_type") == "group"

    if is_group:
        ensure_group_state(hass, config_entry.entry_id)
        config_entry.runtime_data = RuntimeData(_GroupRuntimeCoordinator(), cancel_update_listener)
        hass.async_create_task(
            _apply_native_group_intent(hass, list(config_entry.data.get("members", [])))
        )
    else:
        coordinator = HelloFairyCoordinator(hass, config_entry)
        await coordinator.async_config_entry_first_refresh()
        is_string = is_string_profile(config_entry.data.get(CONF_DEVICE_PROFILE))
        config_entry.runtime_data = RuntimeData(coordinator, cancel_update_listener, is_string)
        if is_string:
            _remove_string_curtain_entities(hass, config_entry)

        members = [
            str(member).strip().upper() for member in config_entry.options.get("group_members", [])
        ]
        if config_entry.data.get("address", "").upper() in members and hasattr(
            coordinator, "async_maybe_reapply_group"
        ):
            hass.async_create_task(coordinator.async_maybe_reapply_group())

    try:
        await hass.config_entries.async_forward_entry_setups(config_entry, PLATFORMS)
    except BaseException:
        cancel_update_listener()
        config_entry.runtime_data = None
        if not is_group:
            await coordinator.async_shutdown()
        raise
    try:
        await async_register_studio_panel(hass)
    except Exception:
        _LOGGER.exception(
            "Curtain Studio could not register; standard light controls remain available"
        )
    _LOGGER.info("Hello Fairy integration 2.5.0 loaded; native curtain animation playback enabled")
    return True


async def _async_update_listener(hass: HomeAssistant, config_entry: ConfigEntry):
    if config_entry.data.get("entry_type") == "group":
        await hass.config_entries.async_reload(config_entry.entry_id)
        return
    # Saved string patterns only change the effect list: refresh it without
    # dropping the BLE connection. Connection options need a reload.
    runtime = getattr(config_entry, "runtime_data", None)
    if isinstance(runtime, RuntimeData) and runtime.is_string != is_string_profile(
        config_entry.data.get(CONF_DEVICE_PROFILE)
    ):
        await hass.config_entries.async_reload(config_entry.entry_id)
        return
    if isinstance(runtime, RuntimeData) and (
        runtime.coordinator.idle_disconnect_seconds
        == config_entry.options.get(CONF_IDLE_DISCONNECT_SECONDS, DEFAULT_IDLE_DISCONNECT_SECONDS)
    ):
        runtime.coordinator.async_set_updated_data(await runtime.coordinator._async_update_data())
        return
    await hass.config_entries.async_reload(config_entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, config_entry: ConfigEntry) -> bool:
    """Unload entities, release BLE connection, and remove the last panel."""
    if not await hass.config_entries.async_unload_platforms(config_entry, PLATFORMS):
        return False
    await _stop_playlist(hass)
    runtime = config_entry.runtime_data
    runtime.cancel_update_listener()
    try:
        await runtime.coordinator.async_shutdown()
    finally:
        config_entry.runtime_data = None
        async_remove_studio_if_unused(hass)
    return True
