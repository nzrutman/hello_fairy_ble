# Release candidate validation

> Generated with [aurora@aurora-smart-home (ha-integration-dev skill)](https://github.com/tonylofgren/aurora-smart-home)

## 2.5.2

- M60 tree (`0.0.1`, 52 pixels, DIY type 5) profile recognition, byte-for-byte official-app packet capture vectors, and status brightness decoding are covered in `tests/ha/test_string_m60.py` (#48).
- Single-column DIY type 1 string support (`columns=1` and `rows == led_count`, e.g. `PLined99` `4.0.1`, 99 LEDs) was hardware-verified by @Zodsmar (#50) and is covered by simulated profile-gate, upload (79 + 20 pixels), and rejection diagnostic tests.
- Simulated local BlueZ tests cover a 512-byte acquired MTU with a stale 20-byte characteristic write limit for string pattern uploads while keeping non-BlueZ 20-byte links blocked (#47).
- Pending CI verification on Python 3.14 (`pytest-homeassistant-custom-component` `0.13.366` and `0.13.372`), Chromium browser suites, Ruff, Prettier, and hassfest.

## 2.5.1

- Python 3.14 on Linux passed all 581 tests with each version of `pytest-homeassistant-custom-component` (`0.13.366` and `0.13.372`). Both runs reported a pytest-socket warning in `test_connection_form_serializes[empty]`.
- All ten Chromium test suites passed. Ruff lint and format checks passed. Prettier passed on the staged files exported with LF line endings.
- Discovery tests cover manual setup, older entries without unique IDs and devices added while confirmation is open. Existing duplicate entries are left untouched.
- Simulated BlueZ tests cover a 512-byte MTU with a reported 20-byte write limit and rejection of insufficient capacity.

## Hardware verification: 30×30 (900-LED) `BSL96` / `4.8.0` curtain

Physical testing on a 900-LED 30×30 curtain (`model=BSL96`, `firmware=4.8.0`, `led_count=900`, `columns=30`, `rows=30`, `diy_type=3`) behind an ESPHome Bluetooth proxy on Home Assistant verified:

- `AA 00` device info (`aa001d342e382e3042534c39360000000000000000000003841e011e02030107e0`, extension tag `07` width `0`, no tag `08`) and `AA 01` status brightness decoding directly as percent (`100.0%`).
- Full-frame 30×30 static DIY upload (12 `DA` packets: 11×242 B + 1×98 B, column-major `x * 30 + y`, detailed corner-to-corner artwork).
- 30×30 two-picture animation upload (`D7`/`DA`/`DC`, 24 `DA` packets across slots 1 and 2). A physical 4-picture upload test using the `25025` multi-picture `D0` count sequence (`D0 05 64 64 04`) did not play all four frames on `BSL96 / 4.8.0` (only 2-picture animations worked), so `animation_frame_limit` remains `2`.
- Built-in microphone music mode (`0x03`, mode 3) without extension tag `08`.
- Native write-action check: `inspect` queries (`0x0C`, `0xDD`, `0x06`, `0x07`), `clock_sync` (`0x05` echo), `timer` single-slot write/readback (`0x06`/`0x07`), and preset speed `0x0C` (`10%` vs `100%` via the Speed number entity on `Fireworks` scene 17) worked on hardware. However, `countdown` (`0x04`) did not report a matching `countdown_seconds` in `AA 01` status readback whether off (`power=False` and `power=True`) or on (`power=False`), so `BSL96 / 4.8.0` is conservatively gated to `inspect` + `music` (like `BSL78A`) rather than unlocked in `RESEARCHED_PROFILES`.

## Automated checks (2.3.0)

- 523 tests passed on Home Assistant 2026.9.3 and 523 on 2026.10.1 in offline Python 3.14 containers. Each run reported one blocked socket warning during Home Assistant dependency setup for the options-flow test.
- 126 browser checks passed in headless Edge. Coverage includes a failed identification read while the restored curtain layout stays open, and removing an unread curtain before sending to the verified curtains.
- Ruff, Prettier, and hassfest passed. Hassfest found one integration and zero invalid integrations.
- Startup status tests cover a light already visible before setup, a later Bluetooth advertisement, manual retry after failure, and cancellation on unload.

The combined release includes the captured BSL78A controls, the separate additive music path for firmware 4.4.1, and the Studio screenshot.

- Check profile identification from a disconnected start, retention of the Preset number entity, and Studio discovery and status with a loaded virtual group.
- The firmware 4.5.1 codec, text, static image and group tests use captured vectors and simulated replies. Visible behavior of the complete feature set is pending a hardware test.

- Simulated BLE tests cover `4.4.1` capability inspection, additive-checksum music with status readback, and rejection of malformed extension tails and clock, countdown, speed and timer actions on that profile.
- The `4.5.1` device-info capture from @timlaing (#23) tests rejection of that firmware by the additive native controls. Its captured music command uses a `BB` terminator.
- The reporter confirmed music mode 1 and status readback on physical `4.4.1` hardware with their local patch (#15). The integration's regression tests use simulated BLE replies.

## Automated checks (2.2.0)

- Ruff 0.15.14 lint (`ruff check --no-cache .`) and format (`ruff format --check --no-cache .`) pass locally.
- Prettier 3.6.2 formatting check (`npx prettier --end-of-line auto --check "custom_components/hello_fairy_ble/frontend/*.js" "tests/browser/*.cjs"`) passes locally.
- Offline browser/helper workflow checks pass locally (`npm run test:browser` with Playwright), covering Curtain Studio, drawing tools, library controls, orientation, movement preview, finishing, panel layouts, native controls, string editor, and post-restart device identification.
- Home Assistant test suites (`tests/ha/`, Python 3.14 on HA 2026.9.3 and 2026.10.1) and `hassfest` run via GitHub Actions CI on the 2.2.0 PR.

New 2.2.0 test coverage in `tests/ha/` exercises:
- `25025 / 4.7.2` researched profile acceptance alongside `25025 / 4.6.0`, rejection of unresearched profiles, and `decode_extensions()` parsing `{"music_mode": 3}` from the captured `25025 / 4.7.2` `AA 00` notification (#16).
- Curtain preset range `1-130`, `set_preset()` immediate `_update_callback()`, protection against remapped 20x20 curtain `AA 01` status notifications overwriting a selected preset, preservation of `current_preset` on `set_power(False)`, and `HelloFairyPresetNumber` `RestoreEntity` persistence across restarts (#20).
- All string-light pattern, `set_string_pattern`, saved effect, Configure options menu, `device_profile` persistence, and unified Hello Fairy Studio tests merged in #18.

Physical hardware confirmation: `25025 / 4.7.2` `AA 00` capability payload was captured by @DaHotmailer (#16) and `0x05`/`0x20` wire compatibility on `25025 / 4.7.2` was previously verified by @Blackdiamond5 (#14); native controls on `4.7.2` and presets > 58 / `RestoreEntity` (#20) await reporter testing on physical curtains.

## Automated checks (2.1.1)

- Ruff 0.15.14 lint (`ruff check --no-cache .`) and format (`ruff format --check --no-cache .`) pass locally on the combined 2.1.1 branch.
- Prettier 3.6.2 formatting check (`npx prettier --end-of-line auto --check "custom_components/hello_fairy_ble/frontend/*.js" "tests/browser/*.cjs"`) passes locally.
- 98 offline browser/helper workflow checks pass locally (`npm run test:browser` with Playwright): 27 Studio checks, 13 drawing-tool checks, 13 advanced library checks, six orientation checks, 10 movement-preview checks, 12 backup/layout/playback finishing checks, eight combined panel-layout/native/import-interlock checks, and nine native-control checks.
- Home Assistant test suites (`tests/ha/`, Python 3.14 on HA 2026.9.3 and 2026.10.1) and `hassfest` run via GitHub Actions CI on PR #13.

New 2.1.1 test coverage in `tests/ha/` exercises:
- Command `0x0C` framing (`aa0c01SSCC`) with clamping (`0..100`), power-on settle before speed writes, unchanged `current_speed` on BLE write failure, unsolicited `0x0C` notification updates without granting `native.py` `scene_speed_supported`, `HelloFairySpeedNumber` metadata/icon/availability/zero-value/out-of-range guards, playlist stop ordering before speed writes, and coordinator data propagation across `set_speed`, `inspect_native`, and `set_native("scene_speed", ...)`.
- Per-device **Idle Bluetooth disconnect delay** (`idle_disconnect_seconds`, `0..600`, default `0`): persistent link when `0`, automatic idle disconnect after delay and seamless reconnect on next command, timer reset across rapid commands, protection of active `_diy_transfer_client` transfers, explicit `disconnect()` timer cleanup, `HelloFairyOptionsFlow` bounds/persistence, coordinator wiring, and diagnostics reporting (`transport.idle_disconnect_seconds`).
- In-step multi-curtain two-picture animation uploads (#14): synchronized packet order across curtains with one shared clock (`05`) and `GROUP_ALONE_PACKET` (`20`), canonical lock acquisition order, duplicate-curtain rejection, preflight and slot-limit refusal before any writes, no replay on link loss, and `StudioLibrary` fallback to sequential upload when unavailable.
- Nameless curtain discovery in `config_flow.py` (#17): listing named curtains alongside unnamed curtains advertising a MAC-embedded `49535343-<mac>-9fafd205e455` service UUID (including `name=None`), ignoring unrelated ISSC devices, creating entries titled `Hello Fairy-XXXX`, and aborting with `no_devices_found` when no matching devices exist.

Physical hardware confirmation: in-step two-curtain animation uploads were confirmed by @Blackdiamond5 on two `25025` / `4.7.2` curtains (`400 LEDs, 20x20, diy_type 3`) via an ESPHome Bluetooth proxy on Home Assistant 2026.7.4 (same wire sequence applied to 2.0.0); nameless curtain setup and control were confirmed by @dpetzel on Home Assistant via an ESPHome Bluetooth proxy (`Hello Fairy-1322`); universal `0x0C` speed slider behavior across non-curtain models (#12) and **Idle Bluetooth disconnect delay** on flickering strip hardware (#8) await reporter confirmation.

## Automated checks (2.1.0)

- 293 tests passed on real Home Assistant **2026.9.3**, Python 3.14, test plugin 0.13.366 (offline `hello-fairy-ha-tests:2026.9.3` container, `293 passed in 8.14s`).
- 293 tests passed on real Home Assistant **2026.10.1**, Python 3.14, test plugin 0.13.372 (offline `hello-fairy-ha-tests:2026.10.1` container, `293 passed in 7.89s`).
- 97 helper/browser workflow checks passed with Node and headless Edge using Playwright 1.62.1: 27 Studio checks (including incompatible device profile rendering), 13 drawing-tool checks, 13 advanced library checks, five orientation checks, 10 movement-preview checks, 12 backup/layout/playback finishing checks, eight combined panel-layout/native/import-interlock checks, and nine native-control checks.
- Official hassfest passed (`ghcr.io/home-assistant/hassfest:latest`, offline container): 1 integration, 0 invalid integrations, no warnings.
- Ruff 0.15.14 lint/format and Prettier 3.6.2 (`--end-of-line auto` on Windows CRLF checkout) format checks passed.

The 2.1.0 update adds 22 real-HA regressions on top of the 271 v2.0.0 tests: local BlueZ `_acquire_mtu()` acquisition on fresh and reused verified connections, caching after acquisition, fail-closed rejection on low acquired MTU or acquisition error/timeout, `CancelledError` propagation, reported device-profile details in DIY-blocked errors without leaking MAC addresses, light brightness preservation across `set_color_rgb`/`set_preset`/`set_brightness`/`async_turn_on` (single color/preset write without white flash, explicit `0` brightness preserved, stale `current_preset` cleared outside preset mode, 0.1s power-on delay before standalone brightness), the diagnostic **Refresh status** button and `hello_fairy_ble.refresh_status` service preserving active playlists, and shared `HelloFairyConnectionPool` LRU slot eviction/waiting/error recovery/coordinator unregistration across multi-curtain setups. Browser coverage verifies incompatible device profile display in **Device status & last sent**.

For 2.1.0 hardware confirmation: the BlueZ `_acquire_mtu()` pattern in `#9` matches the fix tested on hardware by the issue reporter; the new explicit status sync, light-control fixes, profile diagnostics, and 2-slot LRU proxy connection sharing have automated validation only until confirmed on physical lights (`#8` half-strip flicker and `#10` 832-LED tree support remain open pending reporter hardware diagnostics/captures).

## 2.0.0 automated checks (baseline)

- 271 tests passed on real Home Assistant **2026.9.3**, Python 3.14, test plugin 0.13.366.
- 271 tests passed on real Home Assistant **2026.10.1**, Python 3.14, test plugin 0.13.372.
- 97 helper/browser workflow checks passed with Node and headless Edge using Playwright 1.62.1: 27 original Studio checks, 13 drawing-tool checks, 13 advanced library checks, five orientation checks, 10 movement-preview checks, 12 backup/layout/playback finishing checks, eight combined panel-layout/native/import-interlock checks, and nine native-control checks.
- Official hassfest passed: one integration, zero invalid integrations, no warnings (image digest `sha256:4b1adfb1e0a37710af0390708eb8000230b80b2193ccffbeed0a901fa9765181`).
- Ruff 0.15.14 lint/format and Prettier 3.6.2 format checks passed.

HA tests use the actual framework, service validation, HTTP and authenticated WebSocket APIs, with simulated BLE clients. Browser checks use a local mock HA connection. These do not contact the user's Home Assistant or lights. Python tests ran in containers with networking disabled. GitHub CI passed both HA jobs and the Chromium browser job for the original PR revision eaa375e on 27 October 2026. The 2.0.0 review follow-up is checked locally and will receive its own hosted CI results after pushing.

Tests cover model/MTU gating, capture-shaped framing, brightness compatibility, bounded connection retries and cleanup, no partial replay, ordered multi-device failure, entry cleanup, admin authorization, static-file serving, image editing, saved designs, animation controls and phone layout.

The rc2 additions test persistent library reload without starting playback, failed-save rollback, replacement/deletion guards, malformed designs/durations and limits, serial playlist uploads/settings before holding, graceful Stop, failure without replay, ordinary controls taking over, admin-only editing, and automation actions. Browser coverage includes the actual library component with mocked HA responses; playlist execution itself is covered by real-framework Python tests.

The rc3 additions cover multiple-playlist storage migration/selection, finite cycles and final designs, shuffle, queued navigation, saved favorite targets and HA button creation, orientation parity and logical artwork preservation, minute clock stop, paginated messages and explicit restoration, icon-only notifications, invalid requests preserving an existing job, compact revision/orientation state, explicit playlist automation IDs, and malformed library isolation from ordinary controls. Drawing checks cover bounds, clipping, wrap, hue mapping, transforms, undo, local edits and separate animation frames. This is automated evidence, not hardware confirmation of the new displays.


The rc4 additions cover strict complete-library validation and atomic restore/merge with remapped references, private backup boundaries, named layouts without writes, pause/resume remaining-time preservation and queued-navigation races, progress retention on failure, privacy-filtered diagnostics, local preview cleanup/nonmutation, and combined-panel import interlocks. Backend tests use real HA; all radio calls remain simulated.

The rc5 additions cover strict device-info extension parsing, exact researched profile restrictions, connection-specific notifications/capability grants, advertised device-microphone music with ACK and complete status verification, read-only scene-speed discovery with known-preset gating and value readback, font discovery without upload, explicit clock echo verification, countdown status/cancel, both timer banks, UTC+08/local conversion, single-slot readback and preservation of unrelated schedules, and no command replay after errors. UI checks cover explicit single-target inspection, disabled unsupported controls, strict bounds, mobile layout, and interlocks with editor/status/import/layout actions. Unanswered capability queries remain unavailable. No BLE commands were sent to real lights during development.

The 2.0.0 review follow-up adds 18 real-HA service regressions with a running Studio playlist: invalid frame length/colors, missing or conflicting pixel colors, malformed animation frames, invalid playback combinations, invalid/duplicate virtual targets, missing targets across every DIY service, and valid manual takeover. Invalid requests leave the same playlist task holding without new writes; a valid request stops playback before writing. The maintainer independently confirmed ordinary string-light controls and unsupported-curtain rejection on their hardware, and ran the earlier 253-test/97-check suites successfully.

## Physical evidence and release checks

On 16 October 2026, after delivery of rc5, the tester reported that the release had been validated. This records the tester's release-level confirmation on the curtain/ESPHome proxy setup. No separate feature-by-feature checklist, extended reliability run or future schedule-execution report was supplied. The limitations below remain documented.

The user reported successful physical testing of rc3 in this conversation: “i did test it, all good.” That confirmation is recorded for rc3. Earlier explicit confirmations included ordinary power/presets, complete single-curtain images, combined 40×20 images and native two-picture playback. No new Bluetooth capture or APK evidence was needed for rc4.

New rc4 and rc5 behavior has automated coverage and is covered by the subsequent general release-validation report, without an individual hardware checklist: playlist pause/resume and progress, named layouts, complete-library backup/import, estimated local preview, and the newly added native music/speed/timing controls. The preview is deliberately a browser simulation and is never claimed to match measured native timing. Diagnostics and editing/backup actions issue no new BLE queries or writes.

The focused rc5 physical check is a single-curtain Energy music response after explicit capability inspection, described in STUDIO_GUIDE.md. Hardware timing, schedule persistence/execution and the additional rc4 library/playback behavior remain outside the existing rc3 confirmation. Existing rc3 hardware confirmation should not be discarded or re-labelled as untested.

Unverified limits remain: other firmware/DIY types, direct adapters, extended-load radio reliability, in-step uploads on 2.1.x hardware or beyond two curtains, pixel readback and future HA/ESPHome releases. These are separate from the user's successful test of the supported setup.

In-step two-curtain animation uploads were confirmed by a contributor on two 400-LED 20×20 curtains behind one ESPHome Bluetooth proxy (Home Assistant 2026.7.4, the same wire sequence applied to 2.0.0): pictures in the right order and in step over several evenings of playlists, with an offset that is barely visible on some pictures. Automated tests cover the 2.1.x code.

## Reproducing checks

Use Python 3.14 on Linux. Install `pytest-homeassistant-custom-component==0.13.366` or `==0.13.372`, run `python tests/install_dependencies.py`, then `pytest tests/ha -q`. The helper installs that HA version's Bluetooth/USB/network/frontend dependencies.

For Studio, use Node 22+: `npm ci`, `npx playwright install chromium`, then `npm run test:browser`. On Windows with Edge, set `PW_CHANNEL=msedge`. Reports/screenshots go to `test-results/browser`.

Use Ruff 0.15.14: `ruff check --no-cache .` and `ruff format --check --no-cache .`. JavaScript: `npm run format:check`. HACS and official hassfest workflows are included.
