"""Golden-vector tests for the captured native DD/D3 text path.

Vectors come from custom-picture.pklg, kept private to this fork. No software
bitmap rendering is involved in this module.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.hello_fairy_ble import RuntimeData, async_setup
from custom_components.hello_fairy_ble.api import HelloFairyAPI
from custom_components.hello_fairy_ble.const import DOMAIN
from custom_components.hello_fairy_ble.curtain_protocol import (
    CAPTURED_TEXT_COLOURS,
    frame,
    text_activate,
    text_config,
    text_payload,
    text_setup,
    validate_reply,
)

from .conftest import ADDRESS

TARGET_INFO = {
    "firmware": "4.5.1",
    "model": "BSL78A",
    "led_count": 400,
    "columns": 20,
    "rows": 20,
    "diy_type": 3,
}


def test_captured_setup_and_activation_frames():
    assert frame(text_setup(), bsl78a=True).hex() == "aadd0300060cbb"
    assert frame(text_activate(), bsl78a=True).hex() == "aadd020400bb"


@pytest.mark.parametrize(
    "text,expected",
    [
        ("Hello_Fairy", "aadd18030b480065006c006c006f005f0046006100690072007900bb"),
        ("Welcome", "aadd100307570065006c0063006f006d006500bb"),
        (
            "Merry Christmas",
            "aadd20030f4d00650072007200790020004300680072006900730074006d0061007300bb",
        ),
        ("Happy New Year", "aadd1e030e4800610070007000790020004e006500770020005900650061007200bb"),
        ("Good Luck", "aadd14030947006f006f00640020004c00750063006b00bb"),
        ("Happy Birthday", "aadd1e030e48006100700070007900200042006900720074006800640061007900bb"),
    ],
)
def test_captured_text_frames(text, expected):
    assert frame(text_payload(text), bsl78a=True).hex() == expected


@pytest.mark.parametrize(
    "colour,expected",
    [
        ((0x96, 0x78, 0x5A), "aad307036432fe96785abb"),
        ((0x1E, 0x3C, 0x5A), "aad307036432fe1e3c5abb"),
        ((0x1E, 0x00, 0x96), "aad307036432fe1e0096bb"),
    ],
)
def test_captured_d3_configuration_frames(colour, expected):
    assert frame(text_config(colour), bsl78a=True).hex() == expected


def test_captured_d3_acknowledgement_is_valid_reply():
    assert validate_reply(bytes.fromhex("aad3007d"))


@pytest.mark.parametrize(
    "text",
    ["", "A" * 16, "café", "😀", "line\nbreak"],
)
def test_unsupported_text_is_rejected_before_any_write(text):
    with pytest.raises(ValueError):
        text_payload(text)


@pytest.mark.parametrize("colour", [(0, 0, 0), (150, 120, 91), (150, 120)])
def test_uncaptured_display_configuration_is_rejected(colour):
    with pytest.raises(ValueError):
        text_config(colour)


async def test_native_text_sequence_sends_exact_frames_and_only_acks_d3():
    api = object.__new__(HelloFairyAPI)
    api._client = SimpleNamespace(is_connected=True)
    api._info_client = api._client
    api._device_info = TARGET_INFO
    api._command_lock = asyncio.Lock()
    api._write_packet_locked = AsyncMock()
    api.requested_native_text = None

    await api.set_native_text("Welcome", CAPTURED_TEXT_COLOURS[1])

    calls = api._write_packet_locked.await_args_list
    assert [call.args[0].hex() for call in calls] == [
        "aadd0300060cbb",
        "aad307036432fe1e3c5abb",
        "aadd100307570065006c0063006f006d006500bb",
        "aadd020400bb",
    ]
    assert [call.kwargs["expect_ack"] for call in calls] == [False, True, False, False]
    assert api.requested_native_text == {
        "code_units": 7,
        "colour": (0x1E, 0x3C, 0x5A),
        "confirmed": False,
    }


async def test_native_text_writer_fails_closed_for_other_profiles():
    api = object.__new__(HelloFairyAPI)
    api._client = SimpleNamespace(is_connected=True)
    api._info_client = api._client
    api._device_info = {"model": "25025", "firmware": "4.6.0"}
    api._command_lock = asyncio.Lock()
    api._write_packet_locked = AsyncMock()
    with pytest.raises(ValueError, match="captured BSL78A"):
        await api.set_native_text("Welcome", CAPTURED_TEXT_COLOURS[0])
    api._write_packet_locked.assert_not_awaited()


async def test_native_text_action_uses_the_configured_coordinator(hass):
    entry = MockConfigEntry(domain=DOMAIN, unique_id=ADDRESS, data={"address": ADDRESS})
    entry.add_to_hass(hass)
    coordinator = SimpleNamespace(device_address=ADDRESS, set_native_text=AsyncMock())
    entry.runtime_data = RuntimeData(coordinator, Mock())
    with patch("custom_components.hello_fairy_ble.async_setup_studio", new_callable=AsyncMock):
        assert await async_setup(hass, {})

    await hass.services.async_call(
        DOMAIN,
        "native_text",
        {"address": ADDRESS, "text": "Welcome", "colour": [30, 60, 90]},
        blocking=True,
    )
    coordinator.set_native_text.assert_awaited_once_with("Welcome", (30, 60, 90))
