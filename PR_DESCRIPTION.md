# Hello Fairy BLE 2.3.0

This release brings the BSL78A work and the Studio screenshot into one update.

- BSL78A firmware 4.4.1 adds built-in microphone music in Studio and the native-control action. Supersedes #31 and fixes #15.
- BSL78A firmware 4.5.1 adds profile-aware framing, picture and music controls, clock sync, flip and remote settings, native text and static image uploads, and virtual curtain groups.
- The release keeps the existing Preset number entity and restored values. String lights accept new preset reports after selecting a preset above 58. Virtual groups remain available alongside the individual Studio devices and actions.
- The README includes the Studio screenshot from #32.

## Contributor credits

- **Tim Laing (@timlaing)** contributed the 4.5.1 app captures and protocol research, implementation, tests, and documentation across #23 through #29.
- **Nathan Rutman (@nzrutman)** contributed the Studio screenshot in #32.
- **@jonasseiterle** reported the 4.4.1 issue and verified built-in microphone music mode 1 on their hardware in #15.

## Validation

- Home Assistant 2026.9.3 and 2026.10.1 suites and the Studio browser suite ran locally.
- The 4.5.1 coverage uses app-capture vectors and simulated Bluetooth replies. The complete feature set still needs physical verification.
