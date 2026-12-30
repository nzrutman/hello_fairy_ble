"""Hello Fairy BLE API for controlling fairy lights via Bluetooth Low Energy.

This module provides the HelloFairyAPI class which implements the BLE protocol
for communicating with Hello Fairy smart lights, including:
- Power control (on/off)
- Color setting (RGB/HSV)
- Brightness control
- Preset effects
- Status monitoring via notifications

Also supports guarded curtain DIY transfers, connection recovery, native
curtain controls and timestamped Curtain Studio status.
"""

from __future__ import annotations

import asyncio
import colorsys
import contextlib
import copy
import itertools
import logging
import time
import weakref
from collections.abc import Callable, Sequence
from dataclasses import replace
from typing import Any

import bleak_retry_connector
from bleak import BleakClient, BleakError
from bleak.backends.characteristic import BleakGATTCharacteristic
from bleak.backends.device import BLEDevice
from homeassistant.util import dt as dt_util

from .animation_protocol import animation_frame_limit, build_animation_sequence
from .const import (
    CMD_COLOR_PRESET,
    CMD_POWER,
    CMD_PREFIX,
    CMD_SPEED,
    COMMAND_CHARACTERISTIC_UUID,
    DEFAULT_IDLE_DISCONNECT_SECONDS,
    EFFECT_PRESETS,
    MAX_PRESET,
    MODE_COLOR,
    MODE_PRESET,
    NOTIFY_CHARACTERISTIC_UUID,
)
from .curtain_protocol import (
    builtin_picture,
    clock_sync,
    decode_control_reply,
    flip_query,
    group_assign,
    group_release,
    is_bsl78a,
    music_command,
    palette_command,
    remote_query,
    static_apply,
    static_begin,
    static_commit,
    static_data_packets,
    static_final,
    static_init,
    static_prepare,
    text_activate,
    text_config,
    text_payload,
    text_setup,
)
from .curtain_protocol import (
    flip as build_flip,
)
from .curtain_protocol import (
    frame as frame_curtain,
)
from .curtain_protocol import (
    remote as build_remote,
)
from .diy_controls import build_playback_commands, decode_device_info, decode_status
from .native import NativeControls
from .native_capabilities import decode_extensions
from .native_effects import decode_music_status, decode_scene_speed
from .native_timers import build_clock_sync
from .pixel_protocol import (
    PIXEL_COUNT,
    PIXEL_OFF,
    SUPPORTED_CURTAIN_DIMENSIONS,
    build_d0_packet,
    build_draw_mode_packet,
    build_packet,
    curtain_dimensions,
    expected_da_packet_lengths,
    is_supported_diy_curtain,
    iter_pixel_update_packets,
    rgb_to_pixel_byte,
    row_major_frame_to_updates,
    validate_color_byte,
)
from .string_protocol import (
    MIN_PIXELS_PER_PACKET,
    STORED_PICTURE_SCENE,
    StringPattern,
    build_upload_sequence,
    is_string_profile,
    pixels_per_packet,
)

_LOGGER = logging.getLogger(__name__)

PATCH_VERSION = "2.5.1"
PIXEL_WRITE_DELAY = 0.30  # Capture: successive DA writes 298..309 ms apart.
DRAW_MODE_SETTLE_DELAY = 0.25  # Capture: D0(00) to first DA = 250.990 ms.
CACHE_REFRESH_SETTLE_DELAY = 1.5  # Allow peripheral/proxy to resume advertising after disconnect.
SLOT_EVICTION_SETTLE_DELAY = 0.4  # Allow ESPHome proxy to finish teardown before next link.
CACHED_CONNECT_TIMEOUT = 30.0  # Allow the connector's 20s connection timeout plus setup.
UNCACHED_CONNECT_TIMEOUT = 45.0  # Uncached GATT discovery over ESPHome proxies needs extra margin.
GATT_WRITE_TIMEOUT = 10.0
REQUIRED_DA_BYTES = 242  # AA DA EE 01 + 79 indexed triplets + checksum
REQUIRED_ATT_MTU = REQUIRED_DA_BYTES + 3
# Captured BSL78A static transfer uses 95-byte DA packets, not the legacy 242-byte path.
REQUIRED_STATIC_DA_BYTES = 95
REQUIRED_STATIC_ATT_MTU = REQUIRED_STATIC_DA_BYTES + 3
STATIC_DA_DELAY = 0.05  # Captured DA writes were 50..100 ms apart.
MAX_CONCURRENT_CONNECTIONS = 2
# In-step multi-curtain animations (see set_two_picture_animations_in_step).
IN_STEP_DELAY = 0.10  # After the clock and group-place writes.
IN_STEP_STILL_DELAY = 0.30  # Still picture shown briefly before the animation restarts.
IN_STEP_PLAYBACK_DELAY = 0.20  # Same pacing as set_diy_playback.
IN_STEP_START_MARGIN = 0.005
IN_STEP_LONG_PACKET = 100  # Picture packets: restart the shared timeline after each one.
# Cmd 20 exactly as the official app wrote it when it took a curtain out of an "Extend"
# group (HCI capture): group index 0 of 1, LED offset 0. A curtain left at index 1 of an
# Extend group (LED offset 400) shows nothing of a 400-pixel DIY picture.
GROUP_ALONE_PACKET = bytes.fromhex("aa200700010100000320f6")
_ACTIVITY_SEQ = itertools.count(1)


class InStepUploadUnavailable(RuntimeError):
    """Curtains cannot be served in step; raised before any write to any of them."""


class _CommandLock(asyncio.Lock):
    """Serialize commands on one device and wake slot waiters when released."""

    def __init__(self, on_acquire: Callable[[], None], on_release: Callable[[], None]) -> None:
        super().__init__()
        self._on_acquire = on_acquire
        self._on_release = on_release

    async def acquire(self) -> bool:
        result = await super().acquire()
        self._on_acquire()
        return result

    def release(self) -> None:
        super().release()
        self._on_release()


class HelloFairyConnectionPool:
    """Share limited BLE adapter/proxy connection slots across configured lights."""

    def __init__(self, max_connections: int = MAX_CONCURRENT_CONNECTIONS) -> None:
        if max_connections < 1:
            raise ValueError("max_connections must be >= 1")
        self.max_connections = max_connections
        self._apis: weakref.WeakSet[HelloFairyAPI] = weakref.WeakSet()
        self._connecting: set[HelloFairyAPI] = set()
        self._slot_lock = asyncio.Lock()
        self._changed = asyncio.Event()

    def register(self, api: HelloFairyAPI) -> None:
        self._apis.add(api)

    def unregister(self, api: HelloFairyAPI) -> None:
        self._apis.discard(api)
        self._connecting.discard(api)
        self._changed.set()

    def notify_changed(self) -> None:
        self._changed.set()

    def _active_peers(self, requester: HelloFairyAPI) -> list[HelloFairyAPI]:
        return [
            peer
            for peer in list(self._apis)
            if peer is not requester
            and (
                peer in self._connecting
                or peer.has_active_connection
                or peer._cleanup_pending is not None
            )
        ]

    async def acquire_slot(self, requester: HelloFairyAPI, *, timeout: float = 20.0) -> None:
        """Ensure an active BLE slot is free, evicting the LRU idle peer when needed."""
        self.register(requester)
        async with self._slot_lock:
            deadline = asyncio.get_running_loop().time() + timeout
            while True:
                # Clear before inspecting peers so concurrent releases are never missed.
                self._changed.clear()
                peers = self._active_peers(requester)
                if len(peers) < self.max_connections:
                    self._connecting.add(requester)
                    return

                candidates = sorted(
                    (
                        peer
                        for peer in peers
                        if peer not in self._connecting and peer.is_idle_for_eviction
                    ),
                    key=lambda peer: (peer._last_used, peer._last_used_seq),
                )
                evicted = False
                for peer in candidates:
                    try:
                        if await peer.disconnect_if_idle():
                            evicted = True
                            if len(self._active_peers(requester)) < self.max_connections:
                                await asyncio.sleep(SLOT_EVICTION_SETTLE_DELAY)
                                self._connecting.add(requester)
                                return
                    except (BleakError, TimeoutError) as err:
                        _LOGGER.debug(
                            "BLE slot eviction disconnect failed for %s: %s", peer.address, err
                        )

                if len(self._active_peers(requester)) < self.max_connections:
                    if evicted:
                        await asyncio.sleep(SLOT_EVICTION_SETTLE_DELAY)
                    self._connecting.add(requester)
                    return
                if evicted:
                    continue

                remaining = deadline - asyncio.get_running_loop().time()
                if remaining <= 0:
                    _LOGGER.debug(
                        "BLE slot wait timed out for %s with %d active peers; attempting connect anyway",
                        requester.address,
                        len(peers),
                    )
                    self._connecting.add(requester)
                    return

                try:
                    await asyncio.wait_for(self._changed.wait(), timeout=min(remaining, 1.0))
                except TimeoutError:
                    pass

    def release_connecting(self, requester: HelloFairyAPI) -> None:
        self._connecting.discard(requester)
        self._changed.set()


class HelloFairyAPI(NativeControls):
    """Hello Fairy BLE API implementation based on protocol from esphome fairy.yaml."""

    def __init__(
        self,
        ble_device: BLEDevice | None,
        update_callback: Callable[[], None],
        *,
        connection_pool: HelloFairyConnectionPool | None = None,
        ble_device_callback: Callable[[], BLEDevice | None] | None = None,
        idle_disconnect_seconds: float = DEFAULT_IDLE_DISCONNECT_SECONDS,
        device_info_callback: Callable[[dict], None] | None = None,
    ) -> None:
        """Initialize Hello Fairy API.

        Args:
            ble_device: The BLE device to connect to, if already discovered
            update_callback: Callback function for device state updates
            connection_pool: Optional shared BLE connection slot pool
            ble_device_callback: Optional callback returning the best connectable BLEDevice
            idle_disconnect_seconds: Seconds of inactivity before closing BLE link (0 disables)
            device_info_callback: Called with each device profile the light reports
        """
        self._device_info_callback = device_info_callback
        self._ble_device = ble_device
        self._ble_device_callback = ble_device_callback
        self._client: BleakClient | None = None
        self._diy_transfer_client: BleakClient | None = None
        self._verified_diy_client: BleakClient | None = None
        self._verified_diy_source: str | None = None
        # Retain a client whose teardown failed, so a later command cannot
        # silently open another connection while the old one is unaccounted for.
        self._cleanup_pending: BleakClient | None = None
        self._connection_pool = connection_pool
        self._idle_disconnect_seconds: float = max(0.0, float(idle_disconnect_seconds))
        self._idle_disconnect_handle: asyncio.TimerHandle | None = None
        self._idle_disconnect_task: asyncio.Task[None] | None = None
        self._last_used: float = 0.0
        self._last_used_seq: int = 0
        _LOGGER.info("Hello Fairy API %s loaded", PATCH_VERSION)
        self._update_callback = update_callback

        # Serialize GATT writes. This is especially important for full-frame DIY
        # uploads, which consist of many DA writes and must not be interleaved
        # with power/color/preset commands.
        self._command_lock = _CommandLock(self._on_command_acquired, self._on_command_released)
        if connection_pool is not None:
            connection_pool.register(self)
        self._init_native()
        self._last_upload: dict | None = None
        self._last_playback: dict | None = None
        self._reported_status: dict | None = None
        self._device_info: dict | None = None
        self._info_client: BleakClient | None = None
        self._info_event = asyncio.Event()
        self._status_event = asyncio.Event()
        self._ack_event = asyncio.Event()
        self._ack_event.set()
        self._expected_ack_cmd: int | None = None
        # Tracks whether this API instance has successfully entered DIY mode.
        self._in_draw_mode = False
        # Deterministic local frame buffer: the Android app uploads an entire
        # frame before its D0 finish/apply sequence. Initial state is ALL OFF.
        self._diy_frame: list[int] = [PIXEL_OFF] * PIXEL_COUNT

        # Device state
        self.state: bool | None = None
        self.brightness: int | None = None  # 0-100
        self.color: tuple[int, int, int] | None = None  # RGB (0-255)
        self.hsv: tuple[int, int, int] | None = None  # H(0-359), S(0-100), V(0-100)
        self.current_preset: int | None = None
        self.current_speed: int | None = None
        self.mode: int | None = None  # 1=color, 2=preset, 3=music
        self.available_effects = list(EFFECT_PRESETS.keys())
        # Requested-only values for write-only curtain controls. They are never
        # presented as device-confirmed state.
        self.requested_flip: bool | None = None
        self.requested_remote: bool | None = None
        self.flip_enabled: bool | None = None
        self.remote_enabled: bool | None = None
        self._flip_event = asyncio.Event()
        self._remote_event = asyncio.Event()
        self.requested_picture: dict | None = None
        self.requested_native_text: dict | None = None
        self._last_static_upload: dict | None = None
        self.native_group: dict | None = None
        # Name of the saved string pattern HA last uploaded, while it is still showing.
        self.current_pattern: str | None = None
        # Last string pattern HA uploaded (for brightness changes while it shows).
        self._last_string_pattern: tuple[str | None, StringPattern] | None = None
        # True while the DIY picture on a string light is the one HA last uploaded.
        self._ha_owns_string_pattern = False

    @property
    def address(self):
        return self._ble_device.address if self._ble_device else None

    @property
    def curtain_profile_captured(self) -> bool:
        """True when the active link reported the captured BSL78A profile."""
        return is_bsl78a(self._device_info)

    @property
    def curtain_dimensions(self) -> tuple[int, int]:
        """Return (columns, rows) for this curtain, defaulting to 20x20."""
        return curtain_dimensions(self._device_info)

    @staticmethod
    def _dimensions_for_pixel_count(count: int) -> tuple[int, int]:
        for width, height in SUPPORTED_CURTAIN_DIMENSIONS:
            if width * height == count:
                return (width, height)
        supported = ", ".join(str(w * h) for w, h in sorted(SUPPORTED_CURTAIN_DIMENSIONS))
        raise ValueError(f"frame must contain {supported} pixels")

    @property
    def is_discovered(self) -> bool:
        """Return True if the BLE device has been seen."""
        return self._ble_device is not None

    @property
    def has_active_connection(self) -> bool:
        """Return True when this API holds a live connected BLE client."""
        return bool(self._client is not None and self._client.is_connected)

    @property
    def is_idle_for_eviction(self) -> bool:
        """Return True when connected and not executing a command or DIY transfer."""
        return bool(
            self.has_active_connection
            and not self._command_lock.locked()
            and self._diy_transfer_client is None
        )

    @property
    def idle_disconnect_seconds(self) -> float:
        """Return configured idle BLE disconnect delay in seconds (0 disables)."""
        return self._idle_disconnect_seconds

    def _cancel_idle_disconnect_timer(self) -> None:
        if self._idle_disconnect_handle is not None:
            self._idle_disconnect_handle.cancel()
            self._idle_disconnect_handle = None

    def _on_command_acquired(self) -> None:
        self._cancel_idle_disconnect_timer()

    def _schedule_idle_disconnect(self) -> None:
        self._cancel_idle_disconnect_timer()
        if (
            self._idle_disconnect_seconds <= 0
            or not self.has_active_connection
            or self._command_lock.locked()
            or self._diy_transfer_client is not None
        ):
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        self._idle_disconnect_handle = loop.call_later(
            self._idle_disconnect_seconds, self._start_idle_disconnect_task
        )

    def _start_idle_disconnect_task(self) -> None:
        self._idle_disconnect_handle = None
        if not self.is_idle_for_eviction or (
            self._idle_disconnect_task is not None and not self._idle_disconnect_task.done()
        ):
            return
        self._idle_disconnect_task = asyncio.create_task(self._run_idle_disconnect())

    async def _run_idle_disconnect(self) -> None:
        try:
            if await self.disconnect_if_idle():
                _LOGGER.debug(
                    "%s idle BLE disconnect completed after %.1fs for %s",
                    PATCH_VERSION,
                    self._idle_disconnect_seconds,
                    self.address,
                )
        except (BleakError, TimeoutError) as err:
            _LOGGER.debug("Idle BLE disconnect failed for %s: %s", self.address, err)
        finally:
            if self._idle_disconnect_task is asyncio.current_task():
                self._idle_disconnect_task = None

    def _touch_used(self) -> None:
        self._last_used = time.monotonic()
        self._last_used_seq = next(_ACTIVITY_SEQ)

    def _on_command_released(self) -> None:
        if self.has_active_connection:
            self._touch_used()
            self._schedule_idle_disconnect()
        else:
            self._cancel_idle_disconnect_timer()
        if self._connection_pool is not None:
            self._connection_pool.notify_changed()

    async def disconnect_if_idle(self) -> bool:
        """Disconnect this link only if currently idle; never block waiting for lock."""
        if not self.is_idle_for_eviction:
            return False
        try:
            async with asyncio.timeout(0):
                await self._command_lock.acquire()
        except TimeoutError:
            return False
        try:
            if not self.has_active_connection or self._diy_transfer_client is not None:
                return False
            _LOGGER.debug("%s releasing idle BLE slot for %s", PATCH_VERSION, self.address)
            await self._disconnect_transport_locked()
            return True
        finally:
            self._command_lock.release()

    def set_ble_device(self, ble_device: BLEDevice) -> None:
        """Update the BLE device once it has been (re)discovered."""
        self._ble_device = ble_device

    def _refresh_ble_device(self) -> BLEDevice | None:
        """Refresh the cached BLEDevice from the integration callback when available."""
        if self._ble_device_callback is not None:
            fresh = self._ble_device_callback()
            if fresh is not None:
                self._ble_device = fresh
        return self._ble_device

    async def _ensure_connected(self) -> None:
        """Ensure we have a connected BLE client."""
        if self._refresh_ble_device() is None:
            raise ConnectionError("Hello Fairy device has not been discovered yet")
        if self._client is None or not self._client.is_connected:
            await self._connect()

    def _reset_connection_state(self) -> None:
        """Invalidate state tied to one transport without unpinning an active upload."""
        self._cancel_idle_disconnect_timer()
        self._client = None
        self._verified_diy_client = None
        self._verified_diy_source = None
        self._info_client = None
        self._reset_native_session()
        self._in_draw_mode = False

    def _disconnected(self, client: BleakClient) -> None:
        """Release only the disconnected client's state and wake slot waiters."""
        if self._client is client:
            self._reset_connection_state()
        if self._cleanup_pending is client:
            self._cleanup_pending = None
        if self._connection_pool is not None:
            self._connection_pool.notify_changed()

    async def _disconnect_transport_locked(self) -> None:
        """Invalidate verification and release the owned client, even after setup failure."""
        client = self._client if self._client is not None else self._cleanup_pending
        self._reset_connection_state()
        try:
            if client is None:
                return
            self._cleanup_pending = client
            if client.is_connected:
                try:
                    async with asyncio.timeout(10):
                        await client.disconnect()
                except BleakError, TimeoutError:
                    if client.is_connected:
                        raise
                    _LOGGER.debug(
                        "BLE cleanup raised for %s but the link is disconnected",
                        self.address,
                        exc_info=True,
                    )
            self._cleanup_pending = None
        finally:
            if self._connection_pool is not None:
                self._connection_pool.notify_changed()

    async def _connect(self, *, use_services_cache: bool = True) -> None:
        """Retry setup only, before the caller can issue any device commands.

        Each attempt owns cleanup. Never retry an image, ACK timeout or capacity
        rejection here. All callers already hold the command lock.
        """
        for attempt in range(1, 4):
            try:
                if self._connection_pool is not None:
                    await self._connection_pool.acquire_slot(self)
                try:
                    connect_timeout = (
                        CACHED_CONNECT_TIMEOUT if use_services_cache else UNCACHED_CONNECT_TIMEOUT
                    )
                    async with asyncio.timeout(connect_timeout):
                        await self._connect_once(use_services_cache=use_services_cache)
                finally:
                    if self._connection_pool is not None:
                        self._connection_pool.release_connecting(self)
            except (ConnectionError, TimeoutError) as err:
                # _connect_once wraps BLE/timeout failures. Programming errors,
                # failed teardown and cancellation must not be retried.
                recoverable = isinstance(err, TimeoutError) or isinstance(
                    err.__cause__, (BleakError, TimeoutError)
                )
                detail = str(err) or type(err).__name__
                if (
                    not recoverable
                    or self._cleanup_pending is not None
                    or self._client is not None
                    or attempt == 3
                ):
                    _LOGGER.warning(
                        "%s connection setup stopped for %s after %d attempt(s); "
                        "cleanup_pending=%s: %s",
                        PATCH_VERSION,
                        self.address,
                        attempt,
                        self._cleanup_pending is not None,
                        detail,
                    )
                    if recoverable and attempt == 3:
                        raise ConnectionError(
                            f"Hello Fairy connection setup failed after 3 attempts "
                            f"at {self.address}: {detail}"
                        ) from err
                    raise
                delay = 2.0 * attempt
                _LOGGER.debug(
                    "%s connection setup attempt %d/3 failed for %s; "
                    "retrying in %.1fs before device commands: %s",
                    PATCH_VERSION,
                    attempt,
                    self.address,
                    delay,
                    detail,
                )
                await asyncio.sleep(delay)
            else:
                if attempt > 1:
                    _LOGGER.debug(
                        "%s connection setup recovered for %s on attempt %d/3",
                        PATCH_VERSION,
                        self.address,
                        attempt,
                    )
                return

    async def _connect_once(self, *, use_services_cache: bool = True) -> None:
        ble_device = self._refresh_ble_device()
        if ble_device is None:
            raise ConnectionError("Hello Fairy device has not been discovered yet")
        if self._client is not None or self._cleanup_pending is not None:
            try:
                await self._disconnect_transport_locked()
            except (BleakError, TimeoutError) as err:
                raise ConnectionError(
                    f"Previous Hello Fairy connection at {self.address} could not be released; "
                    "no replacement connection or device commands attempted"
                ) from err
        self._verified_diy_client = None
        self._verified_diy_source = None
        self._info_client = None
        stage = "BLE connect"
        try:
            # Use bleak_retry_connector for robust connection handling
            connect_kwargs: dict[str, Any] = {
                "use_services_cache": use_services_cache,
                "max_attempts": 1,
                "disconnected_callback": self._disconnected,
            }
            if self._ble_device_callback is not None:
                connect_kwargs["ble_device_callback"] = self._ble_device_callback
            self._client = await bleak_retry_connector.establish_connection(
                BleakClient,
                ble_device,
                ble_device.address,
                **connect_kwargs,
            )
            # Start notifications for status updates
            stage = "notification subscription"
            subscribed_client = self._client

            async def notification(sender, data):
                # A queued reply from a released link must never grant a
                # capability or satisfy a waiter on its replacement connection.
                if self._client is subscribed_client and subscribed_client.is_connected:
                    await self._handle_notification(sender, data)

            await subscribed_client.start_notify(NOTIFY_CHARACTERISTIC_UUID, notification)
            if self._client is not subscribed_client or not subscribed_client.is_connected:
                raise BleakError("Disconnected during notification subscription")
            self._touch_used()
            if not self._command_lock.locked():
                self._schedule_idle_disconnect()
        except asyncio.CancelledError:
            if self._client is not None:
                try:
                    await self._disconnect_transport_locked()
                except Exception:
                    _LOGGER.warning(
                        "%s cancelled setup cleanup failed for %s",
                        PATCH_VERSION,
                        self.address,
                        exc_info=True,
                    )
            raise
        except Exception as err:
            cleanup_failed = False
            if self._client is not None:
                try:
                    await self._disconnect_transport_locked()
                except Exception:
                    cleanup_failed = True
                    _LOGGER.warning(
                        "%s failed setup cleanup remains pending for %s",
                        PATCH_VERSION,
                        self.address,
                        exc_info=True,
                    )
            _LOGGER.debug(
                "%s connection failed at %s for %s; no image packets sent; cleanup_pending=%s",
                PATCH_VERSION,
                stage,
                self.address,
                cleanup_failed,
            )
            if isinstance(err, (BleakError, TimeoutError)):
                detail = str(err) or type(err).__name__
                raise ConnectionError(
                    f"Failed to connect to Hello Fairy device at {self.address} "
                    f"during {stage}: {detail}"
                    + ("; connection cleanup remains pending" if cleanup_failed else "")
                ) from err
            raise

    @staticmethod
    def _calculate_checksum(data: Sequence[int]) -> int:
        """Calculate simple sum checksum for Hello Fairy protocol."""
        return sum(data) % 256

    async def _write_packet_locked(self, packet: bytes, *, expect_ack: bool = False) -> None:
        """Write one already-framed packet while caller holds _command_lock."""
        if self._diy_transfer_client is not None:
            if self._client is not self._diy_transfer_client or not self._client.is_connected:
                raise ConnectionError(
                    "DIY connection lost; transfer aborted without reconnect/replay"
                )
        else:
            await self._ensure_connected()
        assert self._client is not None

        if expect_ack:
            self._expected_ack_cmd = packet[1]
            self._ack_event.clear()

        try:
            _LOGGER.debug("Sending packet: %s", packet.hex(" "))
            async with asyncio.timeout(GATT_WRITE_TIMEOUT):
                await self._client.write_gatt_char(
                    COMMAND_CHARACTERISTIC_UUID, packet, response=False
                )
            if expect_ack:
                # Wait for ACK response
                try:
                    await asyncio.wait_for(self._ack_event.wait(), timeout=5.0)
                except TimeoutError as err:
                    raise TimeoutError(
                        f"No ACK received for command 0x{packet[1]:02x} after 5 seconds"
                    ) from err
        except BleakError, TimeoutError, asyncio.CancelledError:
            try:
                await self._disconnect_transport_locked()
            except BleakError, TimeoutError:
                _LOGGER.warning(
                    "Failed command cleanup remains pending for %s",
                    self.address,
                    exc_info=True,
                )
            raise
        finally:
            if expect_ack:
                self._expected_ack_cmd = None

    async def _read_device_info_best_effort_locked(self) -> None:
        """Identify the profile on this connection using only safe info queries.

        The captured BSL78A profile answers the BB query. Legacy devices
        use the additive query. On reconnect, try the last known framing first.
        """
        if self._client is None or not self._client.is_connected:
            await self._ensure_connected()
        if self._info_client is self._client:
            return
        captured_query = bytes.fromhex("aa0000bb")
        legacy_query = build_packet(0x00, [])
        queries = (
            (captured_query, legacy_query)
            if is_bsl78a(self._device_info)
            else (legacy_query, captured_query)
        )
        for packet in queries:
            self._info_event.clear()
            await self._write_packet_locked(packet, expect_ack=False)
            try:
                await asyncio.wait_for(self._info_event.wait(), timeout=2.0)
            except TimeoutError:
                continue
            return
        # No reply: leave the profile unknown so legacy framing remains the
        # conservative fallback for ordinary controls.

    async def _send_command(self, command: list[int], expect_ack: bool = True) -> None:
        """Send an existing AA-prefixed command, optionally waiting for its ACK."""
        async with self._command_lock:
            await self._read_device_info_best_effort_locked()
            captured = is_bsl78a(self._device_info)
            if captured and self._info_client is not self._client:
                raise RuntimeError("The BSL78A profile could not be verified on this connection")
            packet = frame_curtain(command, bsl78a=captured)
            await self._write_packet_locked(packet, expect_ack=expect_ack)

    async def _require_captured_curtain_locked(self) -> None:
        await self._read_device_info_best_effort_locked()
        if self._info_client is not self._client or not is_bsl78a(self._device_info):
            raise ValueError("This action requires the captured BSL78A / 4.5.1 profile")

    async def _send_curtain_command(self, command: list[int], *, expect_ack: bool = True) -> None:
        """Send a captured curtain command, gated to the exact BSL78A profile."""
        async with self._command_lock:
            await self._require_captured_curtain_locked()
            packet = frame_curtain(command, bsl78a=True)
            await self._write_packet_locked(packet, expect_ack=expect_ack)

    async def _handle_notification(self, characteristic: BleakGATTCharacteristic, data: bytearray):
        """Handle notifications from Hello Fairy device."""
        _LOGGER.debug("Received notification: %s", bytes(data).hex(" "))

        if len(data) == 4 and (
            data[0] == CMD_PREFIX and data[2] == 0 and data[3] == self._calculate_checksum(data[:3])
        ):
            # Existing controllers ACK power as AA 02 00 AC and color/preset as
            # AA 03 00 AD. Only satisfy the waiter when the ACK command matches,
            # so a delayed DIY notification cannot release an unrelated command.
            ack_cmd = data[1]
            _LOGGER.debug("Received ACK for command 0x%02x", ack_cmd)
            if self._expected_ack_cmd is None or ack_cmd == self._expected_ack_cmd:
                self._ack_event.set()
            self._update_callback()
            return

        raw = bytes(data)
        if len(raw) == 5:
            flip_state = decode_control_reply(raw, 0xE0)
            if flip_state is not None:
                self.flip_enabled = flip_state
                self._flip_event.set()
                self._update_callback()
                return
            remote_state = decode_control_reply(raw, 0x0F)
            if remote_state is not None:
                self.remote_enabled = remote_state
                self._remote_event.set()
                self._update_callback()
                return

        if self._handle_native_notification(raw):
            return
        speed = decode_scene_speed(raw)
        if speed is not None:
            self.current_speed = speed
            self._update_callback()
            return
        info = decode_device_info(raw)
        if info is not None:
            if self._native_client is not self._client:
                self._reset_native_session()
                self._native_client = self._client
            self._device_info = info
            if is_supported_diy_curtain(info) and len(self._diy_frame) != info["led_count"]:
                self._diy_frame = [PIXEL_OFF] * info["led_count"]
            self._native_extensions = decode_extensions(raw)
            self._info_client = self._client
            self._info_event.set()
            if self._device_info_callback is not None:
                self._device_info_callback(dict(info))
            return
        info = self._device_info or {}
        curtain_units = self._info_client is self._client and is_supported_diy_curtain(info)
        string_units = self._info_client is self._client and is_string_profile(info)
        # Preserve legacy device scaling unless this exact link reported the
        # known curtain profile or a supported string profile. Both report
        # scene brightness in percent. Studio and the HA entity share this decoder.
        report = decode_status(raw, scene_divisor=1 if curtain_units or string_units else 10)
        if report is None:
            return
        music = decode_music_status(raw)
        if report.get("mode") == 3 and curtain_units and music is None:
            return
        if music is not None:
            report.update(music)
        report["received_at"] = dt_util.utcnow().isoformat()
        self._reported_status = report
        self._status_event.set()
        self.state = report["power"]
        self.mode = report["mode"]
        if "brightness_percent" in report:
            self.brightness = round(report["brightness_percent"])
        # Parse mode and color/preset data
        if self.mode == MODE_COLOR and "hue" in report:  # HSV color mode
            h, saturation, value = (
                report["hue"],
                report["saturation_raw"] / 10,
                report["brightness_raw"] / 10,
            )
            self.hsv = (h, round(saturation), round(value))
            self.color = tuple(
                round(c * 255) for c in colorsys.hsv_to_rgb(h / 360, saturation / 100, value / 100)
            )
            self.current_preset = None
        elif self.mode == MODE_PRESET:  # Preset mode
            scene = report.get("scene")
            if (
                self.current_preset is None
                or scene == STORED_PICTURE_SCENE
                or self.current_preset == STORED_PICTURE_SCENE
                or (
                    not curtain_units
                    and (
                        self.current_preset <= 58
                        or (self._client is not None and self._info_client is self._client)
                    )
                )
            ):
                self.current_preset = scene
            self.color = None
            self.hsv = None
        else:
            self.current_preset = None
        if self.mode != MODE_PRESET or self.current_preset != STORED_PICTURE_SCENE:
            # Remote, app or preset replaced the DIY picture HA uploaded.
            self._release_string_pattern()
        self._update_callback()

    def reset_reported_status(self) -> None:
        """Drop cached device reports so a new power-on is not skipped."""
        self.state = None
        self.mode = None
        self.brightness = None
        self.color = None
        self.hsv = None
        self.current_preset = None
        self._reported_status = None
        self._status_event.clear()

    async def set_power(self, state: bool, *, force: bool = False):
        """Turn Hello Fairy lights on/off; force bypasses the cached-state guard."""
        if self.state == state and not force:
            return
        # A group power-on must reach every member even when a stale report
        # says it is already on. Reset the cached report before the write.
        if force and state:
            self.reset_reported_status()

        command = [CMD_PREFIX, CMD_POWER, 0x01, 0x01 if state else 0x00]
        await self._send_command(command)

        # Update state immediately after successful ACK
        self.state = state
        self._in_draw_mode = False
        if not state:
            # If turning off, clear color/brightness state; keep current_preset for UI/RestoreEntity.
            self.brightness = None
            self.color = None
            self.hsv = None
            self.mode = None

    def _release_string_pattern(self) -> None:
        """Something other than HA's string pattern upload now controls the lights."""
        self.current_pattern = None
        self._ha_owns_string_pattern = False

    async def set_color_hsv(self, h: int, s: int, v: int):
        """Set color using HSV values.

        Args:
            h: 0-359 degrees
            s: 0-100 percent
            v: 0-100 percent
        """
        if not self.state:
            await self.set_power(True)
            await asyncio.sleep(0.1)  # Wait for power on

        # Ensure we're in the right ranges
        h = max(0, min(359, h))
        s = max(0, min(100, s))
        v = max(0, min(100, v))

        command = [
            CMD_PREFIX,
            CMD_COLOR_PRESET,
            0x07,
            MODE_COLOR,
            h >> 8,
            h & 0xFF,  # H (2 bytes)
            (s * 10) >> 8,
            (s * 10) & 0xFF,  # S (2 bytes, 0-1000)
            (v * 10) >> 8,
            (v * 10) & 0xFF,  # V (2 bytes, 0-1000)
        ]
        await self._send_command(command)

        # Update state immediately after successful ACK
        self.hsv = (h, s, v)
        self.brightness = v
        self.mode = MODE_COLOR
        self._in_draw_mode = False
        self.current_preset = None
        self._release_string_pattern()
        # Convert HSV to RGB for Home Assistant
        r, g, b = colorsys.hsv_to_rgb(h / 360, s / 100, v / 100)
        self.color = (int(r * 255), int(g * 255), int(b * 255))

    async def set_color_rgb(self, r: int, g: int, b: int, *, brightness: int | None = None):
        """Set color using RGB values (0-255)."""
        # Convert RGB to HSV
        h, s, v = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)
        h_deg = int(h * 360)
        s_pct = int(s * 100)
        if brightness is not None:
            v_pct = brightness
        else:
            v_pct = (
                int(v * 100) if v > 0 else (self.brightness if self.brightness is not None else 50)
            )  # Maintain brightness
        await self.set_color_hsv(h_deg, s_pct, v_pct)

    async def set_brightness(self, brightness: int):
        """Set brightness (0-100)."""
        if not self.state:
            return

        brightness = max(0, min(100, brightness))
        if (
            self.mode == MODE_PRESET
            and self.current_preset == STORED_PICTURE_SCENE
            and await self._is_string_light()
        ):
            # A DIY picture is showing on a string light; the preset command would
            # replace it, so re-upload HA's own pattern at the new brightness.
            last = self._last_string_pattern
            if last is None or not self._ha_owns_string_pattern:
                raise RuntimeError(
                    "A custom pattern from the Hello Fairy app is showing; its brightness "
                    "can only be changed from the app or remote"
                )
            name, pattern = last
            await self.set_string_pattern(
                StringPattern(
                    colors=pattern.colors,
                    fill=pattern.fill,
                    motion=pattern.motion,
                    speed=pattern.speed,
                    brightness=brightness,
                ),
                name=name,
            )
        elif self.mode == MODE_PRESET and self.current_preset is not None:
            await self.set_preset(self.current_preset, brightness=brightness)
        elif self.hsv:
            # Update current color with new brightness
            h, s, _ = self.hsv
            await self.set_color_hsv(h, s, brightness)
        else:
            # If no color set, use white
            await self.set_color_hsv(0, 0, brightness)

    async def _is_string_light(self) -> bool:
        """Whether this is a string light, reading the device type if this link hasn't yet.

        Curtains showing a Studio picture also report scene 201; only string lights
        need their DIY picture re-uploaded instead of the preset command.
        """
        if self._device_info is None:
            try:
                async with self._command_lock:
                    await self._ensure_connected()
                    await self._read_device_info_locked()
            except (RuntimeError, BleakError, TimeoutError, ConnectionError) as err:
                _LOGGER.debug("Device type unknown for %s: %s", self.address, err)
        return is_string_profile(self._device_info)

    async def set_preset(self, preset: int, *, brightness: int | None = None):
        """Set preset effect (1-130)."""
        if not self.state:
            await self.set_power(True)
            await asyncio.sleep(0.1)

        preset = max(1, min(MAX_PRESET, preset))
        target_brightness = (
            max(0, min(100, brightness))
            if brightness is not None
            else (self.brightness if self.brightness is not None else 50)
        )

        command = [
            CMD_PREFIX,
            CMD_COLOR_PRESET,
            0x04,
            MODE_PRESET,
            preset,
            (target_brightness * 10) >> 8,
            (target_brightness * 10) & 0xFF,
        ]
        await self._send_command(command)

        # Update state immediately after successful ACK
        self.current_preset = preset
        self.brightness = target_brightness
        self.mode = MODE_PRESET
        self._in_draw_mode = False
        # Clear color state when in preset mode
        self.color = None
        self.hsv = None
        self._release_string_pattern()
        self._update_callback()

    async def set_speed(self, speed: int) -> None:
        """Set preset speed (0-100)."""
        if not self.state:
            await self.set_power(True)
            await asyncio.sleep(0.1)

        speed = max(0, min(100, int(speed)))

        command = [CMD_PREFIX, CMD_SPEED, 0x01, speed]
        await self._send_command(command, expect_ack=False)

        # Update state immediately (command 0x0C does not emit a 4-byte ACK)
        self.current_speed = speed
        # 0x0C also sets the motion speed of a showing DIY string pattern; keep the
        # stored pattern in step so a later brightness re-upload keeps this speed.
        last = self._last_string_pattern
        if (
            last is not None
            and self._ha_owns_string_pattern
            and self.mode == MODE_PRESET
            and self.current_preset == STORED_PICTURE_SCENE
        ):
            self._last_string_pattern = (last[0], replace(last[1], speed=speed))
        self._update_callback()

    async def set_effect(self, effect_name: str, *, brightness: int | None = None):
        """Set effect by name."""
        if effect_name in EFFECT_PRESETS:
            # set_preset also releases a string pattern HA uploaded.
            await self.set_preset(EFFECT_PRESETS[effect_name], brightness=brightness)
        else:
            _LOGGER.warning("Unknown effect: %s", effect_name)

    # ---------------------------------------------------------------------
    # Captured BSL78A curtain controls (V1 scope)
    # ---------------------------------------------------------------------

    async def _query_control_locked(self, command: list[int], event: asyncio.Event) -> None:
        event.clear()
        packet = frame_curtain(command, bsl78a=True)
        await self._write_packet_locked(packet, expect_ack=False)
        try:
            await asyncio.wait_for(event.wait(), timeout=3.0)
        except TimeoutError as err:
            raise TimeoutError("Curtain did not answer the control query") from err

    async def query_flip(self) -> bool | None:
        """Read the current flip state with the captured `AA E0 00 BB` query."""
        async with self._command_lock:
            await self._require_captured_curtain_locked()
            await self._query_control_locked(flip_query(), self._flip_event)
        return self.flip_enabled

    async def query_remote(self) -> bool | None:
        """Read the current remote state with the captured `AA 0F 00 BB` query."""
        async with self._command_lock:
            await self._require_captured_curtain_locked()
            await self._query_control_locked(remote_query(), self._remote_event)
        return self.remote_enabled

    async def set_flip(self, enabled: bool) -> None:
        """Request image flip; the write echo is parsed as a state report."""
        await self._send_curtain_command(build_flip(enabled), expect_ack=False)
        self.requested_flip = bool(enabled)

    async def set_remote(self, enabled: bool) -> None:
        """Enable/disable the physical remote; the write echo is a state report."""
        await self._send_curtain_command(build_remote(enabled), expect_ack=False)
        self.requested_remote = bool(enabled)

    async def set_builtin_picture(
        self,
        primary: int,
        variant: int,
        speed: int,
        direction: int,
        brightness: int,
    ) -> None:
        """Send the complete captured D8/05 picture configuration.

        Every field is retransmitted together; there is no partial/speed-only
        command. Physical meaning of the numeric IDs still needs acceptance.
        """
        await self._send_curtain_command(
            builtin_picture(primary, variant, speed, direction, brightness),
            expect_ack=False,
        )
        self.requested_picture = {
            "primary": primary,
            "variant": variant,
            "speed": speed,
            "direction": direction,
            "brightness": brightness,
            "confirmed": False,
        }

    async def set_curtain_music(
        self,
        mode: int,
        sensitivity: int,
        brightness: int,
        hue: int,
        saturation: int,
        auto_color: bool,
    ) -> None:
        """Select a device-microphone music style on the captured profile."""
        await self._send_curtain_command(
            music_command(mode, sensitivity, brightness, hue, saturation, auto_color)
        )

    async def set_native_text(self, text: str, colour: tuple[int, int, int]) -> None:
        """Upload native device text using the captured four-command sequence.

        Only the D3 configuration has a captured acknowledgement. Text and
        activation are writes with no readback; success means all writes and
        the D3 acknowledgement completed, not that the glyphs were observed.
        """
        sequence = (
            text_setup(),
            text_config(colour),
            text_payload(text),
            text_activate(),
        )
        async with self._command_lock:
            await self._require_captured_curtain_locked()
            self._diy_transfer_client = self._client
            try:
                for command in sequence:
                    packet = frame_curtain(command, bsl78a=True)
                    await self._write_packet_locked(packet, expect_ack=command[1] == 0xD3)
            finally:
                self._diy_transfer_client = None
        self.requested_native_text = {
            "code_units": len(text),
            "colour": tuple(colour),
            "confirmed": False,
        }

    def _check_static_capacity_locked(self) -> str:
        """Check the exact HA-managed connection before any static write."""
        assert self._client is not None
        source = getattr(getattr(self._client, "_connected_scanner", None), "source", None)
        if source is None:
            raise RuntimeError(
                "Static upload preflight: active HA adapter/proxy source unavailable; no writes sent"
            )
        char = self._client.services.get_characteristic(COMMAND_CHARACTERISTIC_UUID)
        if char is None or "write-without-response" not in char.properties:
            raise RuntimeError("Static upload preflight: command characteristic unusable")
        try:
            mtu = self._client.mtu_size
            capacity = self._write_capacity_locked(char, mtu)
        except (AttributeError, NotImplementedError) as err:
            raise RuntimeError("Static upload preflight: transport capacity unavailable") from err
        if (
            not isinstance(mtu, int)
            or mtu < REQUIRED_STATIC_ATT_MTU
            or not isinstance(capacity, int)
            or capacity < REQUIRED_STATIC_DA_BYTES
        ):
            raise RuntimeError(
                f"Static upload blocked before D0/DA: mtu={mtu}, capacity={capacity}; "
                f"need MTU >= {REQUIRED_STATIC_ATT_MTU} and value >= {REQUIRED_STATIC_DA_BYTES}. "
                "No small-packet fallback and no speculative retry."
            )
        return source

    async def upload_static_frame(self, frame: Sequence[int]) -> None:
        """Upload one static 20x20 frame using the captured D0/A6/DA sequence.

        No animation is created. Every 400-address frame is written exactly
        once; an ambiguous failure is returned to the caller without replay.
        """
        data_packets = static_data_packets(frame)
        async with self._command_lock:
            await self._require_captured_curtain_locked()
            await self._acquire_real_mtu_locked()
            self._check_static_capacity_locked()
            self._diy_transfer_client = self._client
            try:
                control_sequence = (
                    palette_command(),
                    static_init(),
                    static_begin(),
                    static_prepare(),
                )
                for command in control_sequence:
                    # The A6 acknowledgement is five bytes and is not an ACK frame;
                    # it is never waited on. D0 ACKs are 4-byte checksummed frames.
                    expect_ack = command[1] != 0xA6
                    await self._write_packet_locked(
                        frame_curtain(command, bsl78a=True), expect_ack=expect_ack
                    )
                for packet in data_packets:
                    await self._write_packet_locked(
                        frame_curtain(packet, bsl78a=True), expect_ack=False
                    )
                    await asyncio.sleep(STATIC_DA_DELAY)
                for command in (static_commit(), static_apply(), palette_command(), static_final()):
                    expect_ack = command[1] != 0xA6
                    await self._write_packet_locked(
                        frame_curtain(command, bsl78a=True), expect_ack=expect_ack
                    )
            finally:
                self._diy_transfer_client = None
        self._last_static_upload = {
            "pixels": len(frame),
            "packets": len(data_packets),
            "confirmed": False,
        }

    async def sync_curtain_clock(
        self, epoch_seconds: int, *, sign: int = 0, offset_minutes: int = 0
    ) -> None:
        """Explicit clock synchronisation using the captured BSL78A frame."""
        await self._send_curtain_command(
            clock_sync(epoch_seconds, sign=sign, offset_minutes=offset_minutes)
        )

    async def configure_native_group(self, role: int, count: int = 2, flag: int = 1) -> None:
        """Configure this controller's native group role."""
        await self._send_curtain_command(group_assign(role, count, flag), expect_ack=True)
        self.native_group = {"role": role, "count": count, "flag": flag, "confirmed": False}

    async def release_native_group(self) -> None:
        """Leave the native group using the captured leave-group vector."""
        await self._send_curtain_command(group_release(), expect_ack=True)
        self.native_group = None

    # ---------------------------------------------------------------------
    # DIY / 20x20 curtain matrix support
    # ---------------------------------------------------------------------

    async def _enter_draw_mode_locked(self) -> None:
        """Enter drawing mode while holding the BLE command lock.

        DIY mode (D0) sends an ACK. Waiting for it is essential: the v0.1
        implementation sent D1 just 16 ms later, before the D0 ACK arrived.
        """
        if self._in_draw_mode:
            return
        await self._write_packet_locked(build_draw_mode_packet(), expect_ack=True)
        # Allow the controller to switch modes after emitting its D0 ACK.
        await asyncio.sleep(DRAW_MODE_SETTLE_DELAY)
        self._in_draw_mode = True
        _LOGGER.debug("DIY draw mode ready after D0 ACK")

    async def enter_draw_mode(self) -> None:
        """Put a 400-pixel curtain into DIY/drawing mode."""
        async with self._command_lock:
            await self._prepare_diy_locked()
            if not self.state:
                packet = frame_curtain(
                    [0xAA, 0x02, 0x01, 0x01], bsl78a=is_bsl78a(self._device_info)
                )
                await self._write_packet_locked(packet, expect_ack=True)
                self.state = True
                await asyncio.sleep(0.1)
            # Explicit request resets the mode even if our cache thinks it is set.
            self._in_draw_mode = False
            await self._enter_draw_mode_locked()

    async def _read_device_info_locked(self) -> None:
        """Read GetDeviceInfo once for this exact connection."""
        assert self._client is not None
        if self._info_client is self._client:
            return
        await self._read_device_info_best_effort_locked()
        if self._info_client is not self._client:
            raise RuntimeError(
                "Device capabilities could not be read; standard light controls remain available"
            )

    async def _verify_diy_device_locked(self) -> None:
        """Fail closed before sending model-specific writes to another device."""
        await self._read_device_info_locked()
        info = self._device_info or {}
        if not is_supported_diy_curtain(info):
            reported = (
                f"model={info.get('model')}, firmware={info.get('firmware')}, "
                f"led_count={info.get('led_count')}, columns={info.get('columns')}, "
                f"rows={info.get('rows')}, diy_type={info.get('diy_type')}"
            )
            _LOGGER.warning("DIY blocked for %s: reported %s", self.address, reported)
            raise RuntimeError(
                "DIY blocked: only a device-reported 400-LED 20x20 or 900-LED 30x30 DIY type 3 "
                f"curtain is supported (device reported {reported}); standard light controls remain available"
            )

    async def _acquire_real_mtu_locked(self) -> None:
        """Trigger BlueZ lazy MTU acquisition when the backend exposes _acquire_mtu."""
        target = self._client
        for _ in range(3):
            if target is None:
                break
            acquire = getattr(target, "_acquire_mtu", None)
            if callable(acquire):
                if getattr(target, "_mtu_size", None) is None:
                    try:
                        async with asyncio.timeout(5):
                            await acquire()
                    except Exception as err:
                        _LOGGER.debug("DIY preflight: _acquire_mtu failed: %s", err)
                return
            target = getattr(target, "_backend", None)

    def _write_capacity_locked(self, char: BleakGATTCharacteristic, mtu: int) -> int:
        """Resolve Bleak's 20-byte fallback only for a verified local BlueZ link."""
        capacity = char.max_write_without_response_size
        backend = getattr(self._client, "_backend", None)
        # BlueZ may omit the characteristic MTU property even when AcquireWrite
        # returned the negotiated MTU. Never infer a proxy's write limit from MTU.
        if (
            capacity == 20
            and type(backend).__module__ == "bleak.backends.bluezdbus.client"
            and type(backend).__name__ == "BleakClientBlueZDBus"
            and isinstance(mtu, int)
            and 23 < mtu <= 517
            and getattr(backend, "_mtu_size", None) == mtu
        ):
            capacity = min(mtu - 3, 512)
            _LOGGER.debug(
                "BlueZ reports 20 bytes for characteristic, using %d from acquired MTU %d",
                capacity,
                mtu,
            )
        return capacity

    def _check_diy_capacity_locked(self, *, fresh: bool) -> str:
        """Inspect the exact current connection; never infer capacity from an old client."""
        assert self._client is not None
        current_source = getattr(getattr(self._client, "_connected_scanner", None), "source", None)
        if current_source is None:
            raise RuntimeError(
                "DIY preflight: active HA adapter/proxy source unavailable; no DIY writes sent"
            )
        char = self._client.services.get_characteristic(COMMAND_CHARACTERISTIC_UUID)
        if char is None:
            raise RuntimeError("DIY preflight: command characteristic is missing")
        try:
            mtu = self._client.mtu_size
            capacity = self._write_capacity_locked(char, mtu)
        except (AttributeError, NotImplementedError) as err:
            raise RuntimeError(
                "DIY preflight: transport capacity unavailable; no DIY writes sent"
            ) from err
        backend = getattr(self._client, "_backend", None)
        backend_name = f"{type(backend).__module__}.{type(backend).__name__}"
        _LOGGER.debug(
            "%s DIY preflight address=%s backend=%s source=%s fresh_cache=%s connection=%s "
            "mtu=%s max_write_without_response=%s handle=0x%04x properties=%s "
            "required_value=%d required_mtu=%d",
            PATCH_VERSION,
            self.address,
            backend_name,
            current_source,
            fresh,
            "fresh" if fresh else "reused-verified",
            mtu,
            capacity,
            char.handle,
            char.properties,
            REQUIRED_DA_BYTES,
            REQUIRED_ATT_MTU,
        )
        if (
            "write-without-response" not in char.properties
            or not isinstance(mtu, int)
            or mtu < REQUIRED_ATT_MTU
            or not isinstance(capacity, int)
            or capacity < REQUIRED_DA_BYTES
        ):
            raise RuntimeError(
                f"{PATCH_VERSION}: DIY blocked before D0/DA: mtu={mtu}, "
                f"write_without_response={capacity}, properties={char.properties}; "
                f"need MTU >= {REQUIRED_ATT_MTU} and value >= {REQUIRED_DA_BYTES}. "
                "No small-packet fallback. A reported 23 may remain inconclusive; "
                "check uncached proxy negotiation logs or use a direct BLE adapter."
            )

        return current_source

    async def _prepare_diy_locked(self) -> None:
        """Verify a new connection once; reuse that exact live connection thereafter."""
        await self._ensure_connected()
        await self._verify_diy_device_locked()
        assert self._client is not None
        current_source = getattr(getattr(self._client, "_connected_scanner", None), "source", None)
        if self._verified_diy_client is self._client:
            if current_source != self._verified_diy_source:
                self._verified_diy_client = None
                self._verified_diy_source = None
                raise RuntimeError(
                    "DIY preflight: verified connection changed source; no DIY writes sent"
                )
            # No cache refresh, reconnect or CCCD subscription for a healthy
            # already-verified link. Public capacity and source are still checked.
            await self._acquire_real_mtu_locked()
            self._check_diy_capacity_locked(fresh=False)
            return
        if current_source is None:
            raise RuntimeError(
                "DIY preflight: active HA adapter/proxy source unavailable; no DIY writes sent"
            )
        # Keep a live connection that already negotiated sufficient MTU and
        # write capacity rather than tearing it down for uncached discovery.
        try:
            self._check_diy_capacity_locked(fresh=False)
        except RuntimeError:
            pass
        else:
            self._verified_diy_client = self._client
            self._verified_diy_source = current_source
            return
        clear_cache = getattr(self._client, "clear_cache", None)
        if not callable(clear_cache):
            raise RuntimeError(
                f"{PATCH_VERSION}: fresh DIY capacity cannot be verified: "
                "this HA BLE client has no clear_cache operation. No DIY writes sent."
            )
        if not await clear_cache():
            raise RuntimeError("DIY preflight: BLE cache clear failed; no DIY writes sent")
        original_source = current_source
        await self._disconnect_transport_locked()
        await asyncio.sleep(CACHE_REFRESH_SETTLE_DELAY)
        await self._connect(use_services_cache=False)
        assert self._client is not None
        current_source = getattr(getattr(self._client, "_connected_scanner", None), "source", None)
        if current_source != original_source:
            raise RuntimeError(
                "DIY preflight: HA changed adapter/proxy during refresh; capacity unverified, no DIY writes sent"
            )
        await self._verify_diy_device_locked()
        await self._acquire_real_mtu_locked()
        self._check_diy_capacity_locked(fresh=True)
        self._verified_diy_client = self._client
        self._verified_diy_source = current_source

    async def _upload_frame_locked(self, frame: Sequence[int]) -> None:
        """Send one guarded full-frame DIY upload; no automatic replay."""
        width, height = self._dimensions_for_pixel_count(len(frame))
        updates = row_major_frame_to_updates(frame, width=width, height=height)
        updates.sort(key=lambda p: p[0] * height + p[1])
        packets = list(iter_pixel_update_packets(updates, width=width, height=height))
        if [len(p) for p in packets] != expected_da_packet_lengths(width * height):
            raise RuntimeError("DIY framing invariant failed before any device writes")
        await self._prepare_diy_locked()
        device_w, device_h = self.curtain_dimensions
        if (device_w, device_h) != (width, height):
            raise ValueError(
                f"frame is {width}x{height} ({len(frame)} pixels), but device reported "
                f"{device_w}x{device_h} ({device_w * device_h} pixels)"
            )
        assert self._client is not None
        self._diy_transfer_client = self._client
        started = asyncio.get_running_loop().time()
        stage = "power"
        try:
            if not self.state:
                await self._write_packet_locked(bytes.fromhex("aa 02 01 01 ae"), expect_ack=True)
                self.state = True
                await asyncio.sleep(0.1)
            stage = "D0(03)/D0(00)"
            await self._write_packet_locked(build_d0_packet(0x03))
            await asyncio.sleep(0.0165)  # Capture: 16.482 ms between initialization writes.
            await self._write_packet_locked(build_d0_packet(0x00))
            await asyncio.sleep(DRAW_MODE_SETTLE_DELAY)
            total_packets = len(packets)
            for number, packet in enumerate(packets, 1):
                stage = f"DA {number}/{total_packets}"
                _LOGGER.debug(
                    "DIY DA %d/%d bytes=%d first_index=%d elapsed=%.3fs",
                    number,
                    total_packets,
                    len(packet),
                    (number - 1) * 79,
                    asyncio.get_running_loop().time() - started,
                )
                await self._write_packet_locked(packet)
                if number < total_packets:
                    await asyncio.sleep(PIXEL_WRITE_DELAY)
            stage = "processing wait"
            await asyncio.sleep(1.20)
            stage = "D0(04)"
            await self._write_packet_locked(build_d0_packet(0x04))
            await asyncio.sleep(0.02)
            stage = "D0(01)"
            await self._write_packet_locked(build_d0_packet(0x01))
            await asyncio.sleep(0.20)
        except BaseException:
            self._verified_diy_client = None
            self._verified_diy_source = None
            _LOGGER.warning(
                "%s DIY aborted at %s; device image unknown; no retry/apply recovery",
                PATCH_VERSION,
                stage,
            )
            raise
        finally:
            self._diy_transfer_client = None
            self._in_draw_mode = False
        self._diy_frame = list(frame)
        self._last_upload = {
            "kind": "picture",
            "frames": [list(frame)],
            "sent_at": dt_util.utcnow().isoformat(),
            "source": "last_upload",
        }
        self._last_playback = None
        _LOGGER.debug(
            "%s %d DA packets and finalization transmitted in %.3fs. "
            "Transport completion only; physical confirmation required.",
            PATCH_VERSION,
            len(packets),
            asyncio.get_running_loop().time() - started,
        )

    async def set_two_picture_animation(self, frames: Sequence[Sequence[int]]) -> None:
        """Upload a captured animation without reconnecting after writes start."""
        frames = tuple(tuple(frame) for frame in frames)
        if not frames:
            raise ValueError("Animations require two to eight complete pictures")
        width, height = self._dimensions_for_pixel_count(len(frames[0]))
        sequence = build_animation_sequence(
            frames, width=width, height=height
        )  # Validate every frame before BLE.
        async with self._command_lock:
            await self._prepare_diy_locked()
            device_w, device_h = self.curtain_dimensions
            if (device_w, device_h) != (width, height):
                raise ValueError(
                    f"animation frames are {width}x{height} ({width * height} pixels), "
                    f"but device reported {device_w}x{device_h} ({device_w * device_h} pixels)"
                )
            if len(frames) > animation_frame_limit(self._device_info):
                raise ValueError(
                    "More than two pictures require a 25025 curtain on firmware 4.7.2 or 4.8.0"
                )
            assert self._client is not None
            self._diy_transfer_client = self._client
            stage = "power"
            try:
                if not self.state:
                    await self._write_packet_locked(
                        bytes.fromhex("aa 02 01 01 ae"), expect_ack=True
                    )
                    self.state = True
                    await asyncio.sleep(0.1)
                for stage, packet, delay in sequence:
                    _LOGGER.debug(
                        "%s animation address=%s stage=%s bytes=%d",
                        PATCH_VERSION,
                        self.address,
                        stage,
                        len(packet),
                    )
                    await self._write_packet_locked(packet)
                    await asyncio.sleep(delay)
            except BaseException:
                self._verified_diy_client = None
                self._verified_diy_source = None
                _LOGGER.warning(
                    "%s animation aborted at %s for %s; no replay or playback recovery",
                    PATCH_VERSION,
                    stage,
                    self.address,
                )
                raise
            finally:
                self._diy_transfer_client = None
                self._in_draw_mode = False
            self._last_upload = {
                "kind": "animation",
                "frames": [list(f) for f in frames],
                "sent_at": dt_util.utcnow().isoformat(),
                "source": "last_upload",
            }
            self._last_playback = None
            _LOGGER.debug(
                "%s animation sequence transmitted for %s; native playback is experimental; "
                "physical confirmation required",
                PATCH_VERSION,
                self.address,
            )

    async def clear_pixels(self) -> None:
        """Upload one complete all-off frame after capacity preflight."""
        async with self._command_lock:
            await self._prepare_diy_locked()
            width, height = self.curtain_dimensions
            await self._upload_frame_locked([PIXEL_OFF] * (width * height))

    async def set_pixel(self, x: int, y: int, color_byte: int) -> None:
        await self.set_pixels([(x, y, color_byte)])

    async def set_pixel_rgb(self, x: int, y: int, r: int, g: int, b: int) -> None:
        await self.set_pixel(x, y, rgb_to_pixel_byte(r, g, b))

    async def set_pixels(
        self, updates: Sequence[tuple[int, int, int]], *, enter_draw_mode: bool = True
    ) -> None:
        """Serialize frame edits and only commit the local frame after transfer."""
        max_w = max(w for w, _ in SUPPORTED_CURTAIN_DIMENSIONS)
        max_h = max(h for _, h in SUPPORTED_CURTAIN_DIMENSIONS)
        checked = []
        for x, y, color in updates:
            if type(x) is not int or type(y) is not int or not 0 <= x < max_w or not 0 <= y < max_h:
                raise ValueError(
                    f"pixel position must be integer coordinates within {max_w}x{max_h}"
                )
            checked.append((x, y, validate_color_byte(color)))
        if not checked:
            return
        async with self._command_lock:
            await self._prepare_diy_locked()
            width, height = self.curtain_dimensions
            if any(x >= width or y >= height for x, y, _ in checked):
                raise ValueError(
                    f"pixel position must be integer coordinates within {width}x{height}"
                )
            if len(self._diy_frame) != width * height:
                self._diy_frame = [PIXEL_OFF] * (width * height)
            revised = self._diy_frame.copy()
            for x, y, color in checked:
                revised[y * width + x] = color
            await self._upload_frame_locked(revised)

    async def set_frame(self, pixels: Sequence[int]) -> None:
        self._dimensions_for_pixel_count(len(pixels))
        revised = [validate_color_byte(p) for p in pixels]
        async with self._command_lock:
            await self._upload_frame_locked(revised)

    @property
    def studio_snapshot(self) -> dict:
        """Uploaded pixels are history, never a claim about live device pixels."""
        return copy.deepcopy(
            {
                "connected": bool(self._client is not None and self._client.is_connected),
                "reported": self._reported_status,
                "last_upload": self._last_upload,
                "last_playback": self._last_playback,
                "pixel_readback": False,
                "native": self._native_snapshot(),
                "device_info": self._device_info,
                "animation_max_frames": animation_frame_limit(self._device_info),
                "diy_supported": is_supported_diy_curtain(self._device_info),
            }
        )

    async def request_status(self) -> dict:
        """App GetDeviceStatusCmd (AA 01 00 AB); bounded, no image mutation."""
        async with self._command_lock:
            await self._ensure_connected()
            try:
                await self._read_device_info_locked()
            except RuntimeError:
                _LOGGER.debug("Device info unavailable; using legacy status scaling")
            self._status_event.clear()
            await self._write_packet_locked(build_packet(0x01, []))
            try:
                await asyncio.wait_for(self._status_event.wait(), timeout=5)
            except TimeoutError as err:
                raise TimeoutError(
                    "Device did not return a fresh status report; pixel readback is not supported by this integration"
                ) from err
            return copy.deepcopy(self._reported_status)

    async def set_diy_playback(self, kind: str, movement: str, speed: int, brightness: int) -> None:
        """APK Set_Picture_Parameter/DC controls; no frame re-upload or replay."""
        packets = build_playback_commands(kind, movement, speed, brightness)
        async with self._command_lock:
            if self._last_upload is None or self._last_upload["kind"] != kind:
                raise ValueError("Send this design first before applying its playback controls")
            await self._prepare_diy_locked()
            self._diy_transfer_client = self._client
            try:
                for packet in packets:
                    await self._write_packet_locked(packet)
                    await asyncio.sleep(0.20)
            except BaseException:
                self._verified_diy_client = None
                self._verified_diy_source = None
                self._last_playback = None
                raise
            finally:
                self._diy_transfer_client = None
            self._last_playback = {
                "kind": kind,
                "movement": movement,
                "speed": speed,
                "brightness": brightness,
                "sent_at": dt_util.utcnow().isoformat(),
                "source": "last_command",
            }

    # ------------------------------------------------------------------
    # String lights (linear DIY type 1, or M60 DIY type 5): full-pattern upload
    # ------------------------------------------------------------------

    async def _verify_string_device_locked(self) -> dict:
        await self._ensure_connected()
        await self._read_device_info_locked()
        info = self._device_info or {}
        if not is_string_profile(info):
            reported = (
                f"model={info.get('model')}, firmware={info.get('firmware')}, "
                f"led_count={info.get('led_count')}, columns={info.get('columns')}, "
                f"rows={info.get('rows')}, diy_type={info.get('diy_type')}"
            )
            raise RuntimeError(
                "String patterns need a device-reported single-row or single-column "
                "DIY type 1 light, or M60 DIY type 5 tree "
                f"(device reported {reported}); standard light controls remain available"
            )
        return info

    async def _string_packet_capacity_locked(self) -> int:
        """Pixels per DA write on the current link; refuses tiny packets."""
        assert self._client is not None
        await self._acquire_real_mtu_locked()
        char = self._client.services.get_characteristic(COMMAND_CHARACTERISTIC_UUID)
        if char is None or "write-without-response" not in char.properties:
            raise RuntimeError("String pattern blocked: command characteristic unavailable")
        try:
            mtu = getattr(self._client, "mtu_size", None)
        except NotImplementedError:
            mtu = None
        try:
            capacity = self._write_capacity_locked(char, mtu)
        except (AttributeError, NotImplementedError) as err:
            raise RuntimeError(
                "String pattern blocked: write capacity of this connection is unknown"
            ) from err
        if not isinstance(capacity, int):
            raise RuntimeError(
                "String pattern blocked: write capacity of this connection is unknown"
            )
        per = pixels_per_packet(capacity)
        _LOGGER.debug("String pattern write capacity=%s pixels_per_packet=%s", capacity, per)
        if per < MIN_PIXELS_PER_PACKET:
            raise RuntimeError(
                f"String pattern blocked: this connection writes only {capacity} bytes "
                f"({per} pixels per packet); at least {MIN_PIXELS_PER_PACKET} are needed. "
                "Reconnect through an ESPHome proxy that negotiates a larger MTU."
            )
        return per

    async def set_string_pattern(self, pattern: StringPattern, *, name: str | None = None) -> dict:
        """Upload and show one complete pattern on a string light; no automatic replay."""
        pattern.validate()
        async with self._command_lock:
            info = await self._verify_string_device_locked()
            led_count = info["led_count"]
            pixels = pattern.pixels(led_count)
            per = await self._string_packet_capacity_locked()
            steps = build_upload_sequence(
                pixels,
                motion=pattern.motion,
                speed=pattern.speed,
                brightness=pattern.brightness,
                per_packet=per,
            )
            assert self._client is not None
            self._diy_transfer_client = self._client
            stage = "power"
            try:
                if not self.state:
                    packet = frame_curtain(
                        [0xAA, 0x02, 0x01, 0x01], bsl78a=is_bsl78a(self._device_info)
                    )
                    await self._write_packet_locked(packet, expect_ack=True)
                    self.state = True
                    await asyncio.sleep(0.15)
                for stage, packet, wait in steps:
                    await self._write_packet_locked(packet)
                    await asyncio.sleep(wait)
            except BaseException:
                self._release_string_pattern()
                _LOGGER.warning(
                    "String pattern upload aborted at %s; the lights may show a partial "
                    "pattern. Not retried automatically.",
                    stage,
                )
                raise
            finally:
                self._diy_transfer_client = None
                self._in_draw_mode = False
            self.mode = MODE_PRESET
            self.current_preset = STORED_PICTURE_SCENE
            self.brightness = pattern.brightness
            self.current_speed = pattern.speed
            self.color = None
            self.hsv = None
            self.current_pattern = name
            self._last_string_pattern = (name, pattern)
            self._ha_owns_string_pattern = True
            self._last_upload = {
                "kind": "string_pattern",
                "name": name,
                # Studio's status panel renders frames; 1-row frames are listed only.
                "frames": [pixels],
                "motion": pattern.motion,
                "speed": pattern.speed,
                "brightness": pattern.brightness,
                "sent_at": dt_util.utcnow().isoformat(),
                "source": "last_upload",
            }
        self._update_callback()
        return {"led_count": led_count, "packets": sum(s[0].startswith("DA") for s in steps)}

    def get_available_effects(self) -> list:
        """Get list of available effects."""
        return list(EFFECT_PRESETS.keys())

    async def disconnect(self) -> None:
        """Disconnect from the device."""
        self._cancel_idle_disconnect_timer()
        async with self._command_lock:
            await self._disconnect_transport_locked()
        task = self._idle_disconnect_task
        if task is not None and task is not asyncio.current_task() and not task.done():
            await asyncio.gather(task, return_exceptions=True)


def _in_step_sequence(
    frames: Sequence[Sequence[int]],
    playback: tuple[str, str, int, int],
    *,
    width: int = 20,
    height: int = 20,
) -> list[tuple[str, bytes, float]]:
    """Group place, two-picture upload, playback, still picture, playback again."""
    _kind, _movement, speed, brightness = playback
    controls = [
        ("playback", packet, IN_STEP_PLAYBACK_DELAY)
        for packet in build_playback_commands(*playback)
    ]
    still = build_playback_commands("picture", "still", speed, brightness)[0]
    sequence = [("group place", GROUP_ALONE_PACKET, IN_STEP_DELAY)]
    for stage, packet, delay in build_animation_sequence(frames, width=width, height=height):
        if stage == "captured D0 playback":
            # The captured D0 plays at speed 100 until the playback controls arrive.
            packet = build_packet(0xD0, [5, 0x64, speed, 2])
        sequence.append((stage, packet, delay))
    return [*sequence, *controls, ("still picture", still, IN_STEP_STILL_DELAY), *controls]


async def _write_in_step(
    apis: Sequence[HelloFairyAPI], sequences: Sequence[Sequence[tuple[str, bytes, float]]]
) -> None:
    """Write packet n to every curtain at the same moment, keeping each step's delay.

    The shared timeline restarts after each long picture packet, whose write may take
    longer; the curtains are uploading then and show no animation.
    """
    loop = asyncio.get_running_loop()

    async def follow(api: HelloFairyAPI, steps, start: float) -> None:
        when = start
        for _stage, packet, delay in steps:
            await asyncio.sleep(max(0.0, when - loop.time()))
            await api._write_packet_locked(packet)
            when += delay

    chunks: list[list[tuple]] = [[]]
    for steps in zip(*sequences, strict=True):
        chunks[-1].append(steps)
        if len(steps[0][1]) > IN_STEP_LONG_PACKET:
            chunks.append([])
    for chunk in filter(None, chunks):
        start = loop.time() + IN_STEP_START_MARGIN
        try:
            async with asyncio.TaskGroup() as group:
                for index, api in enumerate(apis):
                    group.create_task(follow(api, [steps[index] for steps in chunk], start))
        except BaseExceptionGroup as err:
            # Prefer the transport error over a sibling task's cancellation.
            errors = [e for e in err.exceptions if not isinstance(e, asyncio.CancelledError)]
            raise (errors or err.exceptions)[0] from None
        await asyncio.sleep(chunk[-1][0][2])


async def set_two_picture_animations_in_step(
    apis: Sequence[HelloFairyAPI],
    frames: Sequence[Sequence[Sequence[int]]],
    playback: tuple[str, str, int, int],
) -> None:
    """Upload one two-picture animation split over several curtains, keeping them in step.

    Each curtain plays a two-picture animation on its own internal clock, so curtains
    uploaded one after the other change pictures out of phase. The official app keeps an
    "Extend" group in step by writing the same clock (cmd 05) to every curtain at the same
    moment (HCI capture). Here every curtain receives the same packets, its own pictures
    apart, at the same moments: clock, group place "alone", the two-picture upload, its
    playback controls, a still picture and the playback controls again, so all curtains
    restart on picture 1 together.

    InStepUploadUnavailable is raised before any write when the curtains cannot all be
    prepared at once. As with set_two_picture_animation, nothing is replayed after writes
    have started.
    """
    if len(apis) < 2 or len(apis) != len(frames) or any(len(pair) != 2 for pair in frames):
        raise InStepUploadUnavailable("in-step upload needs one picture pair per curtain (2+)")
    if len({id(api) for api in apis}) != len(apis):
        raise InStepUploadUnavailable("the same curtain is listed more than once")
    pool = apis[0]._connection_pool
    if pool is not None and len(apis) > pool.max_connections:
        raise InStepUploadUnavailable(
            f"{len(apis)} curtains exceed {pool.max_connections} shared BLE connection slots"
        )
    try:
        offset = HelloFairyAPI._native_offset()
    except ValueError as err:
        raise InStepUploadUnavailable(str(err)) from err
    kind, movement, speed, brightness = playback
    frames = [tuple(tuple(frame) for frame in pair) for pair in frames]
    width, height = HelloFairyAPI._dimensions_for_pixel_count(len(frames[0][0]))
    sequences = [
        _in_step_sequence(pair, playback, width=width, height=height) for pair in frames
    ]  # Validate first.
    addresses = [api.address for api in apis]
    async with contextlib.AsyncExitStack() as stack:
        # Same lock order for every caller, so concurrent uploads cannot deadlock.
        for api in sorted(apis, key=lambda a: (a.address or "", id(a))):
            await stack.enter_async_context(api._command_lock)
        results = await asyncio.gather(
            *(api._prepare_diy_locked() for api in apis), return_exceptions=True
        )
        for result in results:
            if isinstance(result, asyncio.CancelledError):
                raise result
        failures = [result for result in results if isinstance(result, BaseException)]
        if failures:
            raise InStepUploadUnavailable(str(failures[0])) from failures[0]
        if any(api.curtain_dimensions != (width, height) for api in apis):
            raise InStepUploadUnavailable(
                f"in-step upload requires all curtains to report {width}x{height} dimensions"
            )
        for api in apis:
            api._diy_transfer_client = api._client
        stage = "power"
        try:
            for api in apis:
                if not api.state:
                    await api._write_packet_locked(bytes.fromhex("aa 02 01 01 ae"), expect_ack=True)
                    api.state = True
                    await asyncio.sleep(0.1)
            stage = "in-step transfer"
            clock = build_clock_sync(int(dt_util.utcnow().timestamp()), offset)
            await _write_in_step(
                apis, [[("clock", clock, IN_STEP_DELAY), *sequence] for sequence in sequences]
            )
        except BaseException:
            for api in apis:
                api._verified_diy_client = None
                api._verified_diy_source = None
            _LOGGER.warning(
                "%s in-step upload aborted at %s for %s; no replay or playback recovery",
                PATCH_VERSION,
                stage,
                addresses,
            )
            raise
        finally:
            for api in apis:
                api._diy_transfer_client = None
                api._in_draw_mode = False
        sent_at = dt_util.utcnow().isoformat()
        for api, pair in zip(apis, frames, strict=True):
            api._last_upload = {
                "kind": "animation",
                "frames": [list(frame) for frame in pair],
                "sent_at": sent_at,
                "source": "last_upload",
            }
            api._last_playback = {
                "kind": kind,
                "movement": movement,
                "speed": speed,
                "brightness": brightness,
                "sent_at": sent_at,
                "source": "last_command",
            }
    _LOGGER.debug(
        "%s in-step two-picture upload transmitted for %s (clock %s)",
        PATCH_VERSION,
        addresses,
        clock[3:7].hex(),
    )
