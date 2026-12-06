# Release 2.1.1: Speed control (#12), idle BLE disconnect (#8), in-step multi-curtain sync (#14) & nameless curtain discovery (#17)

This release bundles all pending `2.1.1` updates on top of `v2.1.0` (`9a212b7`):

### Changes

- **Universal Speed number entity (`0x0C`, PR #12 by @jr4):** Add `CMD_SPEED = 0x0C` (`const.py`), `HelloFairyAPI.set_speed()` (`api.py`), `HelloFairyApiData.current_speed` / `HelloFairyCoordinator.set_speed()` (`coordinator.py`), and `HelloFairySpeedNumber` (`number.py`, 0-100 slider) with English, German, and Spanish translations, while fixing speed `0` preservation, immediate state push (`expect_ack=False`), `0x0C` notification decoding, `native.py` `scene_speed` capability sync, `mdi:speedometer`, `device_discovered` availability, and `0..100` bounds validation before stopping active playlists.
- **Configurable Idle BLE Disconnect (Issue #8):** Add `HelloFairyOptionsFlow` (`idle_disconnect_seconds`, `0-600` seconds, default `0` to preserve existing persistent-connection behavior) with English, German, and Spanish translations, schedule `disconnect_if_idle()` cleanup in `HelloFairyAPI` after commands finish when `idle_disconnect_seconds > 0` (canceling on new commands, active DIY transfers, or explicit `disconnect()`), and report `idle_disconnect_seconds` in `diagnostics.py`.
- **In-step multi-curtain two-picture animations (PR #14 by @Blackdiamond5):** Add `set_two_picture_animations_in_step()` (`api.py`), `async_set_two_picture_animations_in_step()` (`coordinator.py`), and `StudioLibrary._upload()` integration (`library.py`) so two-picture animations split across curtains and started from Library, Favorites, or Playlists receive a shared clock (`0x05`), the `0x20` "alone" group-place packet, and lockstep upload/playback packets, with canonical lock ordering, duplicate-curtain rejection, preflight/slot-limit fallback to sequential upload before any write, and no replay after link loss.
- **Nameless curtain discovery in Add Integration (PR #17 by @dpetzel):** Allow adding Hello Fairy curtains that advertise no Bluetooth name from **Add Integration** by matching the MAC-embedded `49535343-<mac>-9fafd205e455` service UUID (with `name=None` safety guard and rejection of unrelated `49535343-` devices) and titling them `Hello Fairy-XXXX` from the last four characters of their address.
- **Tests, Docs & Version Bump:** Include full unit/integration regressions across `tests/ha/test_api.py`, `tests/ha/test_config_flow.py`, `tests/ha/test_light_and_sync.py`, and `tests/ha/test_library.py`; bump versions to `2.1.1` across `manifest.json`, `__init__.py`, `api.py`, `studio.py`, frontend modules/header, `tests/browser/studio.cjs`, `CHANGELOG.md`, `README.md`, `STUDIO_GUIDE.md`, `PROTOCOL.md`, `NATIVE_EVIDENCE.md`, and `VALIDATION.md`.

### Validation

- Ruff 0.15.14 lint (`ruff check --no-cache .`) and format (`ruff format --check --no-cache .`) pass locally.
- Prettier 3.6.2 check (`npx prettier --end-of-line auto --check ...`) passes locally.
- 98 offline browser/helper checks pass locally (`npm run test:browser`).
- GitHub Actions CI (`home-assistant` on `0.13.366` and `0.13.372`, `browser`, and `hassfest`) runs on this PR.
