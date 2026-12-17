"""Number platform for Hello Fairy BLE integration."""

from __future__ import annotations

import logging

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_NAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import RuntimeData
from .const import DOMAIN, MAX_PRESET, MODE_PRESET
from .coordinator import HelloFairyCoordinator
from .group_state import ensure_group_state, group_parent, set_mode
from .library import async_stop_playlist

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Hello Fairy number entities from config entry."""
    if config_entry.data.get("entry_type") == "group":
        async_add_entities(
            [
                HelloFairyGroupNumber(hass, config_entry, control, low, high)
                for control, low, high in (
                    ("picture_primary", 0, 255),
                    ("picture_variant", 0, 255),
                    ("speed", 0, 100),
                    ("brightness", 0, 100),
                )
            ]
        )
        async_add_entities(
            [
                HelloFairyGroupMusicNumber(hass, config_entry),
                HelloFairyTimerNumber(hass, config_entry, True),
            ]
        )
        return
    data: RuntimeData = config_entry.runtime_data
    coordinator = data.coordinator

    async_add_entities([HelloFairyPresetNumber(coordinator), HelloFairySpeedNumber(coordinator)])
    if data.is_string:
        return
    async_add_entities(
        [
            HelloFairyCurtainNumber(coordinator, control, low, high)
            for control, low, high in (
                ("picture_primary", 0, 255),
                ("picture_variant", 0, 255),
                ("picture_speed", 0, 100),
            )
        ]
    )
    async_add_entities(
        [
            HelloFairyMusicNumber(hass, config_entry, control, low, high)
            for control, low, high in (("music_sensitivity", 1, 100),)
        ]
    )
    async_add_entities([HelloFairyTimerNumber(hass, config_entry, False)])


class HelloFairyPresetNumber(CoordinatorEntity[HelloFairyCoordinator], RestoreEntity, NumberEntity):
    """Number entity for Hello Fairy preset control."""

    _attr_has_entity_name = True
    _attr_translation_key = "preset"
    _attr_icon = "mdi:palette"
    _attr_mode = NumberMode.BOX
    _attr_native_min_value = 1
    _attr_native_max_value = MAX_PRESET
    _attr_native_step = 1

    def __init__(self, coordinator: HelloFairyCoordinator) -> None:
        """Initialize the preset number entity."""
        super().__init__(coordinator)

        self._restored_preset: float | None = None
        self._attr_unique_id = f"{coordinator.device_address}_preset"
        self._attr_device_info = {
            "identifiers": {(DOMAIN, coordinator.device_address)},
            "name": coordinator.device_name,
            "manufacturer": "Hello Fairy",
            "model": "BLE Fairy Lights",
            "connections": {("bluetooth", coordinator.device_address)},
        }

    async def async_added_to_hass(self) -> None:
        """Restore the last known preset across restarts."""
        await super().async_added_to_hass()
        if self.coordinator.data and self.coordinator.data.current_preset:
            return
        last_state = await self.async_get_last_state()
        if last_state is None:
            return
        try:
            restored = int(float(last_state.state))
        except ValueError, TypeError:
            return
        if 1 <= restored <= MAX_PRESET:
            self._restored_preset = float(restored)

    @property
    def native_value(self) -> float | None:
        """Return the current preset number."""
        if self.coordinator.data and self.coordinator.data.current_preset:
            return float(self.coordinator.data.current_preset)
        if self.coordinator.data and self.coordinator.data.mode not in (None, MODE_PRESET):
            return None
        return self._restored_preset

    @property
    def available(self) -> bool:
        """Return if entity is available."""
        return super().available and self.coordinator.data is not None

    @property
    def entity_registry_enabled_default(self) -> bool:
        """Return if entity should be enabled when first added."""
        return True

    async def async_set_native_value(self, value: float) -> None:
        """Set the preset number."""
        preset_num = int(value)
        _LOGGER.debug("Setting preset to %d", preset_num)

        # Validate preset range
        if preset_num < 1 or preset_num > MAX_PRESET:
            _LOGGER.warning(
                "Invalid preset number %d, must be between 1 and %d", preset_num, MAX_PRESET
            )
            return

        try:
            await async_stop_playlist(self.hass)
            await self.coordinator.set_preset(preset_num)
            self._restored_preset = None
        except Exception as err:
            _LOGGER.error("Failed to set preset to %d: %s", preset_num, err)
            raise

    @callback
    def _handle_coordinator_update(self) -> None:
        """Handle updated data from the coordinator."""
        if self.coordinator.data and (
            self.coordinator.data.current_preset is not None
            or self.coordinator.data.mode not in (None, MODE_PRESET)
        ):
            self._restored_preset = None
        self.async_write_ha_state()


class HelloFairyCurtainNumber(CoordinatorEntity[HelloFairyCoordinator], NumberEntity):
    """Bounded numeric control using only captured BSL78A field values."""

    _attr_has_entity_name = True
    _attr_mode = NumberMode.BOX
    _attr_native_step = 1

    def __init__(
        self, coordinator: HelloFairyCoordinator, control: str, low: int, high: int
    ) -> None:
        super().__init__(coordinator)
        self._control = control
        self._attr_translation_key = control
        self._attr_native_min_value = low
        self._attr_native_max_value = high
        self._attr_icon = (
            "mdi:image" if control.endswith(("primary", "variant")) else "mdi:speedometer"
        )
        self._attr_unique_id = f"{coordinator.device_address}_{control}"
        self._attr_device_info = {
            "identifiers": {(DOMAIN, coordinator.device_address)},
            **(
                {
                    "via_device_id": group_parent(
                        getattr(coordinator, "hass", None), coordinator.device_address
                    )
                }
                if group_parent(getattr(coordinator, "hass", None), coordinator.device_address)
                else {}
            ),
            "name": coordinator.device_name,
            "manufacturer": "Hello Fairy",
            "model": "BLE Fairy Lights",
            "connections": {("bluetooth", coordinator.device_address)},
        }

    @property
    def available(self) -> bool:
        return super().available and self.coordinator.curtain_profile_captured

    @property
    def native_value(self) -> float | None:
        picture = self.coordinator.curtain_controls.get("picture") or {}
        value = picture.get(self._control.removeprefix("picture_"))
        return None if value is None else float(value)

    async def async_set_native_value(self, value: float) -> None:
        number = int(value)
        if not self._attr_native_min_value <= number <= self._attr_native_max_value:
            raise ValueError(f"{self._control} out of range")
        if self.hass:
            await async_stop_playlist(self.hass)
        await getattr(self.coordinator, f"set_{self._control}")(number)

    @callback
    def _handle_coordinator_update(self) -> None:
        self.async_write_ha_state()


class HelloFairyGroupNumber(NumberEntity):
    """Picture control for a virtual group; retransmits the full D8 config."""

    _attr_has_entity_name = True
    _attr_mode = NumberMode.BOX
    _attr_native_step = 1

    def __init__(
        self, hass: HomeAssistant, config_entry: ConfigEntry, control: str, low: int, high: int
    ) -> None:
        self.hass = hass
        self._entry = config_entry
        self._control = control
        # Upstream added a 0x0C "Speed" number with the same translation key.
        # Our group speed is the D8/05 picture field, so use a distinct key.
        self._attr_translation_key = "picture_speed" if control == "speed" else control
        self._attr_icon = {
            "speed": "mdi:speedometer",
            "brightness": "mdi:brightness-6",
            "picture_primary": "mdi:image",
            "picture_variant": "mdi:image",
            "music_sensitivity": "mdi:tune",
        }[control]
        self._attr_native_min_value = low
        self._attr_native_max_value = high
        self._attr_unique_id = f"group_{config_entry.entry_id}_{control}"
        self._attr_device_info = {
            "identifiers": {(DOMAIN, config_entry.unique_id)},
            "name": config_entry.data.get(CONF_NAME, "Curtain group"),
            "manufacturer": "Hello Fairy",
            "model": "Virtual curtain group",
        }

    @property
    def native_value(self) -> float:
        key = self._control.removeprefix("picture_")
        return float(ensure_group_state(self.hass, self._entry.entry_id)[key])

    async def async_set_native_value(self, value: float) -> None:
        number = int(value)
        if not self._attr_native_min_value <= number <= self._attr_native_max_value:
            raise ValueError(f"{self._control} out of range")
        key = self._control.removeprefix("picture_")
        state = ensure_group_state(self.hass, self._entry.entry_id)
        await self.hass.services.async_call(
            DOMAIN,
            "curtain_group_picture",
            {
                "addresses": self._entry.data["members"],
                "primary": state["primary"],
                "variant": state["variant"],
                "speed": state["speed"],
                "direction": state["direction"],
                "brightness": state["brightness"],
                key: number,
            },
            blocking=True,
        )
        state[key] = number
        set_mode(self.hass, self._entry.entry_id, "Picture")
        self.async_write_ha_state()


class HelloFairyMusicNumber(NumberEntity):
    """Music parameter number for one curtain."""

    _attr_has_entity_name = True
    _attr_mode = NumberMode.BOX
    _attr_native_step = 1

    def __init__(
        self, hass: HomeAssistant, config_entry: ConfigEntry, control: str, low: int, high: int
    ) -> None:
        self.hass = hass
        self._entry = config_entry
        self.coordinator: HelloFairyCoordinator = config_entry.runtime_data.coordinator
        self._control = control
        self._attr_translation_key = control
        self._attr_icon = {
            "music_sensitivity": "mdi:tune",
            "music_hue": "mdi:palette",
            "music_saturation": "mdi:format-color-fill",
        }[control]
        self._attr_native_min_value = low
        self._attr_native_max_value = high
        self._attr_unique_id = f"{config_entry.data['address']}_{control}"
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
    def native_value(self) -> float:
        return float(ensure_group_state(self.hass, self._entry.entry_id)[self._control])

    async def async_set_native_value(self, value: float) -> None:
        number = int(value)
        if not self._attr_native_min_value <= number <= self._attr_native_max_value:
            raise ValueError(f"{self._control} out of range")
        state = ensure_group_state(self.hass, self._entry.entry_id)
        # Update the cached value before sending so the new value is transmitted,
        # not the previous one.
        state[self._control] = number
        await self.coordinator.set_curtain_music(
            state["music_style"],
            state["music_sensitivity"],
            state["music_brightness"],
            state["music_hue"],
            state["music_saturation"],
            state["auto_color"],
        )
        set_mode(self.hass, self._entry.entry_id, "Sound")
        self.async_write_ha_state()


class HelloFairyTimerNumber(NumberEntity):
    """Countdown timer in minutes for one curtain or a virtual group."""

    _attr_has_entity_name = True
    _attr_translation_key = "timer_minutes"
    _attr_icon = "mdi:timer"
    _attr_mode = NumberMode.BOX
    _attr_native_min_value = 0
    _attr_native_max_value = 1440
    _attr_native_step = 1

    def __init__(self, hass: HomeAssistant, config_entry: ConfigEntry, is_group: bool) -> None:
        self.hass = hass
        self._entry = config_entry
        self._is_group = is_group
        address = None if is_group else config_entry.data["address"]
        ident = config_entry.unique_id if is_group else address
        name = config_entry.data.get(CONF_NAME, "Hello Fairy")
        self._attr_unique_id = (
            f"group_{config_entry.entry_id}_timer" if is_group else f"{address}_timer"
        )
        self._attr_device_info = {
            "identifiers": {(DOMAIN, ident)},
            "name": name,
            "manufacturer": "Hello Fairy",
            **(
                {"via_device_id": group_parent(hass, address)}
                if address and group_parent(hass, address)
                else {}
            ),
        }
        self._value = 0

    @property
    def native_value(self) -> float:
        return float(self._value)

    async def async_set_native_value(self, value: float) -> None:
        minutes = int(value)
        seconds = minutes * 60
        if self._is_group:
            await self.hass.services.async_call(
                DOMAIN,
                "curtain_group_timer",
                {"addresses": self._entry.data["members"], "seconds": seconds},
                blocking=True,
            )
        else:
            coordinator: HelloFairyCoordinator = self._entry.runtime_data.coordinator
            await coordinator.set_native("countdown", {"seconds": seconds, "power": True})
        self._value = minutes
        self.async_write_ha_state()


class HelloFairyGroupMusicNumber(NumberEntity):
    """Music sensitivity for a virtual group."""

    _attr_has_entity_name = True
    _attr_translation_key = "music_sensitivity"
    _attr_icon = "mdi:tune"
    _attr_mode = NumberMode.BOX
    _attr_native_min_value = 1
    _attr_native_max_value = 100
    _attr_native_step = 1

    def __init__(self, hass: HomeAssistant, config_entry: ConfigEntry) -> None:
        self.hass = hass
        self._entry = config_entry
        self._attr_unique_id = f"group_{config_entry.entry_id}_music_sensitivity"
        self._attr_device_info = {
            "identifiers": {(DOMAIN, config_entry.unique_id)},
            "name": config_entry.data.get(CONF_NAME, "Curtain group"),
            "manufacturer": "Hello Fairy",
            "model": "Virtual curtain group",
        }

    @property
    def native_value(self) -> float:
        return float(ensure_group_state(self.hass, self._entry.entry_id)["music_sensitivity"])

    async def async_set_native_value(self, value: float) -> None:
        number = int(value)
        if not self._attr_native_min_value <= number <= self._attr_native_max_value:
            raise ValueError("music_sensitivity out of range")
        state = ensure_group_state(self.hass, self._entry.entry_id)
        await self.hass.services.async_call(
            DOMAIN,
            "curtain_group_mode",
            {
                "addresses": self._entry.data["members"],
                "mode": "Sound",
                "music_mode": state["music_style"],
                "music_sensitivity": number,
                "brightness": state["music_brightness"],
                "hue": state["music_hue"],
                "saturation": state["music_saturation"],
                "auto_color": state["auto_color"],
            },
            blocking=True,
        )
        state["music_sensitivity"] = number
        set_mode(self.hass, self._entry.entry_id, "Sound")
        self.async_write_ha_state()


class HelloFairySpeedNumber(CoordinatorEntity[HelloFairyCoordinator], NumberEntity):
    """Number entity for Hello Fairy speed control."""

    _attr_has_entity_name = True
    _attr_translation_key = "speed"
    _attr_icon = "mdi:speedometer"
    _attr_mode = NumberMode.SLIDER
    _attr_native_min_value = 0
    _attr_native_max_value = 100
    _attr_native_step = 1

    def __init__(self, coordinator: HelloFairyCoordinator) -> None:
        """Initialize the speed number entity."""
        super().__init__(coordinator)

        self._attr_unique_id = f"{coordinator.device_address}_speed"
        self._attr_device_info = {
            "identifiers": {(DOMAIN, coordinator.device_address)},
            "name": coordinator.device_name,
            "manufacturer": "Hello Fairy",
            "model": "BLE Fairy Lights",
            "connections": {("bluetooth", coordinator.device_address)},
        }

    @property
    def native_value(self) -> float | None:
        """Return the current speed value."""
        if self.coordinator.data and self.coordinator.data.current_speed is not None:
            return float(self.coordinator.data.current_speed)
        return None

    @property
    def available(self) -> bool:
        """Return if entity is available."""
        return (
            super().available
            and self.coordinator.device_discovered
            and self.coordinator.data is not None
        )

    @property
    def entity_registry_enabled_default(self) -> bool:
        """Return if entity should be enabled when first added."""
        return True

    async def async_set_native_value(self, value: float) -> None:
        """Set the speed number."""
        speed_num = int(round(value))
        _LOGGER.debug("Setting speed to %d", speed_num)

        # Validate speed range
        if speed_num < 0 or speed_num > 100:
            _LOGGER.warning("Invalid speed number %d, must be between 0 and 100", speed_num)
            return

        try:
            await async_stop_playlist(self.hass)
            await self.coordinator.set_speed(speed_num)
            await self.coordinator.async_request_refresh()
        except Exception as err:
            _LOGGER.error("Failed to set speed to %d: %s", speed_num, err)
            raise

    @callback
    def _handle_coordinator_update(self) -> None:
        """Handle updated data from the coordinator."""
        self.async_write_ha_state()
