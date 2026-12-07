# Hello Fairy Bluetooth Lights Integration for Home Assistant

![Hello Fairy String Lights](string.jpg)

This custom integration allows you to control Hello Fairy Bluetooth LED string lights from Home Assistant. The integration supports full RGB color control, brightness adjustment, and all built-in animated effects.

## Features

- **ConfigFlow**: Automatically detect Hello Fairy bluetooth string lights.
- **Full RGB Color Control**: Set any color using RGB values
- **Brightness Control**: Adjust brightness from 0-100%
- **Effect Support**: Listed 14 of my favorites of the ~58 effects options
- **Remote Status**: Automatically syncs with device state changes from remote control. Hopefully.

## Supported Devices

This integration works with Hello Fairy Bluetooth LED string lights that advertise with the name pattern `Hello Fairy-*`. These used to be sold directly under the "Hello Fairy" brand; now I seem to find them under different names such as "Minetom". I'm not sure if the bluetooth identifier has changed as well, but hopefully these will be autodetected as well. If your Bluetooth string lights are controlled via the Hello Fairy app, they will likely work with this integration.

Some curtain lights advertise no Bluetooth name at all, only a MAC-embedded service UUID matching `49535343-<mac>-9fafd205e455`. These are not discovered automatically, but can be added with **Add Integration**, where they are listed as `Hello Fairy-XXXX` (the last four characters of the Bluetooth address).

## Requirements

Version 2.1 requires Home Assistant **2026.9.3 or newer**, for both string lights and curtains.

These lights are controlled via Bluetooth Low Energy. Your Home Assistance instance needs a way to send Bluetooth signals. See the [Bluetooth integration](https://www.home-assistant.io/integrations/bluetooth/).

## Installation

### 1. Install

Choose one of the following methods to install the integration:

A. Install via HACS (Recommended)

- Open Home Assistant and click on **HACS** in the sidebar.
- Search for **"Hello Fairy"** and select it.
- Click **"Download"**.

B. Install manually

- Copy the `custom_components/hello_fairy_ble` folder to your Home Assistant `config/custom_components/` directory

### 2. Configure

- **Restart Home Assistant**.
- After restarting, navigate to **Settings > Devices & Services**.
- Click **"Add Integration"**, find **"Hello Fairy Bluetooth Lights"**, and follow the prompts.

The integration uses [Bluetooth discovery](https://www.home-assistant.io/integrations/bluetooth/) to automatically find Hello Fairy devices within Bluetooth range.

## Usage

Once configured, your Hello Fairy lights will appear as a light entity in Home Assistant with the following capabilities:

- **On/Off Control**: Turn lights on and off
- **RGB Color**: Set custom colors using the color picker
- **Brightness**: Adjust brightness with the brightness slider
- **Effects**: Choose from 14 built-in effects in the effect dropdown
- **Preset**: There is also a separate numerical control to select any of the full range of effects by number
- **Speed**: A numerical slider (0–100) to adjust preset animation speed (command `0x0C`)
- **Refresh status**: A diagnostic button entity (and `hello_fairy_ble.refresh_status` action) lets you explicitly request current device status (`AA 01 00 AB`) without startup or background polling
- **Idle Bluetooth disconnect delay**: Per-device **Configure** option (`0–600` seconds, default `0` to stay connected) that closes the BLE connection after commands finish for strips sensitive to persistent BLE connections or to free the link for the phone app. Also recommended when using an ESPHome Bluetooth proxy (see **Device Not Discovered**)

### Available Effects

The integration includes the following preset effects in the light effects dropdown. You can also use the separate 'preset' control to select any of the other presets.

- Blue White Dissolve
- Blue Sparkle
- White Sparkle
- Blue with Pink Sparkle
- Fireworks
- Xmas
- Candy Cane
- Halloween
- Red Gold
- July 4th
- Valentine
- St. Patrick
- May Day
- Snow Day

### String patterns

Single-row string lights that report DIY type 1 (for example model `M4`, firmware 3.1.2, 50 LEDs) can show
your own multi-colour patterns, like the DIY patterns made in the Hello Fairy app.

**Saved patterns appear as light effects.** Open **Settings → Devices & services → Hello Fairy → Configure**
and choose _Add a pattern_. Give it a name, colours, a fill, a motion, speed and brightness. The name then
appears in the light's effect list, so dashboards and automations use the normal action:

```yaml
action: light.turn_on
target:
  entity_id: light.hello_fairy_string
data:
  effect: Deck Candy Cane
```

**Colours** are comma-separated. Each one is a colour name (`red`, `gold`, `deepskyblue`, ...), `#RRGGBB`,
`hNNN` (a hue in degrees), `white` or `off`. Add `*N` for N LEDs in a row: `red*5, white*5`. Each LED
shows a fully saturated hue, white or off; there is no per-LED brightness. **Repeat** tiles the colours
along the string; **stretch** spreads them over the whole string once. **Motion** is still, scroll
forward, scroll backward, blink or breathe.
While a pattern shows, the **Speed** slider changes its motion speed without uploading it again.

**Hello Fairy Studio** (sidebar, administrators only) is the visual editor for these patterns, the same
panel that edits curtains. Pick a string light under **Your Hello Fairy devices** and the string editor opens;
pick curtains and the curtain editor opens. HA learns a light's type the first time it talks to it and
remembers it across restarts. Until a newly added light has been read, choosing it opens neither editor: the
panel shows **Identifying device…** and reads the type itself when the light is in Bluetooth range (**Read device
type** retries; it changes nothing on the light). The old `/hello-fairy-strings` address still works
and opens the panel with a string light selected.

The string editor shows one bulb per LED, wrapped onto several rows on narrow screens. Click a bulb or drag
across several to paint them; **Select** marks a run of LEDs for **Repeat selection**, and **Pick colour**
copies a bulb's colour. Other tools: fill, mirror (first half reflected onto the second), flip, shift
left/right (wrapping), undo and redo. The colour picker offers only what the lights can show: a fully
saturated hue, white or off. Choose a motion, speed and brightness, watch the preview (approximate; it stops
animating when the motion is still, the tab is hidden or your system asks for reduced motion), then **Send to
lights** (this calls `set_string_pattern`). **Save as new** / **Update** / **Delete** edit the same named
patterns as Configure, and any saved pattern can be loaded back into the editor; the pattern showing on the
light opens first. Patterns saved from the studio store every LED exactly (`h0*5, white*5, ...`, fill
repeat). The editor uses the LED count the light reports (up to 500), or 50 until HA has read it.

**Action `hello_fairy_ble.set_string_pattern`** uploads a pattern directly, by `colors` or by the name of a
saved `pattern` (other fields override it). `save_as` also saves it under that name, which is a quick way to
design patterns from Developer tools:

```yaml
action: hello_fairy_ble.set_string_pattern
data:
  address: "AA:BB:CC:DD:EE:FF"
  colors: "red*3, white*3, green*3"
  motion: forward
  speed: 40
  brightness: 100
  save_as: Deck Candy Cane
```

How it works: the lights hold one DIY picture, the last one uploaded, and report scene 201 while it shows.
No command recalls a saved pattern by number, so every pattern is uploaded in full (one or two Bluetooth
packets, about 2-3 seconds) using the sequence hardware-tested on string lights by
[vfxsoup/fairy-lights](https://github.com/vfxsoup/fairy-lights): `D0` clear, `D0` begin, `DA` pixels,
a 1.2 s settle, `D0` commit, `D0` show with motion. Uploads need a connection that writes at least 65 bytes
per packet (ESPHome proxies write 509). A failed upload is not retried.

Changing brightness while a pattern from HA shows re-uploads it at the new brightness. A pattern made in the
phone app can't be dimmed from HA (the preset command would replace it).

---

# Technical Implementation

This integration implements the Hello Fairy protocol I initially worked out for an [ESPHome project](https://community.home-assistant.io/t/control-hello-fairy-ble-string-lights-with-esphome/818595). My conclusion there is that really I should have written a Home Assistant _Integration_ rather than custom ESP32 yaml; not only is all the send/ack/notify stuff already mostly handled in the HA libraries, but also you get to use any/all of your Bluetooth proxies (e.g. ESP32's configured with esphome.bluetooth-proxy) automatically, instead of hard-coding a specific MAC into a specific ESP.

So, a year later, here is that integration (my first).

### Protocol Details

- **Service UUID**: `49535343-fe7d-4ae5-8fa9-9fafd205e455`
- **Command UUID**: `49535343-8841-43f4-a8d4-ecbe34729bb3`
- **Notify UUID**: `49535343-1E4D-4BD9-BA61-23C647249616`

### Command Format

Commands use the following structure:

- `0xAA` (prefix) + command type + length + data + checksum

### Power Commands

- **On**: `AA 02 01 01 AE`
- **Off**: `AA 02 01 00 AD`

### Color Commands

- **HSV Color**: `AA 03 07 01 HHHH SSSS VVVV CC`
  - H: Hue (0-359 degrees, 2 bytes)
  - S: Saturation (0-1000, 2 bytes)
  - V: Value/Brightness (0-1000, 2 bytes)
  - CC: Checksum

### Preset Commands

- **Effect**: `AA 03 04 02 PP VVVV CC`
  - PP: Preset number (1-58)
  - VVVV: Brightness (0-1000, 2 bytes)
  - CC: Checksum

### Speed Commands

- **Preset Speed**: `AA 0C 01 SS CC` (does not emit a 4-byte ACK)
  - SS: Speed (0-100)
  - CC: Checksum

### Status Notifications

The device sends status updates via BLE notifications when state changes from the remote. You can also explicitly request current device state using the diagnostic **Refresh status** button entity, the `hello_fairy_ble.refresh_status` action, or **Read device status** in Hello Fairy Studio (command `01`); reported fields depend on the device profile.

- Power state (byte 6): `00` = off, `01` = on
- Mode (byte 7): `01` = color mode, `02` = preset mode
- Color data (bytes 8-13): HSV values when in color mode
- Preset data (bytes 8-10): Preset number and brightness when in preset mode

## Version 2.1: Curtain Studio, direct BlueZ MTU support and light/sync fixes

Version 2.1 builds on the Curtain Studio release for supported 400-LED, 20×20 curtains while keeping all string-light controls available. Other lights may appear in Studio, and their reported device profile is shown in **Device status & last sent**, while unsupported DIY operations remain safely blocked without disabling ordinary controls.

Studio provides image import, painting, patterns, text, saved designs, multi-curtain layouts, playlists, favorites, clock/message displays, orientation corrections and library backup/import. Supported curtains can use native two-picture animation, movement, speed and brightness. Additional native music, clock, countdown and schedule controls require the documented device profile and capability checks.

### Installation and compatibility

Version 2.1 requires Home Assistant **2026.9.3 or newer**. Back up the existing integration folder, install the complete `custom_components/hello_fairy_ble` folder, restart HA and refresh the browser. Keep existing configured devices. Open **Curtain Studio** in the sidebar as an administrator; the header should show **2.1.1**.

DIY uploads require verified ATT MTU ≥245 and at least 242 bytes per write. Both ESPHome Bluetooth proxies (the tested ESPHome 2026.9.1 proxy reported MTU 512 and capacity 509) and direct local Linux BlueZ adapters (via lazy MTU acquisition) are supported. When multiple curtains/lights are configured, the integration shares BLE connection slots automatically (keeping at most 2 active connections open and evicting the least-recently-used idle device before connecting another) so 4+ devices can share a single 3-slot ESPHome ESP32 proxy. The integration reproduces the captured Android six-packet transfer and refuses unsupported capacity; it does not probe oversized writes or fall back to many tiny image packets. Standard light controls remain available when DIY is unsupported.

Commands are serialized. Connection setup uses bounded retries, but uncertain writes and partial image transfers are not replayed. A valid manual request stops background Studio playback; invalid payloads or missing targets leave that playback running. On failure, check the lights before deliberately sending again.

### Guides and limits

See [STUDIO_GUIDE.md](STUDIO_GUIDE.md) for all controls, automation actions and backups, [PROTOCOL.md](PROTOCOL.md) and [NATIVE_EVIDENCE.md](NATIVE_EVIDENCE.md) for protocol evidence, and [VALIDATION.md](VALIDATION.md) for tests and hardware reports.

Device reports are separate from upload history and local previews. Full pixel readback is unproven. Two-picture animations split over two curtains and started from the Library, Favorites or Playlists are uploaded in step, so both curtains change pictures together (see STUDIO_GUIDE.md). Native font uploads, extra device storage, true firmware pause and scene loops remain unavailable. Native schedules use a fixed offset and need review after timezone/DST changes. These limits do not affect the ordinary string-light controls.

For troubleshooting, close the phone app if it holds the Bluetooth connection and use the debug logging configuration below. If Studio is missing, check that HA loaded the integration and that the account is an administrator. For rollback, restore the backed-up integration folder and restart HA without deleting configured devices.

## Troubleshooting

### Device Not Discovered

1. Ensure the Hello Fairy lights are powered on and _not already connected to your phone app_
2. Try power cycling the Hello Fairy lights
3. If you use an ESPHome Bluetooth proxy, it can be left holding the connection after Home Assistant restarts, so the lights stop advertising. Reload the proxy under **Settings → Devices & services → ESPHome** (or power cycle the lights), then set **Idle Bluetooth disconnect delay** to a few seconds so it doesn't happen again
4. Check that Bluetooth is enabled on your Home Assistant host or Bluetooth proxies
5. Verify the device name starts with "Hello Fairy-" (in the logs). If the device advertises no name, add it manually with **Add Integration**
6. Try turning on logging and restarting Home Assistant:

```console
logger:
  default: warn
  logs:
    custom_components.hello_fairy_ble: debug
    #   for even more debug info, turn on
    # bleak: debug
    # homeassistant.components.bluetooth: debug
```

### Effect Not Working

1. Make sure the device is turned on before applying effects
2. Some effects may take a moment to activate
3. Try switching between color mode and effect mode

## Captured BSL78A curtain controls

The fork adds profile-scoped support for the captured `BSL78A` / firmware `4.5.1` two-curtain controller (400 LEDs, 20x20 per curtain). The exact device identity, command framing and vectors were revalidated from original vendor-app captures; the derived vectors are covered by the codec tests.

- Power, brightness, HSV and preset controls reuse the existing light entity but use the captured outgoing frame terminators for this profile. Legacy string-light and `25025` curtain framing is unchanged.
- Two switches expose image flip and the physical remote. Their state is read with the captured `E0/00` and `0F/00` queries; write echoes are also parsed, so `device_confirmed: true` reflects a device reply, not a guess.
- Actions `hello_fairy_ble.curtain_set_builtin_picture`, `hello_fairy_ble.curtain_set_music`, `hello_fairy_ble.curtain_sync_clock`, `hello_fairy_ble.curtain_configure_group` and `hello_fairy_ble.curtain_release_group` send the captured command bytes. Numeric picture fields (including speed at D8 offset 2) and clock offsets are not claimed to have verified visual meaning; physical behaviour has not been verified.
- Native text and custom static-image uploads remain out of scope for this increment; no placeholder entities or actions are added.

Original packet captures stay private and are not part of this repository. No capture or vendor code is required to run the integration.

## Native curtain text

The `hello_fairy_ble.native_text` action uploads short text through the controller's own DD/D3 text path. The captured sequence (DD setup, D3 configuration with acknowledgement, DD text, DD activation) is reproduced exactly; software bitmap text in Curtain Studio is a separate, unchanged feature and is never presented as native text.

- Text is limited to 1–15 ASCII printable characters because those are the glyphs and lengths present in the capture. Unsupported input is rejected before any write.
- `colour` must be one of the three captured D3 configurations: `[150,120,90]`, `[30,60,90]` or `[30,0,150]`.
- Only per-curtain native text is implemented. Native spanning text across grouped curtains has no captured evidence and is not claimed.
- Successful action completion means all four writes and the D3 acknowledgement completed; visible glyph output has not been physically verified.

## Static curtain images

`hello_fairy_ble.static_image` uploads one static 20x20 image using the captured A6/D0/DA sequence: 13 packets of 30 pixel records plus one final packet of 10, addressing all 400 pixels exactly once. `hello_fairy_ble.static_group_image` splits a 40x20 canvas into two ordered 20x20 tiles and uploads them sequentially.

- Provide 400 (or 800 for the group) protocol colour bytes, or RGB triples that are converted to the controller's one-byte hue/white/off format.
- Optional rotation/flip corrections are applied once before column-major wire addressing.
- A 95-byte DA packet capacity check runs on the active HA proxy connection before any write; there is no small-packet fallback and no automatic replay of an uncertain transfer.
- Images are static only. No animation upload, frame sequencing, playlist, editor or URL fetching is added.

## Virtual curtain groups

Create a group with **Settings → Devices & services → Add Integration → Hello Fairy Bluetooth Lights → Add a curtain group (virtual device)**. Select the already-added curtains, then set their left-to-right order in the next step. **Reconfigure** the group entry later to change membership or ordering.

The group appears as its own device with a light entity and picture **direction**, **speed** and **brightness** number entities. Each change retransmits the complete captured D8 picture configuration to all members and reports partial failures rather than whole-group success. The native group command (`20`) is reapplied after setup/reload once the profile is verified.

The older `hello_fairy_ble.curtain_configure_group` service and per-device options flow remain for compatibility, but the virtual group entry is the preferred method.

### Light Flickering While Connected

Some addressable LED strip controllers flicker or show random colors on the second half of the strip while Home Assistant holds the Bluetooth Low Energy connection open (and stop as soon as the integration is disabled/disconnected):

1. Open **Settings → Devices & services → Hello Fairy Bluetooth Lights → Configure** on that device and set **Idle Bluetooth disconnect delay** to `3`–`10` seconds so Home Assistant disconnects cleanly after sending commands.
2. If you use an onboard Bluetooth adapter on a Linux/SBC host, switching to an **ESPHome Bluetooth Proxy** (with `esp-idf`) can also provide cleaner BLE connection timing.

## Contributing

This integration is based on the protocol reverse-engineering work originally from my [`fairy.yaml` ESPHome configuration](https://community.home-assistant.io/t/control-hello-fairy-ble-string-lights-with-esphome). Contributions and improvements are welcome!

## License

This project is provided as-is for personal use. Please respect the original device manufacturer's terms of service.
