"""Config flow device selection for named and unnamed Hello Fairy advertisements."""

from types import SimpleNamespace
from unittest.mock import patch

from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.hello_fairy_ble.config_flow import HelloFairyConfigFlow
from custom_components.hello_fairy_ble.const import DOMAIN

NAMED = SimpleNamespace(
    name="Hello Fairy-1A2B",
    address="AA:BB:CC:DD:1A:2B",
    service_uuids=[],
)
UNNAMED = SimpleNamespace(
    name="41:42:00:01:13:22",
    address="41:42:00:01:13:22",
    service_uuids=["49535343-4142-0001-1322-9fafd205e455"],
)
UNNAMED_NO_NAME = SimpleNamespace(
    name=None,
    address="41:42:00:01:13:23",
    service_uuids=["49535343-4142-0001-1323-9fafd205e455"],
)
UNRELATED_ISSC = SimpleNamespace(
    name="UART-Device",
    address="AA:11:22:33:44:55",
    service_uuids=["49535343-fe7d-4ae5-8fa9-9fafd205e455"],
)
OTHER = SimpleNamespace(
    name="SCHLAGE0002730E",
    address="6C:A0:42:58:57:59",
    service_uuids=["0000180f-0000-1000-8000-00805f9b34fb"],
)


async def _start_user_flow(hass, devices):
    flow = HelloFairyConfigFlow()
    flow.hass = hass
    flow.context = {"source": "user"}
    with patch(
        "custom_components.hello_fairy_ble.config_flow.async_discovered_service_info",
        return_value=devices,
    ):
        # The user flow now shows a menu first; the device branch is async_step_device.
        return flow, await flow.async_step_device()


async def test_user_flow_lists_named_and_unnamed_devices(hass):
    _, result = await _start_user_flow(
        hass, [NAMED, UNNAMED, UNNAMED_NO_NAME, UNRELATED_ISSC, OTHER]
    )

    assert result["type"] is FlowResultType.FORM
    options = result["data_schema"].schema["address"].container
    assert options == {
        NAMED.address: "Hello Fairy-1A2B",
        UNNAMED.address: "Hello Fairy-1322",
        UNNAMED_NO_NAME.address: "Hello Fairy-1323",
    }


async def test_user_flow_creates_entry_for_unnamed_device(hass):
    flow, _ = await _start_user_flow(hass, [UNNAMED])

    result = await flow.async_step_device({"address": UNNAMED.address})
    assert result["step_id"] == "bluetooth_confirm"
    assert result["description_placeholders"]["name"] == "Hello Fairy-1322"

    result = await flow.async_step_bluetooth_confirm({})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert flow.unique_id == UNNAMED.address
    assert result["title"] == "Hello Fairy-1322"
    assert result["data"] == {"address": UNNAMED.address, "name": "Hello Fairy-1322"}


async def test_user_flow_aborts_without_hello_fairy_devices(hass):
    _, result = await _start_user_flow(hass, [OTHER, UNRELATED_ISSC])

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "no_devices_found"


async def test_legacy_manual_entry_blocks_rediscovery(hass):
    MockConfigEntry(
        domain=DOMAIN, unique_id=None, data={"address": NAMED.address.lower()}
    ).add_to_hass(hass)
    flow, result = await _start_user_flow(hass, [NAMED])
    assert result["reason"] == "no_devices_found"
    result = await flow.async_step_bluetooth(NAMED)
    assert result["reason"] == "already_configured"


async def test_device_added_during_confirmation(hass):
    flow, _ = await _start_user_flow(hass, [NAMED])
    await flow.async_step_device({"address": NAMED.address})
    MockConfigEntry(
        domain=DOMAIN, unique_id=NAMED.address, data={"address": NAMED.address}
    ).add_to_hass(hass)
    result = await flow.async_step_bluetooth_confirm({})
    assert result["reason"] == "already_configured"
