# Release 2.2.0: 25025 / 4.7.2 native profile (#16), preset limit 128 & persistence (#20), and version bump

This release prepares **v2.2.0** on top of `main` (`43640cb`, which includes string-light patterns & unified Hello Fairy Studio from PR #18 and the ESPHome proxy idle-disconnect tip from PR #21):

### Changes

- **Allowlist `25025` / firmware `4.7.2` for native curtain controls (Issue #16):**
  - Update `is_researched_profile()` in `native_capabilities.py` to accept both `("25025", "4.6.0", 400, 20, 20, 3)` and `("25025", "4.7.2", 400, 20, 20, 3)` after decoding @DaHotmailer's captured `AA 00` notification (`music_mode: 3`), and update the refusal message in `native.py`.
  - Add unit tests in `tests/ha/test_native_effects.py`.
- **Curtain preset limit 128, immediate state sync, and `RestoreEntity` (Issue #20):**
  - Raise `MAX_PRESET` to `128` in `const.py`, `api.py` (`set_preset`), and `number.py` (`HelloFairyPresetNumber`).
  - Call `self._update_callback()` at the end of `HelloFairyAPI.set_preset()` so `number.*_preset` updates immediately after setting a preset.
  - Keep `self.current_preset` when turning off (`set_power(False)`) and add `RestoreEntity` support to `HelloFairyPresetNumber` so the preset number survives power-off and Home Assistant restarts (clearing restored values once color or music mode takes over).
  - Add API and entity tests in `tests/ha/test_api.py` and `tests/ha/test_light_and_sync.py`.
- **Version 2.2.0 Bump & Release Notes:**
  - Bump version to `2.2.0` across `manifest.json`, `__init__.py`, `api.py`, `studio.py`, frontend modules/headers (`device-status.js`, `editor.js`, `panel.js`), `tests/browser/string-editor.cjs`, `tests/browser/studio.cjs`, `README.md`, `STUDIO_GUIDE.md`, `VALIDATION.md`, and `CHANGELOG.md` (organizing PR #18, Issue #16, and Issue #20 under `## 2.2.0`).

### Validation

- Ruff 0.15.14 lint (`ruff check --no-cache .`) and format (`ruff format --check --no-cache .`) pass locally.
- Prettier 3.6.2 check (`npx prettier --end-of-line auto --check ...`) passes locally.
- Offline browser/helper suite passes locally (`npm run test:browser`).
- GitHub Actions CI (`home-assistant` on `0.13.366` and `0.13.372`, `browser`) runs on this PR.
