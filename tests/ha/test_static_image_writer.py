"""Golden-vector tests for the captured BSL78A static-image transfer."""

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
    PALETTE_VALUES,
    STATIC_PIXELS,
    decode_static_packet,
    frame,
    frame_to_wire,
    palette_command,
    static_apply,
    static_begin,
    static_colour,
    static_commit,
    static_data_packets,
    static_final,
    static_init,
    static_prepare,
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

# First captured image: 13 packets of 30 records plus one of 10.
CAPTURED_IMAGE = [
    "aada5b000000ff0001ff0002ff0003ff0004ff0005ff0006ff0007ff0008ff0009ff000aff000bff000cff000dff000eff000fff0010ff0011ff0012ff0013ff0014ff0015ff0016ff0017ff0018ff0019ff001aff001bff001cff001dffbb",
    "aada5b00001eff001fff0020ff0021ff0022ff0023ff0024ff0025ff0026ff0027ff0028ff0029ff002aff002bff002cff002dff002e00002f0100300000313c00323c0033000034000035000036000037010038000039ff003aff003bffbb",
    "aada5b00003cff003dff003eff003fff0040ff0041ff00420000430000440000453c00463c004700004800004900004a00004b00004c00004dff004eff004fff0050ff0051ff0052ff0053ff0054ff0055ff00560000570000580000593cbb",
    "aada5b00005a3c005b00005c00005d00005e00005f000060000061ff0062ff0063ff0064ff0065ff0066ff00673c00683c0069ff006a00006b00006c00006d3c006e3c006f000070000071000072000073000074000075ff0076ff0077ffbb",
    "aada5b000078ff0079ff007a3c007b3c007c3c007d3c007e00007f0000804300813c00823c0083000084000085000086000087000088000089ff008aff008bff008cff008dff008e3c008f3c0090ff00913c00920000933c00943c00953cbb",
    "aada5b0000963c009700009800009900009a00009b00009c00009dff009eff009fff00a0ff00a1ff00a2ff00a33c00a43c00a53c00a63c00a73c00a80000a93c00aa3c00ab0000ac0000ad0000ae0000af0000b00000b1ff00b2ff00b3ffbb",
    "aada5b0000b4ff00b5ff00b6ff00b7ff00b83c00b93c00ba3c00bb3c00bc3c00bd3c00be3c00bf3c00c03c00c13c00c23c00c33c00c43c00c5ff00c6ff00c7ff00c8ff00c9ff00caff00cb3c00cc3c00cd3c00ce3c00cf3c00d00000d13cbb",
    "aada5b0000d23c00d30000d40000d50000d60000d70000d80000d9ff00daff00dbff00dcff00ddff00de3c00df3c00e0ff00e13c00e20000e33c00e43c00e53c00e63c00e70000e80000e90000ea0000eb0000ec0000edff00eeff00efffbb",
    "aada5b0000f0ff00f1ff00f23c00f33c00f43c00f53c00f60000f70000f83c00f93c00fa3c00fb0000fc0000fd0000fe0000ff000100000101ff0102ff0103ff0104ff0105ff0106ff01073c01083c01093c010a00010b00010c00010d3cbb",
    "aada5b00010e3c010f000110000111000112000113000114000115ff0116ff0117ff0118ff0119ff011aff011bff011cff011dff011e00011f0001200001213c01223c0123000124000125000126000127000128000129ff012aff012bffbb",
    "aada5b00012cff012dff012eff012fff0130ff0131ff01320001330001340001353c01363c013700013800013900013a00013b00013c00013dff013eff013fff0140ff0141ff0142ff0143ff0144ff0145ff01460001470001480001493cbb",
    "aada5b00014a3c014b00014c00014d00014e00014f000150000151ff0152ff0153ff0154ff0155ff0156ff0157ff0158ff0159ff015aff015bff015cff015dff015eff015fff0160ff0161ff0162ff0163ff0164ff0165ff0166ff0167ffbb",
    "aada5b000168ff0169ff016aff016bff016cff016dff016eff016fff0170ff0171ff0172ff0173ff0174ff0175ff0176ff0177ff0178ff0179ff017aff017bff017cff017dff017eff017fff0180ff0181ff0182ff0183ff0184ff0185ffbb",
    "aada1f000186ff0187ff0188ff0189ff018aff018bff018cff018dff018eff018fffbb",
]


def _captured_row_major_frame():
    wire = []
    for value in CAPTURED_IMAGE:
        decoded = decode_static_packet(bytes.fromhex(value))
        assert decoded is not None and decoded["leading_byte"] == 0
        for index, colour in decoded["records"]:
            assert index == len(wire)
            wire.append(colour)
    assert len(wire) == STATIC_PIXELS
    frame_values = [0] * STATIC_PIXELS
    for index, colour in enumerate(wire):
        frame_values[(index % 20) * 20 + index // 20] = colour
    return frame_values


@pytest.mark.parametrize(
    "command,expected",
    [
        (palette_command(), "aaa6b2" + PALETTE_VALUES.hex() + "8b"),
        (static_init(), "aad00400644606bb"),
        (static_begin(), "aad0040a646403bb"),
        (static_prepare(), "aad0040a646400bb"),
        (static_commit(), "aad0040a646404bb"),
        (static_apply(), "aad0040a646401bb"),
        (static_final(), "aad00400644605bb"),
    ],
)
def test_captured_static_control_vectors(command, expected):
    assert frame(command, bsl78a=True).hex() == expected


def test_captured_image_reproduces_all_fourteen_da_packets():
    packets = static_data_packets(_captured_row_major_frame())
    assert [frame(packet, bsl78a=True).hex() for packet in packets] == CAPTURED_IMAGE


def test_static_packets_cover_every_address_exactly_once():
    packets = static_data_packets([0] * STATIC_PIXELS)
    indices = []
    for packet in packets:
        decoded = decode_static_packet(frame(packet, bsl78a=True))
        assert decoded["leading_byte"] == 0
        indices.extend(index for index, _ in decoded["records"])
    assert indices == list(range(STATIC_PIXELS))


def test_static_packet_decoder_rejects_malformed_frames():
    assert decode_static_packet(bytes.fromhex("aada5b000000ffbb")) is None
    assert decode_static_packet(b"") is None


def test_rgb_conversion_uses_captured_hue_mapping():
    assert static_colour(0, 0, 0) == 254
    assert static_colour(255, 255, 255) == 255
    assert static_colour(0, 255, 0) == 60
    assert static_colour(0, 0, 255) == 120


def test_frame_to_wire_is_column_major():
    values = [i % 181 for i in range(STATIC_PIXELS)]
    assert frame_to_wire(values)[:4] == [0, 20, 40, 60]


@pytest.mark.parametrize(
    "frame_values",
    [[0] * 399, [181] * 400, [-1] * 400, [1.0] * 400],
)
def test_invalid_static_frames_are_rejected(frame_values):
    with pytest.raises(ValueError):
        static_data_packets(frame_values)


async def test_static_upload_sequence_and_capacity_gate():
    api = object.__new__(HelloFairyAPI)
    api._client = None
    api._info_client = None
    api._device_info = TARGET_INFO
    api._command_lock = asyncio.Lock()
    api._ensure_connected = AsyncMock()
    api._acquire_real_mtu_locked = AsyncMock()
    api._check_static_capacity_locked = Mock(return_value="proxy")
    api._write_packet_locked = AsyncMock()
    api._last_static_upload = None

    with patch("custom_components.hello_fairy_ble.api.asyncio.sleep", new_callable=AsyncMock):
        await api.upload_static_frame([0] * STATIC_PIXELS)

    calls = api._write_packet_locked.await_args_list
    assert len(calls) == 4 + 14 + 4
    assert [call.args[0].hex() for call in calls[:4]] == [
        "aaa6b2" + PALETTE_VALUES.hex() + "8b",
        "aad00400644606bb",
        "aad0040a646403bb",
        "aad0040a646400bb",
    ]
    assert [call.kwargs["expect_ack"] for call in calls[:4]] == [False, True, True, True]
    assert all(not call.kwargs["expect_ack"] for call in calls[4:18])
    assert api._last_static_upload == {"pixels": 400, "packets": 14, "confirmed": False}


async def test_static_upload_fails_closed_for_other_profiles():
    api = object.__new__(HelloFairyAPI)
    api._client = None
    api._info_client = None
    api._device_info = {"model": "25025", "firmware": "4.6.0"}
    api._command_lock = asyncio.Lock()
    api._ensure_connected = AsyncMock()
    api._write_packet_locked = AsyncMock()
    with pytest.raises(ValueError, match="captured BSL78A"):
        await api.upload_static_frame([0] * STATIC_PIXELS)
    api._write_packet_locked.assert_not_awaited()


async def test_static_group_service_splits_canvas_and_reports_partial_failure(hass):
    entry = MockConfigEntry(domain=DOMAIN, unique_id=ADDRESS, data={"address": ADDRESS})
    entry.add_to_hass(hass)
    first = SimpleNamespace(device_address=ADDRESS, upload_static_frame=AsyncMock())
    second_address = "AA:BB:CC:DD:EE:02"
    second = SimpleNamespace(device_address=second_address, upload_static_frame=AsyncMock())
    entry.runtime_data = RuntimeData(first, Mock())
    entry2 = MockConfigEntry(
        domain=DOMAIN, unique_id=second_address, data={"address": second_address}
    )
    entry2.add_to_hass(hass)
    entry2.runtime_data = RuntimeData(second, Mock())
    with patch("custom_components.hello_fairy_ble.async_setup_studio", new_callable=AsyncMock):
        assert await async_setup(hass, {})

    canvas = [i % 181 for i in range(800)]
    await hass.services.async_call(
        DOMAIN,
        "static_group_image",
        {"addresses": [ADDRESS, second_address], "pixels": canvas},
        blocking=True,
    )
    first_frame = first.upload_static_frame.await_args.args[0]
    second_frame = second.upload_static_frame.await_args.args[0]
    assert len(first_frame) == len(second_frame) == 400
    assert first_frame[19] == 19
    assert second_frame[0] == 20

    second.upload_static_frame.side_effect = ValueError("device refused")
    with pytest.raises(Exception):
        await hass.services.async_call(
            DOMAIN,
            "static_group_image",
            {"addresses": [ADDRESS, second_address], "pixels": canvas},
            blocking=True,
        )
