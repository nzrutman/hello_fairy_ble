"""Hello Fairy BLE coordinator for data updates."""

from __future__ import annotations

import asyncio
import logging
import time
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
from .pixel_protocol import curtain_dimensions
from .string_protocol import StringPattern

_LOGGER = logging.getLogger(__name__)
CONNECTION_POOL_KEY: HassKey[HelloFairyConnectionPool] = HassKey(f"{DOMAIN}_connection_pool")

# Exact five-byte field values from the built-in-picture captures. They are
# sample values, not a claimed catalogue: physical meaning still requires
# acceptance. Offset 2 was observed as 25, 70 and 100 percent.
CAPTURED_PICTURE_PRIMARY = 0x01
CAPTURED_PICTURE_VARIANT = 0x01
CAPTURED_PICTURE_SPEED = 100
CAPTURED_PICTURE_DIRECTION = 4
CAPTURED_PICTURE_BRIGHTNESS = 100
GROUP_REAPPLY_COOLDOWN = 300.0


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
        self.config_entry = config_entry
        self._last_group_reapply: float | None = None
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
        self.hass.async_create_task(self.async_maybe_reapply_group())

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

    @property
    def curtain_dimensions(self) -> tuple[int, int]:
        """Return (columns, rows) for this curtain from live info or stored profile."""
        info = self._api.studio_snapshot.get("device_info") or self.stored_profile
        return curtain_dimensions(info)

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
            await self._api.request_status()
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

    async def set_power(self, state: bool, *, force: bool = False):
        """Set power state."""
        await self._api.set_power(state, force=force)
        # Push the new state to entities immediately. Without this, the group
        # light reads stale member states after a power-off and shows "on"
        # until a device status notification arrives (needing a second tap).
        self._async_push_data()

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

    # Captured BSL78A curtain controls
    @property
    def curtain_profile_captured(self) -> bool:
        return self._api.curtain_profile_captured

    @property
    def curtain_controls(self) -> dict:
        """Last requested values for write-only controls."""
        return {
            "flip": getattr(self._api, "flip_enabled", None)
            if getattr(self._api, "flip_enabled", None) is not None
            else self._api.requested_flip,
            "remote": getattr(self._api, "remote_enabled", None)
            if getattr(self._api, "remote_enabled", None) is not None
            else self._api.requested_remote,
            "flip_confirmed": getattr(self._api, "flip_enabled", None) is not None,
            "remote_confirmed": getattr(self._api, "remote_enabled", None) is not None,
            "picture": self._api.requested_picture,
            "native_text": self._api.requested_native_text,
            "group": self._api.native_group,
        }

    async def query_flip(self) -> bool | None:
        result = await self._api.query_flip()
        self._async_push_data()
        return result

    async def query_remote(self) -> bool | None:
        result = await self._api.query_remote()
        self._async_push_data()
        return result

    async def set_flip(self, enabled: bool) -> None:
        await self._api.set_flip(enabled)
        self._async_push_data()

    async def set_remote(self, enabled: bool) -> None:
        await self._api.set_remote(enabled)
        self._async_push_data()

    def _picture_state(self) -> dict:
        """Complete current D8 field set; every change retransmits all fields."""
        state = self._api.requested_picture or {}
        return {
            "primary": int(state.get("primary", CAPTURED_PICTURE_PRIMARY)),
            "variant": int(state.get("variant", CAPTURED_PICTURE_VARIANT)),
            "speed": int(state.get("speed", CAPTURED_PICTURE_SPEED)),
            "direction": int(state.get("direction", CAPTURED_PICTURE_DIRECTION)),
            "brightness": int(state.get("brightness", CAPTURED_PICTURE_BRIGHTNESS)),
        }

    async def set_builtin_picture(
        self,
        primary: int,
        variant: int,
        speed: int,
        direction: int,
        brightness: int,
    ) -> None:
        await self._api.set_builtin_picture(primary, variant, speed, direction, brightness)
        self._async_push_data()

    async def set_picture_primary(self, value: int) -> None:
        state = self._picture_state()
        state["primary"] = int(value)
        await self.set_builtin_picture(**state)

    async def set_picture_variant(self, value: int) -> None:
        state = self._picture_state()
        state["variant"] = int(value)
        await self.set_builtin_picture(**state)

    async def set_picture_speed(self, value: int) -> None:
        state = self._picture_state()
        state["speed"] = int(value)
        await self.set_builtin_picture(**state)

    async def set_picture_direction(self, value: int) -> None:
        state = self._picture_state()
        state["direction"] = int(value)
        await self.set_builtin_picture(**state)

    async def async_maybe_reapply_group(self) -> None:
        """Reapply persisted native group intent after identity is verified.

        Cooldown-bounded and independent of ordinary individual commands, so
        reconnect advertisements cannot continuously rewrite native settings.
        """
        members = [
            str(member).strip().upper()
            for member in self.config_entry.options.get("group_members", [])
        ]
        address = self.device_address.upper()
        if address not in members or not self.curtain_profile_captured:
            return
        now = time.monotonic()
        if (
            self._last_group_reapply is not None
            and now - self._last_group_reapply < GROUP_REAPPLY_COOLDOWN
        ):
            return
        self._last_group_reapply = now
        try:
            await self.configure_native_group(members.index(address), len(members), 1)
        except (ValueError, ConnectionError, TimeoutError) as err:
            _LOGGER.warning("Could not reapply native group intent on %s: %s", address, err)

    async def set_curtain_music(
        self,
        mode: int,
        sensitivity: int,
        brightness: int,
        hue: int,
        saturation: int,
        auto_color: bool,
    ) -> None:
        await self._api.set_curtain_music(
            mode, sensitivity, brightness, hue, saturation, auto_color
        )

    async def upload_static_frame(self, frame: list[int]) -> None:
        await self._api.upload_static_frame(frame)
        self._async_push_data()

    async def set_native_text(self, text: str, colour: tuple[int, int, int]) -> None:
        await self._api.set_native_text(text, colour)
        self._async_push_data()

    async def sync_curtain_clock(
        self, epoch_seconds: int, *, sign: int = 0, offset_minutes: int = 0
    ) -> None:
        await self._api.sync_curtain_clock(epoch_seconds, sign=sign, offset_minutes=offset_minutes)

    async def configure_native_group(self, role: int, count: int = 2, flag: int = 1) -> None:
        await self._api.configure_native_group(role, count, flag)
        self._async_push_data()

    async def release_native_group(self) -> None:
        await self._api.release_native_group()
        self._async_push_data()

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
        result = await self._api.request_status()
        if self.curtain_profile_captured:
            for query in (self._api.query_flip, self._api.query_remote):
                try:
                    await query()
                except BleakError, ConnectionError, TimeoutError, RuntimeError, ValueError:
                    # A failed optional query must not discard the main report.
                    pass
        self._async_push_data()
        return result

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
