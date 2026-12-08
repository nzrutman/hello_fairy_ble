"""Allowlisted diagnostics without addresses, names, artwork or new BLE queries.

Generated with aurora@aurora-smart-home (ha-integration-dev skill)
https://github.com/tonylofgren/aurora-smart-home
"""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .studio import VERSION


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: ConfigEntry) -> dict:
    """Report only existing capability/status metadata; never connect to a curtain."""
    runtime = getattr(entry, "runtime_data", None)
    result = {"integration_version": VERSION, "loaded": runtime is not None}
    if entry.data.get("entry_type") == "group":
        return {**result, "entry_type": "group", "member_count": len(entry.data.get("members", []))}
    if runtime is None:
        return result
    coordinator = runtime.coordinator
    snapshot = coordinator.studio_snapshot
    info = snapshot.get("device_info") or {}
    reported = snapshot.get("reported") or {}
    result["device_profile"] = {
        key: info.get(key)
        for key in ("firmware", "model", "led_count", "columns", "rows", "diy_type")
    }
    result["reported"] = {
        key: reported.get(key) for key in ("power", "mode", "scene", "brightness_percent")
    }
    result["diy_supported"] = bool(snapshot.get("diy_supported"))
    result["pixel_readback"] = False
    controls = getattr(coordinator, "curtain_controls", None)
    if controls is not None:
        result["requested_curtain_controls"] = {
            "flip_requested": bool(controls.get("flip"))
            if controls.get("flip") is not None
            else None,
            "remote_requested": bool(controls.get("remote"))
            if controls.get("remote") is not None
            else None,
            "picture": controls.get("picture"),
            "native_text_code_units": (controls.get("native_text") or {}).get("code_units"),
            "native_text_confirmed": False,
            "group_role": (controls.get("group") or {}).get("role"),
        }
    upload = snapshot.get("last_upload") or {}
    result["last_upload_kind"] = upload.get("kind")
    static_upload = getattr(getattr(coordinator, "_api", None), "_last_static_upload", None)
    if static_upload is not None:
        result["last_static_upload"] = static_upload
    api = getattr(coordinator, "_api", None)
    client = getattr(api, "_client", None)
    result["transport"] = {
        "client_type": type(client).__name__ if client is not None else None,
        "capacity_verified_on_current_client": bool(
            client is not None and getattr(api, "_verified_diy_client", None) is client
        ),
        "idle_disconnect_seconds": getattr(api, "idle_disconnect_seconds", 0),
        "note": "Cached metadata only; no new BLE query or physical confirmation",
    }
    return result
