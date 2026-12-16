"""Write-only curtain switches for the captured BSL78A profile.

Flip and remote use captured queries for readback; music automatic colour is a
last-requested value until a device report is available.
"""

from __future__ import annotations

import logging

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_NAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import HelloFairyCoordinator
from .group_state import ensure_group_state, group_parent

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up curtain switches when the captured profile is present."""
    if config_entry.data.get("entry_type") == "group":
        async_add_entities([HelloFairyGroupMusicSwitch(hass, config_entry)], True)
        return
    if config_entry.runtime_data.is_string:
        return
    coordinator: HelloFairyCoordinator = config_entry.runtime_data.coordinator
    async_add_entities(
        [
            HelloFairyCurtainSwitch(coordinator, "flip", "Image flip"),
            HelloFairyCurtainSwitch(coordinator, "remote", "Physical remote"),
            HelloFairyMusicSwitch(hass, config_entry),
        ],
        True,
    )


class HelloFairyCurtainSwitch(CoordinatorEntity[HelloFairyCoordinator], SwitchEntity):
    """A switch whose state is the last requested value, not a device report."""

    def __init__(self, coordinator: HelloFairyCoordinator, control: str, name: str) -> None:
        super().__init__(coordinator)
        self._control = control
        self._attr_translation_key = control
        self._attr_icon = "mdi:flip-horizontal" if control == "flip" else "mdi:remote"
        self._attr_name = name
        self._attr_unique_id = f"{coordinator.device_address}_{control}"
        self._attr_device_info = DeviceInfo(
            manufacturer="Hello Fairy",
            model=coordinator.device_name,
            serial_number=coordinator.device_address,
            identifiers={(DOMAIN, coordinator.device_address)},
            **(
                {
                    "via_device_id": group_parent(
                        getattr(coordinator, "hass", None), coordinator.device_address
                    )
                }
                if group_parent(getattr(coordinator, "hass", None), coordinator.device_address)
                else {}
            ),
        )

    @callback
    def _handle_coordinator_update(self) -> None:
        self.async_write_ha_state()

    @property
    def available(self) -> bool:
        return super().available and self.coordinator.curtain_profile_captured

    @property
    def is_on(self) -> bool | None:
        values = self.coordinator.curtain_controls
        return values.get(self._control)

    async def async_added_to_hass(self) -> None:
        """Read the actual state once; the write echo keeps it current later."""
        await super().async_added_to_hass()
        query = (
            self.coordinator.query_flip
            if self._control == "flip"
            else self.coordinator.query_remote
        )

        async def _query_once() -> None:
            try:
                await query()
            except (ValueError, TimeoutError, ConnectionError, RuntimeError) as err:
                _LOGGER.debug("Initial %s query failed: %s", self._control, err)

        self.hass.async_create_task(_query_once())

    @property
    def extra_state_attributes(self) -> dict:
        controls = self.coordinator.curtain_controls
        confirmed = bool(controls.get(f"{self._control}_confirmed"))
        return {
            "device_confirmed": confirmed,
            "state_source": "device_query" if confirmed else "last_requested_write",
        }

    async def _set(self, enabled: bool) -> None:
        if self._control == "flip":
            await self.coordinator.set_flip(enabled)
        else:
            await self.coordinator.set_remote(enabled)
        self.async_write_ha_state()

    async def async_turn_on(self, **kwargs) -> None:
        await self._set(True)

    async def async_turn_off(self, **kwargs) -> None:
        await self._set(False)


class HelloFairyMusicSwitch(SwitchEntity):
    """Automatic colour switch for the device-microphone music mode."""

    _attr_has_entity_name = True
    _attr_translation_key = "music_auto_colour"
    _attr_icon = "mdi:auto-fix"

    def __init__(self, hass: HomeAssistant, config_entry: ConfigEntry) -> None:
        self.hass = hass
        self._entry = config_entry
        self.coordinator: HelloFairyCoordinator = config_entry.runtime_data.coordinator
        self._attr_unique_id = f"{config_entry.data['address']}_music_auto_colour"
        self._attr_device_info = {
            "identifiers": {(DOMAIN, config_entry.data["address"])},
            **(
                {"via_device_id": group_parent(hass, config_entry.data["address"])}
                if group_parent(hass, config_entry.data["address"])
                else {}
            ),
            "name": config_entry.data.get(CONF_NAME, "Hello Fairy"),
            "manufacturer": "Hello Fairy",
        }

    @property
    def is_on(self) -> bool:
        return bool(ensure_group_state(self.hass, self._entry.entry_id)["auto_color"])

    async def async_turn_on(self, **kwargs) -> None:
        await self._set(True)

    async def async_turn_off(self, **kwargs) -> None:
        await self._set(False)

    async def _set(self, enabled: bool) -> None:
        state = ensure_group_state(self.hass, self._entry.entry_id)
        await self.coordinator.set_curtain_music(
            state["music_style"],
            state["music_sensitivity"],
            state["music_brightness"],
            state["music_hue"],
            state["music_saturation"],
            enabled,
        )
        state["auto_color"] = enabled
        self.async_write_ha_state()


class HelloFairyGroupMusicSwitch(SwitchEntity):
    """Automatic colour switch for group music mode."""

    _attr_has_entity_name = True
    _attr_translation_key = "music_auto_colour"
    _attr_icon = "mdi:auto-fix"

    def __init__(self, hass: HomeAssistant, config_entry: ConfigEntry) -> None:
        self.hass = hass
        self._entry = config_entry
        self._attr_unique_id = f"group_{config_entry.entry_id}_music_auto_colour"
        self._attr_device_info = {
            "identifiers": {(DOMAIN, config_entry.unique_id)},
            "name": config_entry.data.get(CONF_NAME, "Curtain group"),
            "manufacturer": "Hello Fairy",
            "model": "Virtual curtain group",
        }

    @property
    def is_on(self) -> bool:
        return bool(ensure_group_state(self.hass, self._entry.entry_id)["auto_color"])

    async def async_turn_on(self, **kwargs) -> None:
        await self._set(True)

    async def async_turn_off(self, **kwargs) -> None:
        await self._set(False)

    async def _set(self, enabled: bool) -> None:
        state = ensure_group_state(self.hass, self._entry.entry_id)
        await self.hass.services.async_call(
            DOMAIN,
            "curtain_group_mode",
            {
                "addresses": self._entry.data["members"],
                "mode": "Sound",
                "music_mode": state["music_style"],
                "music_sensitivity": state["music_sensitivity"],
                "brightness": state["music_brightness"],
                "hue": state["music_hue"],
                "saturation": state["music_saturation"],
                "auto_color": enabled,
            },
            blocking=True,
        )
        state["auto_color"] = enabled
        self.async_write_ha_state()
