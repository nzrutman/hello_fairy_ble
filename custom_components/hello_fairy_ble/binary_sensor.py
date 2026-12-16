"""Diagnostic entity showing whether a curtain belongs to a virtual group."""

from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_NAME
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .group_state import group_parent


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    if config_entry.data.get("entry_type") == "group":
        return
    if config_entry.runtime_data.is_string:
        return
    async_add_entities([GroupMembershipSensor(hass, config_entry)])


class GroupMembershipSensor(BinarySensorEntity):
    """True when this curtain is a member of a configured virtual group."""

    _attr_has_entity_name = True
    _attr_translation_key = "in_group"
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_icon = "mdi:google-circles-group"

    def __init__(self, hass: HomeAssistant, config_entry: ConfigEntry) -> None:
        self.hass = hass
        self._entry = config_entry
        self._attr_unique_id = f"{config_entry.data['address']}_in_group"
        parent = group_parent(hass, config_entry.data["address"])
        self._attr_device_info = {
            "identifiers": {(DOMAIN, config_entry.data["address"])},
            "name": config_entry.data.get(CONF_NAME, "Hello Fairy"),
            "manufacturer": "Hello Fairy",
            **({"via_device_id": parent} if parent else {}),
        }

    @property
    def is_on(self) -> bool:
        return group_parent(self.hass, self._entry.data["address"]) is not None
