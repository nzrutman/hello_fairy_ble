# Hello Fairy Bluetooth Lights for Home Assistant

Control Hello Fairy string lights and curtains locally over Bluetooth. Use them like any Home Assistant light: turn them on or off, pick a color, dim them, or choose an animated effect. On supported models, **Hello Fairy Studio** also lets you paint patterns along a string or design pictures, animations, and playlists for one or more curtains.

![Hello Fairy string lights](string.jpg) ![Hello Fairy Studio](string_studio.jpg)

## Requirements and compatible devices

- **Home Assistant 2026.9.3 or newer**, with the [Bluetooth integration](https://www.home-assistant.io/integrations/bluetooth/) and a Bluetooth adapter or active ESPHome Bluetooth proxy within range of the lights.
- **String lights:** Models that advertise as `Hello Fairy-*` are discovered automatically. Linear strings that report DIY type 1 (single-row such as the 50-LED M4, or single-column such as the 99-LED PLined99) also support custom patterns, as does the 52-pixel M60 tree (DIY type 5). Some lights are sold under other brands, including Minetom; the brand name alone does not establish compatibility.
- **Curtains:** Studio artwork requires a 400-LED (20×20) or 900-LED (30×30, e.g. `BSL96` / `4.8.0`) curtain that reports DIY type 3. Music response, countdowns, and schedules depend on the model and firmware. A light that does not support Studio uploads can still use the standard light controls.

## Installation

1. **Install from Marketplace:** Search for **Hello Fairy** in the Home Assistant Settings → Marketplace (formerly HACS) and select **Download**. If it is not listed, add `https://github.com/nzrutman/hello_fairy_ble` as a custom repository of type **Integration**, then search again. **Or install manually:** Copy the [hello_fairy_ble folder](custom_components/hello_fairy_ble/) into `config/custom_components/`.
2. **Restart Home Assistant.**
3. Open **Settings → Devices & services** and configure the discovered light. If it is not shown, choose **Add integration → Hello Fairy Bluetooth Lights** and select your device. Some curtains advertise without a name and only appear in this manual list, as `Hello Fairy-XXXX` (the last four digits of the Bluetooth address).

## Usage

- **Everyday controls:** Open the light entity to change power, brightness, color, or effect. Choose from 14 named effects, such as **Fireworks** or **Candy Cane**, or use the separate **Preset** number to try other effects your device supports. The **Speed** slider adjusts animation speed from 0 to 100. Use **Refresh status** to request the device's current state after using its remote.
- **Curtain controls:** Picture, mode, music, image flip, and timer entities are only shown for curtains once the device type has been identified. Availability still depends on the curtain's model and firmware.
- **String patterns:** Open **Hello Fairy Studio** in the sidebar as an administrator, select a string, paint its bulbs, and choose **Send to lights**. Choose **Save as new** to make it a named light effect. To enter a pattern without painting, open **Configure → Add a pattern** on the integration entry and enter colors such as `red*5, white*5`. Saved effects can be selected on a dashboard or by name in a `light.turn_on` automation. See the [string pattern guide](STUDIO_GUIDE.md#string-patterns) for motion, editing tools, and action examples.
- **Curtain designs:** In Studio, select your curtains from left to right. Paint or import a picture, add text, or create an animation. A single verified `25025` curtain on firmware `4.7.2` or `4.8.0` accepts up to eight pictures. Save designs to the library to recall them with favorite buttons or play them in a playlist. The [Studio guide](STUDIO_GUIDE.md) covers layouts, clocks, messages, automations, and backups.

## BSL78A curtains

Hardware-specific controls depend on firmware:

- **4.4.1:** Built-in microphone music is available in Studio and through the [native curtain controls](STUDIO_GUIDE.md#native-curtain-controls).
- **4.5.1:** Built-in microphone music is available in Studio. The captured 400-LED, 20 by 20 curtain profile also adds picture controls, flip and remote settings, clock sync, native text, and static image uploads. The packet sequences were checked against app captures and simulated replies. The complete feature set still needs a hardware test.

To create a virtual curtain group, choose **Settings → Devices & services → Add integration → Hello Fairy Bluetooth Lights → Add a curtain group (virtual device)**, select the curtains, and set their left-to-right order. Use **Reconfigure** on the group to change its members or order. See [the Studio guide](STUDIO_GUIDE.md#captured-bsl78a-controls) for the upload and group actions.

## Troubleshooting

- **Light state after a restart:** When Home Assistant first sees the light over Bluetooth, it requests its status once in the background without turning it on or off. Setup does not wait for the light. If the read fails and the state stays `unknown`, use **Refresh status** to try again; there is no need to toggle the light.
- **Light not found:** Power on the lights, close the phone app to release its connection, and check that the adapter or proxy is in range. Try **Add integration** for an unnamed curtain. If a proxy holds the connection after a Home Assistant restart, reload it under **Settings → Devices & services → ESPHome** or power-cycle the lights.
- **Strip flickers or the phone app cannot connect:** Under the device's **Configure → Bluetooth connection**, set **Idle Bluetooth disconnect delay** to 3–10 seconds. The default (`0`) keeps the connection open. A short delay also helps prevent a proxy from holding the connection across restarts.
- **Connection stuck or a command times out:** Failed Bluetooth writes and missing command acknowledgements retire the connection so the next action can reconnect, even with idle disconnect disabled. A write is limited to 10 seconds. Failed commands and partial uploads are never replayed automatically. A disconnected link no longer blocks recovery after a cleanup error; a link that still reports connected must be released before a replacement is opened. If connection setup still fails after three attempts, check the lights' power, range, and adapter or proxy.
- **Studio missing or an upload blocked:** Check that the integration loaded, sign in as an administrator, and refresh the browser. Studio opens saved curtain layouts while it identifies the lights. Bring unread lights into range and select **Read device type**, or remove them from the layout to send a design to the remaining verified curtains. Check **Device status & last sent** for the reported model and layout. If an upload failed, check what the lights are showing before sending again; partial uploads are not retried automatically.
- **Need more detail?** Enable debug logging from the integration menu in **Settings → Devices & services**, reproduce the problem, then disable logging to download the log.

## Contributing

[Issues and pull requests](https://github.com/nzrutman/hello_fairy_ble) are welcome. For compatibility reports, include the model, firmware, LED count, Bluetooth adapter or proxy, and what you observed on the lights. See the [string protocol](PROTOCOL_STRING.md), [curtain protocol](PROTOCOL_CURTAIN.md), and [validation notes](VALIDATION.md) for packet details, tests, and hardware reports.

## License

This project is provided as-is for personal use. Please respect the original device manufacturer's terms of service.
