"""String-light editor backend for Hello Fairy Studio: saved patterns, LED by LED.

Patterns are the same named patterns kept in each entry's options (Configure) and shown
as light effects. Sending to the lights goes through `hello_fairy_ble.set_string_pattern`
from the browser, so these commands only read and write the saved patterns.
"""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback

from .const import CONF_PATTERNS, DOMAIN, EFFECT_PRESETS
from .string_protocol import (
    MAX_NAME_LENGTH,
    MAX_SAVED_PATTERNS,
    MOTIONS,
    StringPattern,
    is_string_profile,
    pixels_to_colors_text,
    validate_pixel,
)

# The editor shows every LED; 500 keeps the saved text under the pattern text limit.
MAX_EDITOR_LEDS = 500

_PERCENT = vol.All(vol.Coerce(int), vol.Range(min=0, max=100))


@callback
def async_setup_string_studio(hass: HomeAssistant) -> None:
    websocket_api.async_register_command(hass, websocket_string_patterns)
    websocket_api.async_register_command(hass, websocket_string_save)
    websocket_api.async_register_command(hass, websocket_string_delete)


def _loaded_entries(hass: HomeAssistant) -> list[ConfigEntry]:
    return [
        e
        for e in hass.config_entries.async_entries(DOMAIN)
        if getattr(e, "runtime_data", None) is not None
    ]


def _entry_for_address(hass: HomeAssistant, address: str) -> ConfigEntry:
    wanted = address.strip().upper()
    for entry in _loaded_entries(hass):
        if entry.runtime_data.coordinator.device_address.strip().upper() == wanted:
            return entry
    raise ValueError("This light is not configured or loaded")


def device_profile(coordinator: Any) -> dict | None:
    """The profile read on this connection, else the one remembered from an earlier read."""
    return (coordinator.studio_snapshot or {}).get("device_info") or getattr(
        coordinator, "stored_profile", None
    )


def reported_led_count(coordinator: Any) -> int | None:
    """LED count of a string light, as the light reported it (None for other devices)."""
    info = device_profile(coordinator)
    if is_string_profile(info):
        return info["led_count"]
    return None


def device_kind(coordinator: Any) -> str:
    """Which Studio editor a device uses: "string", "curtain", or "unknown" (never read)."""
    info = device_profile(coordinator)
    if not info:
        return "unknown"
    return "string" if is_string_profile(info) else "curtain"


def _patterns(entry: ConfigEntry) -> dict[str, dict]:
    return dict(entry.options.get(CONF_PATTERNS, {}))


def _store(hass: HomeAssistant, entry: ConfigEntry, patterns: dict[str, dict]) -> None:
    hass.config_entries.async_update_entry(
        entry, options={**entry.options, CONF_PATTERNS: patterns}
    )


def render_saved_patterns(patterns: dict[str, dict], led_count: int) -> list[dict]:
    """Saved patterns with their exact pixels for the editor (or why they can't be shown)."""
    result = []
    for name in sorted(patterns, key=str.casefold):
        data = patterns[name]
        item: dict[str, Any] = {"name": name}
        try:
            pattern = StringPattern.from_dict(data)
            item.update(pattern.as_dict())
            item["pixels"] = pattern.pixels(led_count)
        except (ValueError, KeyError, TypeError) as err:
            item["error"] = str(err) or "unreadable pattern"
        result.append(item)
    return result


def pattern_from_editor(pixels: list, motion: str, speed: int, brightness: int) -> StringPattern:
    """Exact per-LED editor pixels -> a stored pattern (run-length text, fill repeat)."""
    if not isinstance(pixels, list) or not 1 <= len(pixels) <= MAX_EDITOR_LEDS:
        raise ValueError(f"A pattern needs 1 to {MAX_EDITOR_LEDS} LEDs")
    for value in pixels:
        validate_pixel(value)
    if motion not in MOTIONS:
        raise ValueError(f"motion must be one of: {', '.join(MOTIONS)}")
    pattern = StringPattern(
        colors=pixels_to_colors_text(pixels),
        fill="repeat",
        motion=motion,
        speed=speed,
        brightness=brightness,
    )
    pattern.validate()
    return pattern


def _check_name(name: str) -> str:
    name = name.strip()
    if not name:
        raise ValueError("Give the pattern a name")
    if len(name) > MAX_NAME_LENGTH:
        raise ValueError(f"Pattern names are limited to {MAX_NAME_LENGTH} characters")
    if name in EFFECT_PRESETS:
        raise ValueError(f"{name!r} is a built-in effect name")
    return name


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/strings/patterns",
        vol.Required("address"): str,
        vol.Required("led_count"): vol.All(vol.Coerce(int), vol.Range(min=1, max=MAX_EDITOR_LEDS)),
    }
)
@websocket_api.require_admin
@callback
def websocket_string_patterns(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Saved patterns rendered to led_count pixels so the editor can load them."""
    try:
        entry = _entry_for_address(hass, msg["address"])
    except ValueError as err:
        connection.send_error(msg["id"], "not_found", str(err))
        return
    connection.send_result(
        msg["id"], {"patterns": render_saved_patterns(_patterns(entry), msg["led_count"])}
    )


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/strings/save_pattern",
        vol.Required("address"): str,
        vol.Required("name"): str,
        vol.Required("pixels"): list,
        vol.Required("motion"): str,
        vol.Required("speed"): _PERCENT,
        vol.Required("brightness"): _PERCENT,
        vol.Optional("overwrite", default=False): bool,
    }
)
@websocket_api.require_admin
@callback
def websocket_string_save(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Create or update one named pattern. Nothing is sent to the lights."""
    try:
        entry = _entry_for_address(hass, msg["address"])
        name = _check_name(msg["name"])
        pattern = pattern_from_editor(msg["pixels"], msg["motion"], msg["speed"], msg["brightness"])
        patterns = _patterns(entry)
        if name in patterns and not msg["overwrite"]:
            connection.send_error(msg["id"], "exists", f"A pattern named {name!r} already exists")
            return
        if name not in patterns and len(patterns) >= MAX_SAVED_PATTERNS:
            raise ValueError(f"At most {MAX_SAVED_PATTERNS} patterns can be saved")
    except ValueError as err:
        connection.send_error(msg["id"], "invalid", str(err))
        return
    patterns[name] = pattern.as_dict()
    _store(hass, entry, patterns)
    connection.send_result(
        msg["id"],
        {
            "name": name,
            "pattern": pattern.as_dict(),
            "patterns": sorted(patterns, key=str.casefold),
        },
    )


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/strings/delete_pattern",
        vol.Required("address"): str,
        vol.Required("name"): str,
    }
)
@websocket_api.require_admin
@callback
def websocket_string_delete(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Delete one named pattern. The lights keep showing whatever they show."""
    try:
        entry = _entry_for_address(hass, msg["address"])
    except ValueError as err:
        connection.send_error(msg["id"], "not_found", str(err))
        return
    patterns = _patterns(entry)
    if msg["name"] not in patterns:
        connection.send_error(msg["id"], "not_found", f"No saved pattern named {msg['name']!r}")
        return
    del patterns[msg["name"]]
    _store(hass, entry, patterns)
    connection.send_result(msg["id"], {"patterns": sorted(patterns, key=str.casefold)})
