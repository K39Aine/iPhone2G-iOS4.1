[English](README.md) | [简体中文](README.zh-CN.md) | [Flashing Guide (EN)](FLASHING.md) | [刷入教程 (简体中文)](FLASHING.zh-CN.md)

# Flashing & Tethered Boot Guide (English)

This guide explains how to build, flash the custom iOS 4.1 (`8B117`) RootFS to NAND, and tethered-boot an **iPhone 2G (`iPhone1,1` / `M68AP`)** cleanly and safely on **macOS only** (no Windows or iREB required).

> **Read Before Proceeding**:
> - **This guide is very experimental. You are responsible for any harm done to your devices.**
> - **The device needs to be running activated iOS 3.1.3 prior to flashing. Flashing uses erase restore (`-e`) and erases all existing NAND data on your iPhone 2G.**
> - **Baseband and NOR untouched by default** (`-e -c -x -R`, zero `.bbfw` files, and stock 3.1.3 `LLB`/`iBoot` retained inside `all_flash`). Your original 3.1.3 NOR bootchain and 2G baseband stay intact unless you explicitly opt into `--untethered` (which still never touches the baseband).
> - **All known hardware & usability issues fixed**: Wi-Fi (including reconnect), iTunes sync, DeepSleep, Loudspeaker, Microphone, Vibrator, Passcode Persistence across reboot, Accelerometer/Proximity/Ambient Light sensors, and Serial/Model display are all verified working on real iPhone 2G hardware.
> - **Optional modes**: Jailbreak + Cydia + OpenSSH (`--jailbreak`), Untethered Cold Boot (`--untethered`), SpringBoard toggles (`--homescreen-wallpaper`, `--multitasking`, `--battery-percentage`), and Verbose Boot (on by default; pass `--no-verbose-boot` to boot with the stock Apple logo).

---

## Recommended Workflow: Interactive Kit `./flash_m68.sh` (Finder-Shielded)

Modeled after **Legacy-iOS-Kit**, `./flash_m68.sh` wraps the entire workflow cleanly:
- **Immediately pauses macOS Finder device agents** (`AMPDevicesAgent`, `AMPDeviceDiscoveryAgent`, `MobileDeviceUpdater`) on startup so Finder never steals **WTF Mode (`0x1222`)** into normal unpwned DFU, and **automatically resumes them on exit** (pass `--no-finder` to keep them paused after exit, or `--resume-finder` to resume immediately).
- Automatically tracks device state and captures your **ECID** in Pwned DFU.

```zsh
./flash_m68.sh
```

Main menu overview:
- **`[1] Build Custom iOS 4.1 Firmware`**: Auto-downloads `iPhone1,2_4.1_8B117_Restore.ipsw` from Apple's CDN via `curl`, prompts for local/drag-and-drop `iPhone1,1_3.1.3_7E18_Restore.ipsw`, verifies SHA-256 checksums, lets you toggle Home Screen Wallpaper, Multitasking, Battery Percentage, Jailbreak + Cydia + OpenSSH (`--jailbreak`), Untethered NOR candidates (`--untethered`), and Verbose Boot (default `Y`; answer `n` for `--no-verbose-boot` stock Apple logo), then runs `./build_all.sh`.
- **`[2] Flash iOS 4.1 to iPhone 2G`**: Guides you through Pwnage 2.0 (`WTF 0x1222 -> Pwned DFU`) -> 4.1 Restore Ramdisk (`PID=0x1290`) -> Standard or Jailbreak RootFS flash (with optional Untethered NOR install confirmation) -> Boot.
- **`[3] Advanced Options`**: Tethered Boot (supports `--no-verbose-boot`), Pwnage 2.0 DFU only, Ramdisk only, RootFS flash only (`-x`), USB diagnostics / `ideviceinfo` / `idevicesyslog`, Safe Untethered iBoot RAM test (`./scripts/test_untethered_ram.sh`), and Stock 3.1.3 restore.

> The step-by-step CLI instructions below remain available for scripting and single-step debugging.

---

## Prerequisites

1. **Host OS & Build Dependencies**: macOS (verified on `macOS 15.8.3` `x86_64`; bundled `tools/macos/*` are universal `x86_64` + `arm64` binaries), Python 3.11+, Xcode Command Line Tools (`xcode-select --install`), and `pycryptodome` (`pip3 install -r requirements.txt`).
2. **Download & Prepare**: Extract the Release archive (`iPhone2G-iOS4.1-release.zip`, which contains **zero Apple or modified firmware**) or clone the repository, clear macOS Gatekeeper quarantine, and enter the folder:
   ```zsh
   unzip iPhone2G-iOS4.1-release.zip
   xattr -dr com.apple.quarantine iPhone2G-iOS4.1
   cd iPhone2G-iOS4.1
   ```
3. **Zero Windows / Zero iREB (Native macOS Pwnage 2.0)**:
   - `./build_all.sh` automatically generates `out/WTF.s5l8900xall.pwned.dfu` (Pwnage 2.0, `SRTG: iBoot-636.66.3x`, matching Legacy-iOS-Kit `device_s5l8900xall()`).
   - `./scripts/tethered_boot.sh --pwn` and `./flash_m68.sh` temporarily suspend macOS Finder device agents (`AMPDevicesAgent`, `AMPDeviceDiscoveryAgent`, `MobileDeviceUpdater`) so macOS does not hijack `WTF Mode (0x1222)`.
   - **S5L8900 USB tip**: On Apple Silicon or USB-C Macs, use a **simple USB-C-to-USB-A adapter/dongle** rather than a multi-port dock/hub if DFU/WTF fails to enumerate cleanly.
   - *(Optional fallback: iREB `iPhone 2G` mode on Windows still works if desired.)*
4. **Stock IPSWs**: Place both unmodified official Apple IPSWs in `ipsw/` (see [`ipsw/README.md`](ipsw/README.md)), or let `./flash_m68.sh` auto-download `iPhone1,2` 4.1:
   - `ipsw/iPhone1,1_3.1.3_7E18_Restore.ipsw`
   - `ipsw/iPhone1,2_4.1_8B117_Restore.ipsw`
5. **Build locally first**:
   ```zsh
   ./build_all.sh
   ```
   Verify `out/` contains `WTF.s5l8900xall.pwned.dfu`, `iBSS.m68ap.pwned.dfu`, `iBSS.m68ap.stock.dfu`, `iBEC.m68ap.4.1.dfu`, `DeviceTree.m68ap.4.1.img3`, `kernelcache.m68ap.4.1.img3`, `ramdisk_4.1_restore.img3`, and `custom_ipsw_4.1_m68ap/`.
   You can also dry-run all script checks offline without touching USB:
   ```zsh
   ./flash_m68.sh --dry-run
   ```

---

## Step 1: Enter Pwned DFU Directly on macOS (Pwnage 2.0)

1. **Start `--pwn` BEFORE holding the buttons** so Finder device agents are already suspended when `WTF Mode (0x1222)` enumerates:
   ```zsh
   ./scripts/tethered_boot.sh --pwn
   ```
2. Follow the prompt to put your USB-connected iPhone 2G into **WTF Mode (`0x1222`)**:
   - Hold `Power + Home` together for ~10s until the screen goes black (hold ~2s longer).
   - Release `Power`, keep holding `Home` for ~10s until `[OK] Detected WTF Mode (0x1222)` appears.
3. The script uploads `out/WTF.s5l8900xall.pwned.dfu`, waits for **Pwned DFU (`0x1227`)**, verifies **`SRTG: iBoot-636.66.3x`** and **`CPID: 0x8900 / BDID: 0x00 (m68ap)`**, and prints **`Detected ECID: 0x...`** (save this for Step 3).
4. *(Optional)* Verify patched `iBSS` preflight:
   ```zsh
   ./scripts/tethered_boot.sh --check
   ```
   Expected output includes `[OK] Pwnage 2.0 Pwned DFU confirmed (SRTG: iBoot-636.66.3x).` and `[OK] Pwned DFU check PASSED: patched iBSS booted into Recovery Mode.`
   *(Note: if your iPhone 2G is already in `WTF Mode (0x1222)`, running `--check`, `--ramdisk`, or `./scripts/tethered_boot.sh` also runs Pwnage 2.0 automatically.)*

---

## Step 2: Boot the 4.1 Restore Ramdisk & Verify USB Enumeration (`PID=0x1290`)

With the device in Pwned DFU (or Pwned Recovery from Step 1 `--check`):

```zsh
./scripts/tethered_boot.sh --ramdisk
```

What happens:
1. Uploads patched `iBSS` -> `iBEC` -> `DeviceTree.m68ap.4.1.img3` -> `ramdisk_4.1_restore.img3` (`standardMuxOnly` + patched `asr`) -> `kernelcache.m68ap.4.1.img3`.
2. Boots the 4.1 Restore Ramdisk on the phone (screen shows verbose kernel logs ending in `restored_external` startup).
3. Polls macOS `ioreg IOUSB` up to 30 seconds for **`PID=0x1290` (`iPhone 2G Normal/Restore Mode`)**.

If `PID=0x1290` does not appear within 30 seconds:
- Unplug and re-plug the 30-pin USB cable **once** (leaving the Ramdisk running on the phone), then check again:
  ```zsh
  ./scripts/tethered_boot.sh --usb-check
  ```

---

## Step 3: Flash the Custom iOS 4.1 RootFS to NAND

Once `--usb-check` confirms `PID=0x1290`, flash the custom RootFS using your device ECID from Step 1:

```zsh
./scripts/flash_4.1_rootfs.sh --ecid 0x<YOUR_ECID>
```

Safety & integrity checks enforced automatically by `flash_4.1_rootfs.sh`:
- Verifies `out/custom_ipsw_4.1_m68ap/` with `idevicerestore --ipsw-info` (`iPhone1,1`, `ChipID: 8900`, `BoardID: 00`, `Model: m68ap`, `4.1 / 8B117`).
- Scans `out/custom_ipsw_4.1_m68ap/` and **aborts immediately** if any `.bbfw` exists.
- Verifies `PID=0x1290` (`4752`) on IOUSB before starting, and saves full verbose logs to `work/flash_m68_<timestamp>.log`.
- Invokes `tools/macos/idevicerestore -i <ECID> -e -c -x -R -d -d -d -y out/custom_ipsw_4.1_m68ap/`:
  - `-x`: strictly excludes all NOR and Baseband updates.
  - `-c`: custom firmware mode.
  - `-e`: erase restore (clean NAND partition + RootFS flash).

### Troubleshooting USB Handle Conflicts on macOS
If `idevicerestore` fails to claim the Restore Ramdisk over system `/var/run/usbmuxd`:
1. Try `--exclusive-usb`:
   ```zsh
   ./scripts/flash_4.1_rootfs.sh --ecid 0x<YOUR_ECID> --exclusive-usb
   ```
2. Probe private `usbmuxd`:
   ```zsh
   ./scripts/flash_4.1_rootfs.sh --probe-only
   ```
3. Temporarily unload system `com.apple.usbmuxd` and `com.apple.deviceinterfaced` (requires `sudo`; automatically restored on exit):
   ```zsh
   ./scripts/flash_4.1_rootfs.sh --ecid 0x<YOUR_ECID> --stop-system-usbmuxd
   ```

When flashing completes, the device reboots automatically. Because NOR retains stock 3.1.3 bootloaders, proceed to Step 4.

---

## Step 4: Tethered Boot into iOS 4.1

1. Run Pwnage 2.0 on macOS and enter WTF/DFU Mode (`Power + Home` 10s -> `Home` 10s):
   ```zsh
   ./scripts/tethered_boot.sh --pwn
   ```
2. Boot iOS 4.1 from NAND:
   ```zsh
   ./scripts/tethered_boot.sh
   ```
3. Verbose kernel logs scroll on screen, followed by SpringBoard boot into **iOS 4.1 (`8B117`)**.
4. Verify USB device connection & inspect live syslog from macOS:
   ```zsh
   ./scripts/tethered_boot.sh --usb-check
   ./tools/macos/ideviceinfo
   ./tools/macos/idevicesyslog > m68_4.1_syslog.txt
   ```
   - *Reminder*: Every time the phone fully powers off or reboots, run `./scripts/tethered_boot.sh --pwn` while holding `Power + Home` (10s) -> `Home` (10s), then `./scripts/tethered_boot.sh`. Your NAND `/private/var` data stays preserved across tethered boots!

---

## Diagnostic Kernelcaches (Optional / For Developers)

If you build with `./build_all.sh --diag-variants` (or `python3 scripts/patch_bootchain.py --diag-variants`), diagnostic kernelcaches are written to `out/diag/` and can be tested without reflashing NAND via `--kc`:

```zsh
# Example: persistent on-screen verbose console + H5/cdevsw IOLog breadcrumbs
./scripts/tethered_boot.sh --kc out/diag/kernelcache.m68ap.4.1.h5_screenlog.img3

# Example: boot without MuxIOH5Adapter / Sandbox H5 patches
./scripts/tethered_boot.sh --kc out/diag/kernelcache.m68ap.4.1.noh5.img3
```

---

## Returning to Stock iOS 3.1.3

NOR and the 2G baseband were never modified:
1. Enter DFU or Recovery Mode (`Power + Home` 10s).
2. Download or supply unmodified `ipsw/iPhone1,1_3.1.3_7E18_Restore.ipsw` (see [`ipsw/README.md`](ipsw/README.md)) and restore it via Finder / `idevicerestore` (`./tools/macos/idevicerestore -e ipsw/iPhone1,1_3.1.3_7E18_Restore.ipsw`) or `./flash_m68.sh` -> `[3] Advanced Options` -> `[7] Restore Stock Apple iOS 3.1.3`.
