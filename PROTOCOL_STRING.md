# String light protocol

The basic light commands were first documented in the [ESPHome project](https://community.home-assistant.io/t/control-hello-fairy-ble-string-lights-with-esphome/818595) and its [fairy.yaml configuration](fairy.yaml). The Home Assistant integration sends them over a local Bluetooth adapter or an active Bluetooth proxy. For 20×20 curtain uploads and native curtain controls, see the [curtain protocol](PROTOCOL_CURTAIN.md).

## BLE service and characteristics

| Purpose | UUID |
| --- | --- |
| Service | `49535343-fe7d-4ae5-8fa9-9fafd205e455` |
| Command (write) | `49535343-8841-43f4-a8d4-ecbe34729bb3` |
| Notify | `49535343-1e4d-4bd9-ba61-23c647249616` |

## Commands

Packets are `AA command payload_length [payload] checksum`. The length counts payload bytes only. The checksum (`CC` below) is the sum of all preceding bytes modulo 256. Multibyte fields are big-endian.

| Operation | Packet (hex) | Fields |
| --- | --- | --- |
| Power on / off | `AA 02 01 01 AE` / `AA 02 01 00 AD` | `01` on, `00` off |
| Set color | `AA 03 07 01 HHHH SSSS VVVV CC` | Hue 0–359 degrees; saturation and brightness 0–1000 |
| Select preset | `AA 03 04 02 PP VVVV CC` | `PP` is the preset number; brightness is 0–1000. The integration accepts 1–130; the effects available depend on the model (about 58 on the original strings). |
| Set speed | `AA 0C 01 SS CC` | Speed 0–100. The integration does not wait for a four-byte acknowledgement for this command. |
| Request status | `AA 01 00 AB` | No payload |

## Status notifications

The integration requests a status report once per entry load, in the background when the light is first seen. After that it listens for status notifications, including changes made with the remote; there is no periodic status poll. **Refresh status**, the `hello_fairy_ble.refresh_status` action, and Studio's **Read device status** can request another report explicitly.

Offsets below are zero-based from the `AA` prefix of a status (`01`) packet, not from its payload:

| Offset | Meaning |
| --- | --- |
| 6 | Power: `00` off, `01` on |
| 7 | Mode: `01` color, `02` preset |
| 8–13 (color mode) | Three two-byte values: hue, saturation, brightness |
| 8–10 (preset mode) | One-byte scene number followed by two-byte brightness |

## String DIY patterns

Linear DIY type 1 strings report either a single row (for example `M4` on firmware `3.1.2`, `columns=50`, `rows=1`, `led_count=50`) or a single column matching the LED count (for example `PLined99` on firmware `4.0.1`, `columns=1`, `rows=99`, `led_count=99`). Both use zero-based linear pixel indexes along the string. The M60 tree (firmware `0.0.1`, 52 pixels) reports DIY type 5 and accepts the same `D0`/`DA` still-picture upload, confirmed against an official-app capture. Other type 5 models are untested.

DIY type 1 strings hold one picture: the last upload. The controller reports scene **201** while it is showing; that number does not identify a saved pattern or let the integration recall one. Home Assistant stores named patterns locally and uploads the pixels again on recall.

The [string upload implementation](custom_components/hello_fairy_ble/string_protocol.py) follows the sequence tested on string hardware by [vfxsoup/fairy-lights](https://github.com/vfxsoup/fairy-lights):

1. Send `D0` clear (action `03`), then `D0` begin (`00`).
2. Send `DA` packets for slot `01`, each containing LED index (two bytes) and color (one byte) entries. Color bytes 0–180 encode hue in two-degree steps; 254 is off and 255 is white.
3. Wait 1.2 seconds after the final pixel packet, then send `D0` commit (`04`) and `D0` show (`01`). The four-byte `D0` payload is motion, brightness, speed, action. String motions are still (`00`), forward (`04`), backward (`03`), blink (`05`), and breathe (`06`).

The connection must support writes of at least 65 bytes (20 pixels plus framing). Each packet carries up to 79 pixels, so the number of `DA` writes depends on the LED count and link capacity. A failed transfer can leave a partial picture and is not automatically replayed.

Speed changes use `0C` without another upload. Changing brightness re-uploads Home Assistant's last pattern at the new brightness. If the phone app supplied the picture, Home Assistant cannot dim it without replacing it; use the app or remote instead.
