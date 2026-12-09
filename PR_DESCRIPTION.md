# Hello Fairy BLE 2.3.0

This release restores the curtain editor when Bluetooth identification fails, initializes light state in the background, and adds captured BSL78A controls.

- BSL78A firmware 4.4.1 adds built-in microphone music in Studio and the native-control action. Supersedes #31 and fixes #15.
- BSL78A firmware 4.5.1 adds profile-aware framing, picture and music controls, clock sync, flip and remote settings, native text and static image uploads, and virtual curtain groups.
- The release keeps the existing Preset number entity and restored values. String lights accept new preset reports after selecting a preset above 58. Virtual groups remain available alongside the individual Studio devices and actions.
- Studio opens saved curtain layouts immediately. Sending stays disabled while the layout includes unread devices. Remove an unread curtain from the layout to send to the remaining verified curtains.
- When Home Assistant first sees a light after startup, it reads status once in the background (#33). Manual refresh skips optional flip and remote reads on unsupported firmware. Native groups can recover during the first five minutes after host boot.
- The README includes the Studio screenshot from #32.

## Contributor credits

- **Tim Laing (@timlaing)** contributed the 4.5.1 app captures and protocol research, implementation, tests, and documentation across #23 through #29.
- **Nathan Rutman (@nzrutman)** contributed the Studio screenshot (#32) and startup status read (#33).
- **@jonasseiterle** reported the 4.4.1 issue and verified built-in microphone music mode 1 on their hardware in #15.

## Validation

- 523 pytest tests passed on each of Home Assistant 2026.9.3 and 2026.10.1. All 126 browser checks passed, along with Ruff, Prettier, and hassfest.
- The 4.5.1 coverage uses app-capture vectors and simulated Bluetooth replies. The complete feature set still needs physical verification.
