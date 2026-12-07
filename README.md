# NooDS-PSP

PSP port build automation for [Xiro28/NooDS-PSP](https://github.com/Xiro28/NooDS-PSP).

## Build

GitHub Actions fetches the upstream NooDS-PSP source, applies the PSP front-end and cartridge-save compatibility patches in this repository, builds with PSPDEV, and uploads **NooDS-PSP-EBOOT** containing `EBOOT.PBP`.

Run it from **Actions → Build NooDS for PSP → Run workflow**. Builds also run automatically when files are pushed to `main`.

## Install

Download the `NooDS-PSP-EBOOT` artifact from a successful Actions run, extract it, and copy the resulting `EBOOT.PBP` into a folder such as `PSP/GAME/NooDS/EBOOT.PBP` on the Memory Stick.

Place Nintendo DS BIOS/firmware files and legally obtained game dumps only where the emulator documentation instructs. This repository does not distribute copyrighted BIOS, firmware, or game files.

## Notes

A successful compile does not guarantee every game is compatible or full speed on PSP hardware. Save-type detection and game compatibility still need testing on a real PSP.
