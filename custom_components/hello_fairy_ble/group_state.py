"""Shared last-requested state for virtual group devices."""

from __future__ import annotations

from collections.abc import Iterator

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import DOMAIN

GROUP_MODES = ("Picture", "Color", "Sound")

GROUP_STATE_KEY = f"{DOMAIN}_group_state"


def loaded_device_entries(hass: HomeAssistant) -> Iterator[ConfigEntry]:
    """Iterate loaded physical devices that can receive an address-based action."""
    return (
        entry
        for entry in hass.config_entries.async_entries(DOMAIN)
        if entry.data.get("entry_type") != "group"
        and getattr(entry, "runtime_data", None) is not None
    )


def group_parent(hass: HomeAssistant | None, address: str) -> str | None:
    """Return the device-registry id of the virtual group parent."""
    if hass is None:
        return None
    from homeassistant.helpers import device_registry as dr

    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.data.get("entry_type") == "group" and address in entry.data.get("members", []):
            device = dr.async_get(hass).async_get_device(identifiers={(DOMAIN, entry.unique_id)})
            return device.id if device else None
    return None


def set_mode(hass: HomeAssistant, entry_id: str, mode: str) -> None:
    """Record the operating mode implied by the setting just changed."""
    ensure_group_state(hass, entry_id)["mode"] = mode


def ensure_group_state(hass: HomeAssistant, entry_id: str) -> dict:
    """Return the mutable last-requested state for one virtual group."""
    states = hass.data.setdefault(GROUP_STATE_KEY, {})
    return states.setdefault(
        entry_id,
        {
            "power": False,
            "primary": 1,
            "variant": 1,
            "speed": 100,
            "direction": 4,
            "brightness": 100,
            "mode": "Picture",
            "hue": 0,
            "saturation": 0,
            "value": 100,
            "auto_color": True,
            "music_style": 4,
            "music_sensitivity": 50,
            "music_brightness": 100,
            "music_hue": 0,
            "music_saturation": 100,
            "confirmed": False,
        },
    )
