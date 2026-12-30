# Changes

> Generated with [aurora@aurora-smart-home (ha-integration-dev skill)](https://github.com/tonylofgren/aurora-smart-home)

## 2.5.2

- Recognize single-column DIY type 1 string lights (`columns=1` with `rows == led_count`, such as the 99-LED `PLined99` on firmware `4.0.1`) in String Studio and `hello_fairy_ble.set_string_pattern`, and include `columns` in string profile rejection diagnostics (#50, reported and hardware-tested by @Zodsmar).
- Add custom string pattern support for the 52-pixel `M60` tree (`0.0.1`, DIY type 5), verified against an official-app packet capture (#48 by @kleveker).
- Apply the acquired local BlueZ MTU write-capacity resolution from #47 to string pattern uploads when Bleak reports a stale 20-byte characteristic limit.

## 2.5.1

- Prevent Bluetooth discovery from adding a second entry for a manually configured light, including older entries without a unique ID (#45).
- Use the acquired local BlueZ MTU for curtain uploads when Bleak still reports its default 20-byte write size. Proxy limits remain unchanged (#47).

## 2.5.0

- Add `30x30` (900-LED) DIY type 3 curtain support, verified on `BSL96` firmware `4.8.0` over an ESPHome Bluetooth proxy. Generalize full-frame static uploads (12 `DA` packets), two-picture animations, virtual multi-curtain frames, per-curtain orientation and hidden edges, clock and message rendering, saved designs, and the Studio canvas editor across `20x20` and `30x30` curtains, and enable Studio capability inspection and built-in microphone music on `BSL96` `4.8.0` (#42 by @diegoosorno).
- Improve recovery of BLE connections: disconnected clients no longer leave cleanup permanently blocked, failed or stalled writes (10s bound) and missing ACKs retire the connection without replaying partial commands, and setup timeouts allow room for proxy GATT discovery (#43 by @nzrutman).

## 2.4.0

- Support native animations with up to eight pictures on a single `25025` curtain running firmware `4.7.2` or `4.8.0`. Studio, saved designs, playlists, and the existing animation action use the verified picture-count sequence. Thanks to @bowow92 for the Bluetooth capture, tested patch, and hardware verification in #37, and @jiriks74 for confirming `4.8.0` in #40.
- Allowlist `25025` 400-LED 20x20 curtains on firmware `4.8.0` for Studio native controls and built-in microphone music after verifying @jiriks74's `AA 00` capability payload reports `music_mode: 3` (#40).
- Add built-in microphone music to Studio for BSL78A curtains on firmware 4.5.1. Studio uses the firmware-specific command framing and verifies the settings the curtain reports. Physical testing on 4.5.1 is still pending. (#35)
- Add per-curtain hidden edges for shortened or partly obscured curtains, contributed by @brjanicek. Studio fits designs, messages, and clocks inside the largest continuous visible area. The clock keeps all four digits on 17- and 18-column layouts. (#36)
- Keep the integration entry's **Configure** button wired to device options instead of opening Hello Fairy Studio, and fix **Bluetooth connection** options form serialization so **Idle Bluetooth disconnect delay** opens without a frontend error (#39, thanks to @denmaus for reporting and @nzrutman for the selector fix).
- Hide inapplicable curtain control entities on string lights, remove stale curtain entities when a device is identified as a string, and generalize Add Device setup wording from curtains to devices (#41 by @nzrutman).

## 2.3.0

- Restore saved curtain layouts in Studio even when a light has yet to report its type. Edit and preview while identification runs, then remove unread curtains or identify them to send a design.
- Read each light's state once in the background when Home Assistant first sees it after startup. A failed read leaves **Refresh status** available (#33).
- Fix native group recovery during the first five minutes after the host boots. Limit optional flip and remote readbacks to supported curtains.
- Add the Studio screenshot to the README (#32).
- Add profile-specific command framing for BSL78A firmware 4.5.1. Identify the controller on a new connection before selecting the checksum (#23).
- Add captured picture, microphone music, clock, flip, and remote controls. Include flip and remote readback tests (#24, #25).
- Add the native text and static image actions, including a two-curtain static canvas (#26, #27).
- Add virtual curtain groups with ordered membership and group light and control entities, and document the captured capabilities (#28, #29).
- Keep the Preset number entity and its restored values alongside the new controls. Apply new preset reports on identified string lights.
- Enable built-in microphone music mode on BSL78A firmware `4.4.1` 400-LED 20x20 curtains (DIY type 3), including valid device-info replies without a microphone tag. (#15).

Thanks to **Tim Laing (@timlaing)** for the BSL78A 4.5.1 captures, protocol research, implementation, tests, and documentation (#23 through #29), **Nathan Rutman (@nzrutman)** for the Studio screenshot (#32), and **@jonasseiterle** for reporting the 4.4.1 issue and checking music mode 1 on hardware (#15).

## 2.2.0

- Bump the integration, Studio header and browser module cache versions to 2.2.0.
- Allowlist firmware `4.7.2` on `25025` 400-LED 20x20 curtains (`("25025", "4.7.2", 400, 20, 20, 3)`) in `is_researched_profile()` after verifying @DaHotmailer's `AA 00` capability payload reports `music_mode: 3` (#16).
- Raise the preset number entity and `set_preset()` limit from `58` to `130`, emit an immediate `_update_callback()` in `set_preset()`, prevent remapped 20x20 curtain `AA 01` status notifications from overwriting a selected preset, preserve `current_preset` across `set_power(False)`, and restore the last known preset across Home Assistant restarts via `RestoreEntity` (#20, reported by @Nohis321).
- Document ESPHome Bluetooth proxy idle-disconnect delay recommendations in `README.md` (#21 by @dpetzel).
- Add string-light patterns for single-row DIY type 1 string lights (#18 by @rgregg, e.g. model M4, firmware 3.1.2):
  - New `hello_fairy_ble.set_string_pattern` action: colours as text (names, `#RRGGBB`, `hNNN` hues, `white`,
    `off`, `*N` runs), repeat or stretch fill, motion (still, scroll forward/backward, blink, breathe), speed,
    brightness, an optional `pattern` to show a saved one and `save_as` (admin only) to save it.
  - Named patterns are kept in the entry options, edited from **Configure** and listed in the light's effect list.
    **Configure** now opens a menu: **Bluetooth connection** (the idle disconnect delay) and the pattern steps.
  - Uploads use the D0/DA sequence hardware-tested on strings by vfxsoup/fairy-lights. Changing brightness while
    a pattern from HA shows re-uploads it instead of sending the preset command.
  - String profiles report scene brightness in percent (it was divided by 10).
  - A pattern upload sets the **Speed** entity to the pattern's speed. Moving the Speed slider (`0x0C`) while
    a pattern shows changes its motion speed on the lights, and a later brightness re-upload keeps that speed.
  - Saving patterns refreshes the effect list without dropping the BLE connection; changing the idle disconnect
    delay still reloads the entry.
- One admin sidebar panel, **Hello Fairy Studio** (formerly Curtain Studio, same `/hello-fairy-studio` address),
  edits every device: the device picker chooses the editor. Picking curtains opens the curtain editor; picking
  a string light opens the new string-light editor, which paints patterns LED by LED: drag painting,
  saturated-hue/white/off colour picker, fill, repeat selection, mirror, flip, shift, undo/redo, motion,
  speed, brightness, a preview, Send to lights (via `set_string_pattern`) and save/update/load/delete of the
  named patterns kept in the entry options. A chosen device whose type has never been read opens neither editor:
  the panel shows **Identifying device…**, reads the type itself when the light is discoverable, then opens the
  editor it needs. The reported device profile is kept in the config entry (`device_profile`) so the type is
  known after a restart, and is replaced when a later read reports a different one.
  `/hello-fairy-strings` is a hidden alias that opens the panel with a string light selected.
- `hello_fairy_ble/studio/devices` now reports each device's `kind` (`curtain`, `string` or `unknown`),
  `led_count` and `current_pattern`. New admin websocket commands `hello_fairy_ble/strings/patterns`,
  `.../save_pattern` and `.../delete_pattern` never contact the lights.
- The light's effect only names a preset or pattern in preset mode; setting a colour, preset or effect clears
  the pattern name.
- Brightness re-uploads a pattern only on string lights, and only one HA uploaded and still owns (a curtain
  showing a Studio picture keeps the preset path).
- `save_as` and the Configure pattern editor strip and validate names: at most 64 characters and 100 saved
  patterns. German and Spanish translations cover the new options.
- The string preview draws only while it animates, and stops when the motion is still, the tab is hidden or
  reduced motion is requested.

## 2.1.1

- Bump the integration, Studio header and browser module cache versions to 2.1.1.
- Add a universal **Speed** number entity (`0-100` slider, command `0x0C`) for preset speed control across all Hello Fairy devices (based on PR #12) with the following fixes:
  - Preserve speed `0` in `native_value` instead of treating `0` as falsy/`unknown`.
  - Push coordinator state immediately after sending command `0x0C` (`expect_ack=False`, since `0x0C` does not emit a 4-byte ACK) and refresh `current_speed` from `0x0C` device notifications or Curtain Studio native inspection without weakening `native.py`'s session capability gate.
  - Use `mdi:speedometer`, gate availability on `device_discovered`, validate range before stopping active Studio playlists, add German and Spanish entity translations, and add unit/HA integration tests.
- Add a per-device **Idle Bluetooth disconnect delay** option (`0-600` seconds, default `0` to stay connected) under **Configure** so LED strip controllers that flicker while holding an active BLE link (#8) can automatically close the connection after commands finish and free the BLE link for phone-app/remote use.
- Upload two-picture animations split over several curtains and started from the Library, Favorites or Playlists in step (#14): every curtain gets the same clock (`05`), the official app's single-curtain group place (`20`) and each upload/playback packet at the same moments, then restarts on picture 1 together, so curtains no longer change pictures out of phase. Falls back to the previous one-after-the-other upload, with no in-step write sent, when the curtains exceed the shared BLE connection slots or one fails its DIY preflight.
- Allow adding Hello Fairy curtains that advertise no Bluetooth name, only a MAC-embedded `49535343-<mac>-9fafd205e455` service UUID, from **Add Integration** (#17). They are named `Hello Fairy-XXXX` after the last four characters of their address.

## 2.1.0

- Bump the integration, Studio header and browser module cache versions to 2.1.0.
- Acquire the negotiated ATT MTU on local BlueZ adapters (`_acquire_mtu`) before preflight checks so direct Linux Bluetooth adapters are not falsely blocked at the default MTU 23 (#9).
- Add an explicit diagnostic **Refresh status** button entity and `hello_fairy_ble.refresh_status` service to query current device state (command `01`) without polling at startup or interrupting active Studio playlists (#1).
- Fix standard light controls: preserve existing or requested brightness in `set_color_rgb`, eliminate the intermediate white-flash `set_brightness` call when turning on with `rgb_color` or `effect`, keep preset mode active when dimming, avoid coercing explicit `0` brightness to `50`, clear stale `current_preset` outside preset mode, and wait 0.1s after power-on when applying standalone brightness (#8).
- Surface the device-reported hardware profile (`model`, `firmware`, `led_count`, `columns`, `rows`, `diy_type`) in DIY-blocked errors/logs and in Curtain Studio's **Device status & last sent** panel while keeping the strict 400-LED 20×20 DIY type 3 safety gate (#10).
- Add shared LRU BLE connection slot management (`HelloFairyConnectionPool`, keeping at most 2 active Hello Fairy connections open and evicting the least-recently-used idle device) so 4+ lights can share a single 3-slot ESPHome Bluetooth proxy reliably without exhausting connection slots.
- Keep live BLE connections that already negotiate sufficient MTU/write capacity in DIY preflight without forcing an uncached GATT reconnect; when capacity is insufficient or low, wait 1.5s after cache clear before uncached discovery (with a 25s timeout) and format bare `TimeoutError` failures cleanly.
- Show each curtain's Home Assistant device name alongside its Bluetooth name in Curtain Studio, and fix overlapping controls in the **Installation corrections** section.
- Request connectable Bluetooth advertisements only (`connectable=True`), refresh the target `BLEDevice` via `ble_device_callback` on each connect/retry, and pause briefly after BLE slot eviction so multi-curtain setups with passive scanners and ESPHome proxies route reliably through connectable proxies.

## 2.0.0

- Bump the integration, Studio header and browser module cache versions to 2.0.0.
- Restore original string-light documentation, protocol details, troubleshooting, contribution history and License wording; document Studio in an additive section.
- Restore still-applicable API/coordinator comments and remove generated-attribution headers from the existing API, coordinator, light and number modules.
- Validate and normalize DIY service payloads and resolve all target coordinators before stopping a running playlist. Invalid inputs and missing targets now leave playback running without writes; valid requests still stop it before taking over.
- Add active-playlist regression coverage for invalid pixel/frame/animation/playback/virtual-frame requests, missing targets and valid manual takeover.

## 1.1.0rc5

- Add integrated experimental native controls with one-curtain explicit capability inspection and an exact model/firmware gate.
- Add built-in microphone music modes only when advertised by the device, with status verification and no phone audio streaming.
- Add preset speed only after a genuine capability reply and current built-in-scene status, with readback verification.
- Add explicit device-clock synchronization, a one-time power countdown/cancel, and single-slot device schedules after both timer banks are read successfully.
- Convert schedules through the APK's UTC+08 time basis with weekday rollover; document fixed-offset and daylight-saving limits.
- Inspect font support without exposing unverified native text transfers, true firmware pause, scene loops or device storage writes.
- Keep capability discovery tied to the current connection and preserve the existing working controls, image preflight and bounded connection recovery.
- Include a sanitized native-protocol evidence audit and one controlled music-response check. rc3 was physically confirmed by the user; the user subsequently reported release validation of rc5. Per-feature and long-term execution evidence remains separate.

## 1.1.0rc4

- Add named curtain layouts and validated complete-library JSON backup/import, with safe merge and explicit replacement.
- Add a separate local estimated movement preview with no device writes, no automatic playback and reduced-motion support.
- Add playlist pause/resume that freezes remaining hold time and honors queued navigation without re-uploading the current design.
- Show per-curtain transfer completion, current design/cycle and remaining hold time; preserve partial counts on error.
- Block competing Studio sends/status/layout changes during an import and preserve the editor draft.
- Add allowlisted Home Assistant diagnostics without images, private names/addresses or new BLE queries.
- Record the user's successful rc3 test report separately from unconfirmed rc4 hardware behavior.

## 1.1.0rc3

- Add pixel text, local time snapshots, hue palettes and custom palette input.
- Add curtain/rectangular drawing selections, region patterns/fill/erase, mirroring, centered rotation and tile repetition; edits stay local and undoable.
- Persist per-curtain clockwise rotation and flips, applied once at Studio/backend output while saved artwork remains portable.
- Add favorite recall with explicit saved targets and generated Home Assistant button entities.
- Add up to 20 named playlists, finite cycles, shuffle, queued next/previous and an optional final design.
- Add minute-resolution clock and paginated text/icon notifications with an optional explicit final saved design, using existing guarded full-frame transfers.
- Add automation actions for recall, navigation, messages, clocks and explicit playlist IDs.
- Keep shared clients current using compact status/revision checks; do not repeatedly download image catalogs.
- Retain ordinary controls, MTU/model preflight, bounded connection setup and no partial-transfer replay. Native animation hardware limits remain unchanged.

## 1.1.0rc2

- Add a persistent shared design library with named thumbnails, replacement and deletion, and editor recall without writes.
- Add one HA-owned ordered playlist with per-step hold time, repeat, graceful stop and automation start/stop actions. It continues with the browser closed and never resumes automatically after restart.
- Stop background playback before manual light/preset/Studio controls or integration unload. Preserve transfer errors even if Stop was requested during a failing upload.
- Bound storage and playlist sizes, validate saved frame/settings data and refuse deletion of referenced designs.
- Retain every feature from the combined rc1 candidate below.

## 1.1.0rc1

- Bundle Curtain Studio with the integration: image import, painting, patterns, saved designs and ordered multi-curtain layouts.
- Add capture-shaped full-frame and two-picture native uploads, guarded by fresh model information and verified transport capacity.
- Add APK-derived movement, speed and DIY brightness controls, with timestamped device status distinct from upload history.
- Bound connection setup retries; clean up failed clients, stop sequential transfers at the first failure and avoid partial image replay.
- Use config-entry runtime data and preserve existing entity identifiers and standard command formats.
- Share validated brightness decoding between Studio and HA entities; retain legacy scaling for unverified models.
- Add real HA framework tests, browser workflow tests and CI; declare minimum HA 2026.9.3.

Experimental release candidate: physical regression on this package and native-control verification remain outstanding. See VALIDATION.md.
