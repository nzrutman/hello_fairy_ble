"""Hello Fairy BLE coordinator for data updates."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Sequence
from contextlib import suppress
from dataclasses import dataclass
from datetime import timedelta

from bleak import BleakError
from bleak.backends.device import BLEDevice
from homeassistant.components import bluetooth
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_ADDRESS, CONF_NAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util.hass_dict import HassKey

from .api import (
    HelloFairyAPI,
    HelloFairyConnectionPool,
    set_two_picture_animations_in_step,
)
from .const import (
    CONF_DEVICE_PROFILE,
    CONF_IDLE_DISCONNECT_SECONDS,
    CONF_PATTERNS,
    DEFAULT_IDLE_DISCONNECT_SECONDS,
    DOMAIN,
)
from .string_protocol import StringPattern

_LOGGER = logging.getLogger(__name__)
CONNECTION_POOL_KEY: HassKey[HelloFairyConnectionPool] = HassKey(f"{DOMAIN}_connection_pool")


@dataclass
class HelloFairyApiData:
    """Class to hold Hello Fairy API data."""

    state: bool | None = None
    brightness: int | None = None  # 0-100
    color: tuple[int, int, int] | None = None  # RGB (0-255)
    hsv: tuple[int, int, int] | None = None  # H(0-359), S(0-100), V(0-100)
    current_preset: int | None = None
    current_speed: int | None = None
    mode: int | None = None  # 1=color, 2=preset, 3=music
    available_effects: list[str] | None = None
    current_pattern: str | None = None  # saved string pattern HA last showed


class HelloFairyCoordinator(DataUpdateCoordinator[HelloFairyApiData]):
    """Hello Fairy coordinator."""

    def __init__(self, hass: HomeAssistant, config_entry: ConfigEntry) -> None:
        """Initialize coordinator."""
        # Set variables from values entered in config flow setup
        self.device_name = config_entry.data[CONF_NAME]
        self.device_address = config_entry.data[CONF_ADDRESS]
        self._initial_status_task: asyncio.Task[None] | None = None

        # Get connection to bluetooth device, if it's already visible. It's fine
        # if it isn't yet - _async_device_discovered will pick it up later.
        ble_device = bluetooth.async_ble_device_from_address(
            hass, self.device_address, connectable=True
        )
        pool = hass.data.get(CONNECTION_POOL_KEY)
        if pool is None:
            pool = HelloFairyConnectionPool()
            hass.data[CONNECTION_POOL_KEY] = pool
        self._api = HelloFairyAPI(
            ble_device,
            self._async_push_data,
            connection_pool=pool,
            ble_device_callback=self._get_ble_device,
            idle_disconnect_seconds=config_entry.options.get(
                CONF_IDLE_DISCONNECT_SECONDS, DEFAULT_IDLE_DISCONNECT_SECONDS
            ),
            device_info_callback=self._async_device_info_read,
        )

        # Initialize DataUpdateCoordinator
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN} ({config_entry.unique_id})",
            # Hello Fairy pushes data via notifications, so use longer interval
            update_interval=timedelta(seconds=600),
            config_entry=config_entry,
        )

        # Keep watching for the device in case it wasn't available yet (e.g.
        # right after Home Assistant startup) or it drops off and comes back.
        config_entry.async_on_unload(
            bluetooth.async_register_callback(
                hass,
                self._async_device_discovered,
                bluetooth.BluetoothCallbackMatcher(address=self.device_address, connectable=True),
                bluetooth.BluetoothScanningMode.PASSIVE,
            )
        )

    @callback
    def _get_ble_device(self) -> BLEDevice | None:
        """Return the best currently available connectable BLEDevice from HA."""
        return bluetooth.async_ble_device_from_address(
            self.hass, self.device_address, connectable=True
        )

    @callback
    def _async_device_discovered(
        self,
        service_info: bluetooth.BluetoothServiceInfoBleak,
        change: bluetooth.BluetoothChange,
    ) -> None:
        """Handle the Hello Fairy device becoming available."""
        self._api.set_ble_device(service_info.device)
        self.hass.async_create_task(self.async_request_refresh())

    @callback
    def _async_device_info_read(self, info: dict) -> None:
        """Remember the profile the light reported, if it is new or changed."""
        entry = self.config_entry
        if entry.data.get(CONF_DEVICE_PROFILE) == info:
            return
        self.hass.config_entries.async_update_entry(
            entry, data={**entry.data, CONF_DEVICE_PROFILE: info}
        )

    @property
    def stored_profile(self) -> dict | None:
        """The profile the light reported before (possibly in an earlier HA run)."""
        profile = self.config_entry.data.get(CONF_DEVICE_PROFILE)
        return dict(profile) if isinstance(profile, dict) else None

    @callback
    def _async_push_data(self) -> None:
        """Handle pushed data from device notifications."""
        # This callback is triggered when the device pushes new data
        # Publish the pushed state to the coordinator and its entities.
        self.async_set_updated_data(
            HelloFairyApiData(
                state=self._api.state,
                brightness=self._api.brightness,
                color=self._api.color,
                hsv=self._api.hsv,
                current_preset=self._api.current_preset,
                current_speed=self._api.current_speed,
                mode=self._api.mode,
                available_effects=self._effect_names(),
                current_pattern=self._api.current_pattern,
            )
        )

    async def _async_update_data(self) -> HelloFairyApiData:
        """Publish cached state; start one background read when the device is first seen."""
        if self.device_discovered and self._initial_status_task is None:
            self._initial_status_task = self.hass.async_create_background_task(
                self._async_read_initial_status(), f"{self.name} initial status", eager_start=False
            )
        return HelloFairyApiData(
            state=self._api.state,
            brightness=self._api.brightness,
            color=self._api.color,
            hsv=self._api.hsv,
            current_preset=self._api.current_preset,
            current_speed=self._api.current_speed,
            mode=self._api.mode,
            available_effects=self._effect_names(),
            current_pattern=self._api.current_pattern,
        )

    async def _async_read_initial_status(self) -> None:
        try:
            await self.request_status()
        except (BleakError, ConnectionError, TimeoutError, RuntimeError) as err:
            _LOGGER.warning("Initial status read for %s failed: %s", self.device_name, err)

    @property
    def idle_disconnect_seconds(self) -> float:
        """Idle disconnect delay the BLE connection was set up with."""
        return self._api.idle_disconnect_seconds

    @property
    def saved_patterns(self) -> dict[str, dict]:
        """Named string patterns kept in this entry's options (edited in Configure)."""
        return dict(self.config_entry.options.get(CONF_PATTERNS, {}))

    def _effect_names(self) -> list[str]:
        names = list(self._api.available_effects)
        names += [name for name in self.saved_patterns if name not in names]
        return names

    async def set_string_pattern(self, pattern: StringPattern, *, name: str | None = None) -> dict:
        result = await self._api.set_string_pattern(pattern, name=name)
        self._async_push_data()
        return result

    async def apply_saved_pattern(self, name: str, *, brightness: int | None = None) -> dict:
        try:
            data = self.saved_patterns[name]
        except KeyError as err:
            raise ValueError(f"No saved pattern named {name!r}") from err
        pattern = StringPattern.from_dict(data)
        if brightness is not None:
            pattern = StringPattern(
                colors=pattern.colors,
                fill=pattern.fill,
                motion=pattern.motion,
                speed=pattern.speed,
                brightness=brightness,
            )
        return await self.set_string_pattern(pattern, name=name)

    async def set_power(self, state: bool):
        """Set power state."""
        await self._api.set_power(state)

    async def set_brightness(self, brightness: int):
        """Set brightness (0-100)."""
        await self._api.set_brightness(brightness)

    async def set_color_rgb(self, r: int, g: int, b: int, *, brightness: int | None = None):
        """Set color using RGB values."""
        await self._api.set_color_rgb(r, g, b, brightness=brightness)

    async def set_color_hsv(self, h: int, s: int, v: int):
        """Set color using HSV values."""
        await self._api.set_color_hsv(h, s, v)

    async def set_preset(self, preset: int, *, brightness: int | None = None):
        """Set preset effect."""
        await self._api.set_preset(preset, brightness=brightness)

    async def set_speed(self, speed: int) -> None:
        """Set preset speed (0-100)."""
        await self._api.set_speed(speed)

    async def set_effect(self, effect_name: str, *, brightness: int | None = None):
        """Set effect by name."""
        await self._api.set_effect(effect_name, brightness=brightness)

    # DIY / matrix wrappers
    async def enter_draw_mode(self) -> None:
        await self._api.enter_draw_mode()

    async def clear_pixels(self) -> None:
        await self._api.clear_pixels()

    async def set_pixel(self, x: int, y: int, color_byte: int) -> None:
        await self._api.set_pixel(x, y, color_byte)

    async def set_pixel_rgb(self, x: int, y: int, r: int, g: int, b: int) -> None:
        await self._api.set_pixel_rgb(x, y, r, g, b)

    async def set_pixels(self, updates: Sequence[tuple[int, int, int]]) -> None:
        await self._api.set_pixels(updates)

    async def set_two_picture_animation(self, frames: Sequence[Sequence[int]]) -> None:
        await self._api.set_two_picture_animation(frames)

    async def set_frame(self, pixels: Sequence[int]) -> None:
        await self._api.set_frame(pixels)

    @property
    def studio_snapshot(self) -> dict:
        return self._api.studio_snapshot

    async def request_status(self) -> dict:
        return await self._api.request_status()

    async def inspect_native(self) -> dict:
        result = await self._api.inspect_native()
        self._async_push_data()
        return result

    async def set_native(self, action: str, payload: dict) -> dict:
        result = await self._api.set_native(action, payload)
        self._async_push_data()
        return result

    async def set_diy_playback(self, kind: str, movement: str, speed: int, brightness: int) -> None:
        await self._api.set_diy_playback(kind, movement, speed, brightness)

    @property
    def device_discovered(self) -> bool:
        """Return True if the BLE device has been seen."""
        return self._api.is_discovered

    async def async_shutdown(self) -> None:
        """Release this entry's BLE connection during removal/reload."""
        await super().async_shutdown()
        if (task := self._initial_status_task) is not None and not task.done():
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
        try:
            await self._api.disconnect()
        finally:
            if self._api._connection_pool is not None:
                self._api._connection_pool.unregister(self._api)


async def async_set_two_picture_animations_in_step(
    coordinators: Sequence[HelloFairyCoordinator],
    frames: Sequence[Sequence[Sequence[int]]],
    playback: tuple[str, str, int, int],
) -> None:
    """Upload one two-picture animation split over several curtains, keeping them in step."""
    await set_two_picture_animations_in_step(
        [coordinator._api for coordinator in coordinators], frames, playback
    )
