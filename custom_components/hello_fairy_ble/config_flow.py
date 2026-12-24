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
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import selector
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
)

from .const import (
    CONF_IDLE_DISCONNECT_SECONDS,
    CONF_PATTERNS,
    DEFAULT_IDLE_DISCONNECT_SECONDS,
    DISCOVERY_NAMES,
    DISCOVERY_SERVICE_UUID_PREFIX,
    DISCOVERY_SERVICE_UUID_SUFFIX,
    DOMAIN,
    EFFECT_PRESETS,
    MAX_IDLE_DISCONNECT_SECONDS,
)
from .string_protocol import (
    FILL_MODES,
    MAX_NAME_LENGTH,
    MAX_SAVED_PATTERNS,
    MOTIONS,
    StringPattern,
)

CONF_PATTERN_NAME = "name"
CONF_COLORS = "colors"
CONF_FILL = "fill"
CONF_MOTION = "motion"
CONF_SPEED = "speed"
CONF_BRIGHTNESS = "brightness"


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


ENTRY_TYPE_GROUP = "group"
DEFAULT_GROUP_NAME = "Curtain group"


class HelloFairyConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle Hello Fairy device and virtual-group config flows."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> HelloFairyOptionsFlow:
        """Return the options flow for this handler."""
        return HelloFairyOptionsFlow()

    def __init__(self) -> None:
        self._discovery_info: BluetoothServiceInfoBleak | None = None
        self._discovered_devices: dict[str, BluetoothServiceInfoBleak] = {}
        self._group_members: list[str] = []
        self._group_names: dict[str, str] = {}
        self._group_name = DEFAULT_GROUP_NAME
        self._reconfigure_target: ConfigEntry | None = None

    def _member_candidates(self, *, exclude_entry_id: str | None = None) -> dict[str, str]:
        """Configured individual curtains available for a virtual group."""
        candidates: dict[str, str] = {}
        for entry in self._async_current_entries():
            if (
                entry.entry_id == exclude_entry_id
                or entry.data.get("entry_type") == ENTRY_TYPE_GROUP
            ):
                continue
            address = entry.data.get(CONF_ADDRESS)
            if address:
                candidates[address] = entry.title or address
        return candidates

    @staticmethod
    def _group_unique_id(members: list[str]) -> str:
        return "group-" + "-".join(sorted(members))

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        """Offer a device or a virtual curtain group."""
        return self.async_show_menu(step_id="user", menu_options=["device", "group"])

    def _configured_addresses(self) -> set[str]:
        """Include manual entries created before the flow assigned unique IDs."""
        return {
            address.upper()
            for entry in self._async_current_entries(include_ignore=True)
            if entry.data.get("entry_type") != ENTRY_TYPE_GROUP
            for address in (entry.unique_id, entry.data.get(CONF_ADDRESS))
            if address
        }

    async def async_step_bluetooth(self, discovery_info: BluetoothServiceInfoBleak) -> FlowResult:
        """Handle Bluetooth discovery of an individual device."""
        address = discovery_info.address.upper()
        if address in self._configured_addresses():
            return self.async_abort(reason="already_configured")
        await self.async_set_unique_id(address)
        self._abort_if_unique_id_configured()
        self._discovery_info = discovery_info
        return await self.async_step_bluetooth_confirm()

    async def async_step_device(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        """Pick a discovered device to configure."""
        if user_input is not None:
            address = user_input[CONF_ADDRESS]
            return await self.async_step_bluetooth(self._discovered_devices[address])

        current_addresses = self._configured_addresses()
        for discovery_info in async_discovered_service_info(self.hass, False):
            address = discovery_info.address
            if address.upper() in current_addresses or address in self._discovered_devices:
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
            step_id="device",
            data_schema=vol.Schema({vol.Required(CONF_ADDRESS): vol.In(device_list)}),
        )

    async def async_step_bluetooth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Confirm discovery of an individual device."""
        assert self._discovery_info is not None
        discovery_info = self._discovery_info
        if user_input is not None:
            if discovery_info.address.upper() in self._configured_addresses():
                return self.async_abort(reason="already_configured")
            return self.async_create_entry(
                title=_device_name(discovery_info),
                data={
                    CONF_ADDRESS: discovery_info.address.upper(),
                    CONF_NAME: _device_name(discovery_info),
                },
            )
        return self.async_show_form(
            step_id="bluetooth_confirm",
            description_placeholders={
                "name": _device_name(discovery_info),
                "address": discovery_info.address,
            },
        )

    def _group_schema(
        self, candidates: dict[str, str], name: str, members: list[str]
    ) -> vol.Schema:
        return vol.Schema(
            {
                vol.Optional(CONF_NAME, default=name): cv.string,
                vol.Required("members", default=members): cv.multi_select(candidates),
            }
        )

    async def async_step_group(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        """Select the curtains that form the virtual group."""
        candidates = self._member_candidates()
        if len(candidates) < 2:
            return self.async_abort(reason="no_curtains_configured")
        self._group_names = candidates
        if user_input is not None:
            members = [str(address).strip().upper() for address in user_input["members"]]
            if len(members) < 2:
                return self.async_show_form(
                    step_id="group",
                    errors={"members": "need_two_members"},
                    data_schema=self._group_schema(candidates, self._group_name, members),
                )
            if len(set(members)) != len(members):
                return self.async_show_form(
                    step_id="group",
                    errors={"members": "duplicate_members"},
                    data_schema=self._group_schema(candidates, self._group_name, members),
                )
            self._group_name = user_input.get(CONF_NAME, DEFAULT_GROUP_NAME)
            self._group_members = members
            return await self.async_step_group_order()
        return self.async_show_form(
            step_id="group",
            data_schema=self._group_schema(candidates, DEFAULT_GROUP_NAME, []),
        )

    async def async_step_group_order(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        """Choose left-to-right order with named number spinners."""
        members = self._group_members
        names = {address: self._group_names.get(address, address) for address in members}
        if user_input is not None:
            ranked = sorted(
                enumerate(members),
                key=lambda pair: int(user_input[f"order_{pair[0]}"]),
            )
            return await self._finish_group([address for _, address in ranked])
        number = selector.NumberSelector(
            selector.NumberSelectorConfig(
                mode=selector.NumberSelectorMode.BOX,
                min=1,
                max=len(members),
                step=1,
            )
        )
        schema = vol.Schema(
            {
                vol.Required(
                    f"order_{index}",
                    default=index + 1,
                    description=names[address],
                ): number
                for index, address in enumerate(members)
            }
        )
        return self.async_show_form(
            step_id="group_order",
            data_schema=schema,
            description_placeholders={f"name_{i}": name for i, name in enumerate(names.values())},
        )

    async def _finish_group(self, ordered: list[str]) -> FlowResult:
        data = {
            "entry_type": ENTRY_TYPE_GROUP,
            CONF_NAME: self._group_name,
            "members": ordered,
        }
        if self._reconfigure_target is not None:
            return self.async_update_reload_and_abort(self._reconfigure_target, data=data)
        await self.async_set_unique_id(self._group_unique_id(ordered))
        self._abort_if_unique_id_configured()
        return self.async_create_entry(title=self._group_name, data=data)

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        """Reconfigure a virtual group's membership and ordering."""
        entry = self._get_reconfigure_entry()
        if entry.data.get("entry_type") != ENTRY_TYPE_GROUP:
            return self.async_abort(reason="not_group")
        self._reconfigure_target = entry
        self._group_name = entry.data.get(CONF_NAME, DEFAULT_GROUP_NAME)
        candidates = self._member_candidates(exclude_entry_id=entry.entry_id)
        self._group_names = candidates
        if user_input is not None:
            members = [str(address).strip().upper() for address in user_input["members"]]
            if len(set(members)) != len(members):
                return self.async_show_form(
                    step_id="reconfigure",
                    errors={"members": "duplicate_members"},
                    data_schema=self._group_schema(candidates, self._group_name, members),
                )
            for other in self._async_current_entries():
                if (
                    other.entry_id != entry.entry_id
                    and other.data.get("entry_type") == ENTRY_TYPE_GROUP
                    and sorted(other.data.get("members", [])) == sorted(members)
                ):
                    return self.async_abort(reason="already_configured")
            self._group_name = user_input.get(CONF_NAME, self._group_name)
            self._group_members = members
            return await self.async_step_group_order()
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self._group_schema(
                candidates, self._group_name, list(entry.data.get("members", []))
            ),
        )


def _percent_selector() -> NumberSelector:
    return NumberSelector(
        NumberSelectorConfig(min=0, max=100, step=1, mode=NumberSelectorMode.SLIDER)
    )


def _pattern_schema(defaults: dict[str, Any]) -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(CONF_PATTERN_NAME, default=defaults.get(CONF_PATTERN_NAME, "")): str,
            vol.Required(CONF_COLORS, default=defaults.get(CONF_COLORS, "")): TextSelector(
                TextSelectorConfig(multiline=True)
            ),
            vol.Required(CONF_FILL, default=defaults.get(CONF_FILL, "repeat")): SelectSelector(
                SelectSelectorConfig(
                    options=list(FILL_MODES),
                    mode=SelectSelectorMode.LIST,
                    translation_key="fill",
                )
            ),
            vol.Required(CONF_MOTION, default=defaults.get(CONF_MOTION, "still")): SelectSelector(
                SelectSelectorConfig(
                    options=list(MOTIONS),
                    mode=SelectSelectorMode.DROPDOWN,
                    translation_key="motion",
                )
            ),
            vol.Required(CONF_SPEED, default=defaults.get(CONF_SPEED, 50)): _percent_selector(),
            vol.Required(
                CONF_BRIGHTNESS, default=defaults.get(CONF_BRIGHTNESS, 100)
            ): _percent_selector(),
        }
    )


class HelloFairyOptionsFlow(OptionsFlow):
    """Device options, legacy group membership and named string patterns."""

    def __init__(self) -> None:
        self._editing: str | None = None

    @property
    def _patterns(self) -> dict[str, dict]:
        return dict(self.config_entry.options.get(CONF_PATTERNS, {}))

    def _save(self, patterns: dict[str, dict]) -> FlowResult:
        return self.async_create_entry(data={**self.config_entry.options, CONF_PATTERNS: patterns})

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        options = ["connection", "add_pattern"]
        if self._patterns:
            options += ["edit_pattern", "delete_pattern"]
        return self.async_show_menu(step_id="init", menu_options=options)

    async def async_step_connection(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        """Manage the device's Bluetooth connection and legacy group options."""
        if user_input is not None:
            members = [
                str(address).strip().upper() for address in user_input.get("group_members", [])
            ]
            if len(set(members)) != len(members):
                return self.async_show_form(
                    step_id="connection",
                    errors={"group_members": "duplicate_members"},
                    data_schema=self._connection_schema(),
                )
            return self.async_create_entry(
                title="",
                data={
                    **self.config_entry.options,
                    "group_members": members,
                    CONF_IDLE_DISCONNECT_SECONDS: int(user_input[CONF_IDLE_DISCONNECT_SECONDS]),
                },
            )

        return self.async_show_form(step_id="connection", data_schema=self._connection_schema())

    def _connection_schema(self) -> vol.Schema:
        options = self.config_entry.options
        current_delay = int(
            options.get(CONF_IDLE_DISCONNECT_SECONDS, DEFAULT_IDLE_DISCONNECT_SECONDS)
        )
        return vol.Schema(
            {
                vol.Optional(
                    "group_members", default=list(options.get("group_members", []))
                ): vol.All(TextSelector(TextSelectorConfig(multiple=True)), vol.Length(max=8)),
                vol.Required(CONF_IDLE_DISCONNECT_SECONDS, default=current_delay): vol.All(
                    vol.Coerce(int), vol.Range(min=0, max=MAX_IDLE_DISCONNECT_SECONDS)
                ),
            }
        )

    async def async_step_add_pattern(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        self._editing = None
        return await self.async_step_pattern(user_input)

    async def async_step_edit_pattern(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        if user_input is not None:
            self._editing = user_input[CONF_PATTERN_NAME]
            return await self.async_step_pattern()
        return self.async_show_form(
            step_id="edit_pattern",
            data_schema=vol.Schema(
                {vol.Required(CONF_PATTERN_NAME): vol.In(sorted(self._patterns))}
            ),
        )

    async def async_step_pattern(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        errors: dict[str, str] = {}
        placeholders = {
            "error": "",
            "max_length": str(MAX_NAME_LENGTH),
            "max_patterns": str(MAX_SAVED_PATTERNS),
        }
        patterns = self._patterns
        if user_input is not None:
            name = user_input[CONF_PATTERN_NAME].strip()
            pattern = StringPattern(
                colors=user_input[CONF_COLORS].strip(),
                fill=user_input[CONF_FILL],
                motion=user_input[CONF_MOTION],
                speed=int(user_input[CONF_SPEED]),
                brightness=int(user_input[CONF_BRIGHTNESS]),
            )
            if not name:
                errors[CONF_PATTERN_NAME] = "name_required"
            elif len(name) > MAX_NAME_LENGTH:
                errors[CONF_PATTERN_NAME] = "name_too_long"
            elif name in EFFECT_PRESETS:
                errors[CONF_PATTERN_NAME] = "name_is_builtin"
            elif name in patterns and name != self._editing:
                errors[CONF_PATTERN_NAME] = "name_exists"
            if self._editing is None and len(patterns) >= MAX_SAVED_PATTERNS:
                errors["base"] = "too_many_patterns"
            try:
                pattern.validate()
            except ValueError as err:
                errors[CONF_COLORS] = "invalid_pattern"
                placeholders["error"] = str(err)
            if not errors:
                if self._editing is not None and self._editing != name:
                    patterns.pop(self._editing, None)
                patterns[name] = pattern.as_dict()
                return self._save(patterns)
            defaults = dict(user_input)
        elif self._editing is not None:
            defaults = {CONF_PATTERN_NAME: self._editing, **patterns[self._editing]}
        else:
            defaults = {}
        return self.async_show_form(
            step_id="pattern",
            data_schema=_pattern_schema(defaults),
            errors=errors,
            description_placeholders=placeholders,
        )

    async def async_step_delete_pattern(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        if user_input is not None:
            patterns = self._patterns
            for name in user_input[CONF_PATTERN_NAME]:
                patterns.pop(name, None)
            return self._save(patterns)
        return self.async_show_form(
            step_id="delete_pattern",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_PATTERN_NAME): SelectSelector(
                        SelectSelectorConfig(options=sorted(self._patterns), multiple=True)
                    )
                }
            ),
        )
