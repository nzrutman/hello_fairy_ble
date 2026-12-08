"""Number platform for Hello Fairy BLE integration."""

from __future__ import annotations

import logging

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import RuntimeData
from .const import DOMAIN, MAX_PRESET, MODE_PRESET
from .coordinator import HelloFairyCoordinator
from .library import async_stop_playlist

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Hello Fairy number entities from config entry."""
    data: RuntimeData = config_entry.runtime_data
    coordinator = data.coordinator

    async_add_entities([HelloFairyPresetNumber(coordinator), HelloFairySpeedNumber(coordinator)])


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
