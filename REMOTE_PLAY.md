# Android → PSP Remote Play

This experiment is isolated on the `android-psp-stream` branch. It does not change the NooDS build, `main`, or the existing `ds-psp` branch.

## Components

- Android host source: [Sunshine for Android](https://github.com/nanaoniiiii/sunshine), pinned to `v2026.12.10.2`.
- PSP client source: [Moonlight PSP](https://github.com/k4idyn/Moonlight-PSP), pinned to the upstream v1.5.0 source commit `e5c5a0e1d2bc1d075160252ac1b3a637db2c716f`.

Sunshine for Android captures the Android display, hardware-encodes the stream, and uses Shizuku for remote touch/mouse/keyboard input. Moonlight PSP receives the stream, decodes H.264 using the PSP's AVC hardware, and sends PSP controller input back to the host.

## Build artifacts

GitHub Actions on this branch builds:

- `Sunshine-Android-APKs`: installable Android APK variants.
- `Moonlight-PSP-EBOOT`: `EBOOT.PBP` **and** its matching `moonlight_me_helper.prx`.

The PSP helper PRX is required. Keep it in the same directory as `EBOOT.PBP`.

## First-use setup

1. Install the Sunshine for Android APK on the Galaxy S25.
2. Install and start Shizuku. Grant Sunshine the Shizuku permission when prompted.
3. Give Sunshine screen-capture permission and start its host service.
4. Connect the PSP and phone to the same local network. The PSP's Wi-Fi is 2.4 GHz only; the router must allow local devices to communicate.
5. On the PSP, copy both build outputs into `ms0:/PSP/GAME/Moonlight/`.
6. Launch Moonlight on the PSP, discover/add the phone, and complete the PIN pairing shown by Sunshine.
7. Start with the Balanced preset. It is the intended first test for smoothness; try Quality only after the link is stable.

For screen streaming, H.264 is the required host codec. The PSP client documents Baseline/CAVLC or Main/CABAC and uses the stream's PPS to select its hardware decode mode.

## PSP firmware note

Moonlight PSP's v1.5.0 documentation lists ARK-4 on firmware 6.60/6.61 as its supported target. This build does not flash or modify PSP firmware. Check compatibility with the installed custom firmware before changing anything.

## Limitations to expect

- The PSP's 2.4 GHz Wi-Fi and small display are the main constraints; this is not expected to match modern 60 FPS remote-play devices.
- Some Android apps protect their screens from capture, so protected content may appear black.
- Games with touch-only controls may need a suitable PSP input mapping. Not every game-specific multi-touch gesture can be represented by the PSP's physical controls.
- This project has not yet been validated on the Galaxy S25 and a physical PSP together. The first build is a compatibility test, not a claim of proven device support.

## Source licences

Both upstream projects are GPL-3.0. Their original source and license files remain available in the linked repositories.
