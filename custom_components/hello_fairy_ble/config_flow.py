from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.components.bluetooth import (
    BluetoothServiceInfoBleak,
    async_discovered_service_info,
)
from homeassistant.config_entries import ConfigEntry, ConfigFlow, OptionsFlow
from homeassistant.const import CONF_ADDRESS, CONF_NAME
from homeassistant.core import callback
from homeassistant.data_entry_flow import FlowResult

from .const import (
    CONF_IDLE_DISCONNECT_SECONDS,
    DEFAULT_IDLE_DISCONNECT_SECONDS,
    DISCOVERY_NAMES,
    DISCOVERY_SERVICE_UUID_PREFIX,
    DISCOVERY_SERVICE_UUID_SUFFIX,
    DOMAIN,
    MAX_IDLE_DISCONNECT_SECONDS,
)


def _is_hello_fairy(discovery_info: BluetoothServiceInfoBleak) -> bool:
    """Return True if the advertisement looks like a Hello Fairy device."""
    if (discovery_info.name or "").startswith(DISCOVERY_NAMES):
        return True
    mac = discovery_info.address.replace(":", "").lower()
    if len(mac) != 12:
        return False
    expected_uuid = (
        f"{DISCOVERY_SERVICE_UUID_PREFIX}"
        f"{mac[:4]}-{mac[4:8]}-{mac[8:12]}"
        f"{DISCOVERY_SERVICE_UUID_SUFFIX}"
    )
    return any(uuid.lower() == expected_uuid for uuid in discovery_info.service_uuids)


def _device_name(discovery_info: BluetoothServiceInfoBleak) -> str:
    """Return the advertised name, or a Hello Fairy name for unnamed devices."""
    name = discovery_info.name or ""
    if name.startswith(DISCOVERY_NAMES):
        return name
    return f"Hello Fairy-{discovery_info.address.replace(':', '')[-4:].upper()}"


class HelloFairyConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle Hello Fairy config flow."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> HelloFairyOptionsFlow:
        """Return the options flow for this handler."""
        return HelloFairyOptionsFlow()

    def __init__(self) -> None:
        """Initialize the config flow."""
        self._discovery_info: BluetoothServiceInfoBleak | None = None
        self._discovered_devices: dict[str, BluetoothServiceInfoBleak] = {}

    async def async_step_bluetooth(self, discovery_info: BluetoothServiceInfoBleak) -> FlowResult:
        """Handle the bluetooth discovery step."""
        await self.async_set_unique_id(discovery_info.address)
        self._abort_if_unique_id_configured()

        self._discovery_info = discovery_info
        return await self.async_step_bluetooth_confirm()

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        """Handle the user step to pick discovered device."""
        if user_input is not None:
            address = user_input[CONF_ADDRESS]
            self._discovery_info = self._discovered_devices[address]
            return await self.async_step_bluetooth_confirm()

        current_addresses = self._async_current_ids()
        for discovery_info in async_discovered_service_info(self.hass, False):
            address = discovery_info.address
            if address in current_addresses or address in self._discovered_devices:
                continue
            if not _is_hello_fairy(discovery_info):
                continue
            self._discovered_devices[address] = discovery_info

        if not self._discovered_devices:
            return self.async_abort(reason="no_devices_found")

        device_list = {}
        for address, discovery_info in self._discovered_devices.items():
            device_list[address] = _device_name(discovery_info)

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema({vol.Required(CONF_ADDRESS): vol.In(device_list)}),
        )

    async def async_step_bluetooth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Confirm discovery."""
        assert self._discovery_info is not None
        discovery_info = self._discovery_info

        if user_input is not None:
            return self.async_create_entry(
                title=_device_name(discovery_info),
                data={
                    CONF_ADDRESS: discovery_info.address.upper(),
                    CONF_NAME: _device_name(discovery_info),
                },
            )

        # Show confirmation form for Hello Fairy device
        return self.async_show_form(
            step_id="bluetooth_confirm",
            description_placeholders={
                "name": _device_name(discovery_info),
                "address": discovery_info.address,
            },
        )


class HelloFairyOptionsFlow(OptionsFlow):
    """Handle Hello Fairy device options."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        """Manage device options."""
        if user_input is not None:
            return self.async_create_entry(
                title="",
                data={
                    CONF_IDLE_DISCONNECT_SECONDS: int(user_input[CONF_IDLE_DISCONNECT_SECONDS]),
                },
            )

        current_delay = int(
            self.config_entry.options.get(
                CONF_IDLE_DISCONNECT_SECONDS, DEFAULT_IDLE_DISCONNECT_SECONDS
            )
        )
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_IDLE_DISCONNECT_SECONDS, default=current_delay): vol.All(
                        vol.Coerce(int),
                        vol.Range(min=0, max=MAX_IDLE_DISCONNECT_SECONDS),
                    )
                }
            ),
        )
