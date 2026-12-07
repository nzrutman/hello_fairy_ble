"""Ordinary light commands must identify the profile before choosing framing."""

from __future__ import annotations

import asyncio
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


async def test_power_uses_captured_bb_framing_after_profile_query():
    api = object.__new__(HelloFairyAPI)
    api._client = object()
    api._info_client = None
    api._info_event = asyncio.Event()
    api._device_info = None
    api._command_lock = asyncio.Lock()
    api.state = False

    async def write(packet, *, expect_ack=False):
        if packet.hex() == "aa0000bb":
            api._device_info = TARGET_INFO.copy()
            api._info_client = api._client
            api._info_event.set()

    api._write_packet_locked = AsyncMock(side_effect=write)
    await api.set_power(True)

    assert [call.args[0].hex() for call in api._write_packet_locked.await_args_list] == [
        "aa0000bb",
        "aa020101bb",
    ]


async def test_unknown_profile_falls_back_to_legacy_framing():
    api = object.__new__(HelloFairyAPI)
    api._client = object()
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
        "aa0000bb",
        "aa0000aa",
        "aa020101ae",
    ]
