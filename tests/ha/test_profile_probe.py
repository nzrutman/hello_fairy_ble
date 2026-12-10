"""Ordinary light commands must identify the profile before choosing framing."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from custom_components.hello_fairy_ble.api import HelloFairyAPI

TARGET_INFO = {
    "firmware": "4.5.1",
    "model": "BSL78A",
    "led_count": 400,
    "columns": 20,
    "rows": 20,
    "diy_type": 3,
}


async def test_power_connects_and_checks_profile_before_choosing_framing():
    api = object.__new__(HelloFairyAPI)
    api._client = None
    api._info_client = None
    api._info_event = asyncio.Event()
    api._device_info = None
    api._command_lock = asyncio.Lock()
    api.state = False

    async def connect():
        api._client = SimpleNamespace(is_connected=True)

    async def write(packet, *, expect_ack=False):
        assert api._client is not None
        if packet.hex() == "aa0000bb":
            api._device_info = TARGET_INFO.copy()
            api._info_client = api._client
            api._info_event.set()

    api._ensure_connected = AsyncMock(side_effect=connect)
    api._write_packet_locked = AsyncMock(side_effect=write)
    original = asyncio.wait_for
    with patch(
        "custom_components.hello_fairy_ble.api.asyncio.wait_for",
        lambda coro, timeout: original(coro, 0.001),
    ):
        await api.set_power(True)
    api._ensure_connected.assert_awaited_once()

    assert [call.args[0].hex() for call in api._write_packet_locked.await_args_list] == [
        "aa0000aa",
        "aa0000bb",
        "aa020101bb",
    ]


async def test_unknown_profile_falls_back_to_legacy_framing():
    api = object.__new__(HelloFairyAPI)
    api._client = SimpleNamespace(is_connected=True)
    api._info_client = None
    api._info_event = asyncio.Event()
    api._device_info = None
    api._command_lock = asyncio.Lock()
    api.state = False
    api._write_packet_locked = AsyncMock()
    original = asyncio.wait_for
    with patch(
        "custom_components.hello_fairy_ble.api.asyncio.wait_for",
        lambda coro, timeout: original(coro, 0.001),
    ):
        await api.set_power(True)
    assert [call.args[0].hex() for call in api._write_packet_locked.await_args_list] == [
        "aa0000aa",
        "aa0000bb",
        "aa020101ae",
    ]


async def test_forced_power_on_resets_cached_status():
    api = object.__new__(HelloFairyAPI)
    api._client = SimpleNamespace(is_connected=True)
    api._info_client = api._client
    api._device_info = None
    api._command_lock = asyncio.Lock()
    api._write_packet_locked = AsyncMock()
    api.state = True
    api.mode = 2
    api.brightness = 50
    api.current_preset = 7
    api._reported_status = {"power": True, "mode": 2}
    api._status_event = asyncio.Event()

    await api.set_power(True, force=True)

    api._write_packet_locked.assert_awaited_once()
    assert api.state is True
    assert api.mode is None
    assert api.brightness is None
    assert api.current_preset is None
    assert api._reported_status is None


async def test_remote_query_sends_captured_frame_and_reads_reply():
    api = object.__new__(HelloFairyAPI)
    api._client = SimpleNamespace(is_connected=True)
    api._info_client = api._client
    api._device_info = TARGET_INFO
    api._command_lock = asyncio.Lock()
    api._remote_event = asyncio.Event()
    api.remote_enabled = None

    async def write(packet, *, expect_ack=False):
        if packet.hex() == "aa0f00bb":
            api.remote_enabled = False
            api._remote_event.set()

    api._write_packet_locked = AsyncMock(side_effect=write)
    assert await api.query_remote() is False
    assert [c.args[0].hex() for c in api._write_packet_locked.await_args_list] == ["aa0f00bb"]
