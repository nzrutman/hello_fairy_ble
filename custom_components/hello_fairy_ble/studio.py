"""Integration-owned Hello Fairy Studio panel and device discovery.

One admin sidebar panel edits every device type: the device picker chooses the
curtain editor or the string-light editor.

Generated with aurora@aurora-smart-home (ha-integration-dev skill)
https://github.com/tonylofgren/aurora-smart-home
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import voluptuous as vol
from homeassistant.components import frontend, panel_custom, websocket_api
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr

from .const import DOMAIN
from .group_state import loaded_device_entries
from .library import async_setup_library
from .native_service import async_setup_native
from .pixel_protocol import MATRIX_HEIGHT, MATRIX_WIDTH, SUPPORTED_CURTAIN_DIMENSIONS
from .string_studio import async_setup_string_studio, device_kind, reported_led_count

VERSION = "2.4.0"
PANEL_PATH = "hello-fairy-studio"
# Hidden alias that opens the same panel with a string light selected (the 2.1.x fork
# registered a separate String Studio panel here).
STRINGS_ALIAS_PATH = "hello-fairy-strings"
PANEL_COMPONENT = "hello-fairy-studio-panel"
STATIC_PATH = "/hello_fairy_ble_static"


async def async_setup_studio(hass: HomeAssistant) -> None:
    """Register bundled JS and the authenticated discovery command once per boot."""
    await hass.http.async_register_static_paths(
        [StaticPathConfig(STATIC_PATH, str(Path(__file__).parent / "frontend"), False)]
    )
    await async_setup_library(hass)
    await async_setup_native(hass)
    websocket_api.async_register_command(hass, websocket_studio_devices)
    websocket_api.async_register_command(hass, websocket_studio_read_status)
    async_setup_string_studio(hass)


async def async_register_studio_panel(hass: HomeAssistant) -> None:
    """Register the one Studio panel (and its hidden alias) regardless of device count."""
    if not frontend.async_panel_exists(hass, PANEL_PATH):
        await panel_custom.async_register_panel(
            hass,
            frontend_url_path=PANEL_PATH,
            webcomponent_name=PANEL_COMPONENT,
            sidebar_title="Hello Fairy Studio",
            sidebar_icon="mdi:string-lights",
            module_url=f"{STATIC_PATH}/panel.js?v={VERSION}",
            embed_iframe=False,
            require_admin=True,
            config={"version": VERSION},
        )
    if not frontend.async_panel_exists(hass, STRINGS_ALIAS_PATH):
        # No sidebar_title: not shown in the sidebar, only reachable by URL.
        await panel_custom.async_register_panel(
            hass,
            frontend_url_path=STRINGS_ALIAS_PATH,
            webcomponent_name=PANEL_COMPONENT,
            module_url=f"{STATIC_PATH}/panel.js?v={VERSION}",
            embed_iframe=False,
            require_admin=True,
            config={"version": VERSION, "initial_kind": "string"},
        )


@callback
def async_remove_studio_if_unused(hass: HomeAssistant) -> None:
    """Remove the sidebar entry once the last integration entry is unloaded."""
    if any(
        getattr(e, "runtime_data", None) is not None
        for e in hass.config_entries.async_entries(DOMAIN)
    ):
        return
    frontend.async_remove_panel(hass, PANEL_PATH, warn_if_unknown=False)
    frontend.async_remove_panel(hass, STRINGS_ALIAS_PATH, warn_if_unknown=False)


def _studio_device_display_name(
    device_reg: dr.DeviceRegistry, entry: ConfigEntry, bt_name: str, address: str
) -> str:
    """Return HA friendly device name paired with the Bluetooth name when distinct."""
    if hasattr(device_reg, "async_get_device_by_identifier"):
        device = device_reg.async_get_device_by_identifier((DOMAIN, address), entry.entry_id)
    else:
        device = device_reg.async_get_device(identifiers={(DOMAIN, address)})
    ha_name = ((device.name_by_user or device.name) if device is not None else None) or entry.title
    clean_ha = str(ha_name or "").strip()
    clean_bt = str(bt_name or "").strip()
    if clean_ha and clean_bt and clean_ha.casefold() != clean_bt.casefold():
        return f"{clean_ha} ({clean_bt})"
    return clean_ha or clean_bt


@websocket_api.websocket_command({vol.Required("type"): "hello_fairy_ble/studio/devices"})
@websocket_api.require_admin
@callback
def websocket_studio_devices(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Return configured, loaded devices; no manual MAC or BLE scan required.

    The key stays "curtains" for older panels; `kind` tells the panel which editor
    a device uses ("string", "curtain", or "unknown" until the device reports its type).
    """
    device_reg = dr.async_get(hass)
    curtains = []
    for entry in loaded_device_entries(hass):
        coordinator = entry.runtime_data.coordinator
        bt_name = coordinator.device_name
        dims = getattr(coordinator, "curtain_dimensions", None)
        columns, rows = (
            dims
            if isinstance(dims, tuple) and dims in SUPPORTED_CURTAIN_DIMENSIONS
            else (MATRIX_WIDTH, MATRIX_HEIGHT)
        )
        curtains.append(
            {
                "address": coordinator.device_address,
                "name": _studio_device_display_name(
                    device_reg, entry, bt_name, coordinator.device_address
                ),
                "bt_name": bt_name,
                "discovered": coordinator.device_discovered,
                "snapshot": coordinator.studio_snapshot,
                "kind": device_kind(coordinator),
                "led_count": reported_led_count(coordinator),
                "columns": columns,
                "rows": rows,
                "current_pattern": getattr(
                    getattr(coordinator, "data", None), "current_pattern", None
                ),
            }
        )
    connection.send_result(msg["id"], {"version": VERSION, "curtains": curtains})


@websocket_api.websocket_command(
    {
        vol.Required("type"): "hello_fairy_ble/studio/read_status",
        vol.Required("address"): str,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def websocket_studio_read_status(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Read device-reported state on demand; no full pixel readback exists here."""
    wanted = msg["address"].strip().upper()
    for entry in loaded_device_entries(hass):
        runtime = entry.runtime_data
        if runtime.coordinator.device_address.upper() == wanted:
            try:
                await runtime.coordinator.request_status()
            except Exception as err:
                connection.send_error(msg["id"], "status_failed", str(err))
            else:
                connection.send_result(msg["id"], runtime.coordinator.studio_snapshot)
            return
    connection.send_error(msg["id"], "not_found", "Curtain is not configured or loaded")
