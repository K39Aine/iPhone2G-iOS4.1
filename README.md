[English](README.md) | [简体中文](README.zh-CN.md) | [Flashing Guide (EN)](FLASHING.md) | [刷入教程 (简体中文)](FLASHING.zh-CN.md)

# iPhone 2G (`M68AP`) — iOS 4.1 (`8B117`) Port

A reproducible binary-patching toolchain and release kit for running **iPhone 3G (`iPhone1,2` / `N82AP`) iOS 4.1 (`8B117`)** on the original **iPhone 2G (`iPhone1,1` / `M68AP`, S5L8900)** — defaulting to **lossless tethered boot** (zero NOR/baseband writes), with **optional Jailbreak + Cydia (`--jailbreak`)**, **optional Untethered Cold Boot (`--untethered`)**, **optional SpringBoard toggles**, and **optional Verbose Boot** (on by default; pass `--no-verbose-boot` for the stock Apple logo).

> **Important Safety Guarantee**:
> - **Zero `.bbfw` baseband firmware files** are ever included or flashed in any mode (`--jailbreak` or `--untethered` included; hard preflight check).
> - **Default Tethered Mode (`-x`)**: Zero NOR flash writes/erases (`LLB`/`iBoot` remain stock 3.1.3 `7E18`), and the 4.1 kernel's `AppleEffaceableNOR` is redirected to pure RAM.
> - **Optional Untethered Mode (`--untethered`)**: Replaces only NOR `LLB` (`69,632 B`), GPT-patched `iBoot`, and hybrid `DeviceTree` (`649,944 B` total vs stock `654,308 B`, `~300 KiB` free before NVRAM @ `0xFC000`), requires explicit double confirmation (`--write-nor-untethered --confirm-nor-write`), and never touches the baseband.
> - **Fully Reversible**: Because the S5L8900 BootROM is immutable and the baseband is untouched, holding `Power + Home` (10s) -> `Home` (10s) for DFU/Recovery and restoring stock `iPhone1,1_3.1.3_7E18_Restore.ipsw` cleanly returns the phone to stock iOS 3.1.3.

---

## Current Status (All Known Issues Fixed)

Tested and verified on real iPhone 2G (`iPhone1,1` / `M68AP`) hardware:

| Component / Feature | Status | Details & Notes |
|---|---|---|
| Physical Buttons | **Working** | Power/Hold, Home/Menu, Volume Up/Down, and Mute/Ringer switch all work normally |
| Multitouch Display | **Working** | S5L8900 `spi2` multitouch controller and 3.1.3 firmware preserved |
| 30-Pin Dock / USB | **Working** | USB mux enumeration (`0x05ac:0x1290`), charging, `idevicesyslog`, and `ideviceinfo` work |
| Cellular Baseband | **Working** | `MuxIOH5Adapter` + `Sandbox.kext` H5 fix verified: reads IMEI, `SIMStatus: Ready`, receives **2G cellular signal** (`04.05.04_G`) |
| Wi-Fi (incl. Reconnect) | **Working** | `AppleMRVL868x` connects and reconnects smoothly on real hardware |
| Bluetooth | **Working** | Powers on cleanly (`BTServer` / `BlueTool` / `AppleBasebandUserClient`) |
| Battery Telemetry | **Working** | PMU battery percentage and charging status report accurately |
| Rear Camera | **Working** | Captures photos properly |
| 3.5mm Headphone Jack | **Working** | Audio output over wired headphones works (`hp_detect` active) |
| Passcode Lock & Persistence | **Working** | **Fixed!** Works across reboots (including 4-digit simple passcode) via `keybagd` `effaceable_bag1.bin` + `main()` always-load / skip `fatality()` NOPs |
| Host iTunes / USB Sync | **Working** | Syncs cleanly over USB |
| Sleep / DeepSleep | **Working** | **Fixed!** Resolved `AppleSerialMultiplexer::bsdIoctl` `0x803483e8 -> 0x8034841e` branch collision via `0x80333A34` trampoline |
| Bottom Loudspeaker | **Working** | **Fixed!** Transplanted 3.1.3 M68AP `VirtualAudio` (with 3 iOS 4.1 compatibility patches) + 4.1 `CommCenter` M68 baseband audio routing |
| Microphone | **Working** | **Fixed!** Built-in microphone recording works cleanly |
| Vibrator | **Working** | **Fixed!** Hooked `mediaserverd` `_CMSessionMgrVibrateForSystemSound` (`0xb788 -> 0x1a04`) to call `CoreTelephony` `_CTServerConnectionSetVibratorState` |
| Sensors (Accelerometer / Proximity / ALS) | **Working** | **Verified!** Rotation (`LIS302DL`), Proximity (`Z1F50`), and Ambient Light Sensor (`TSL2561`) all function properly |
| Serial Number / Model Info | **Working** | **Fixed!** Preserved compiler-merged `""` literal (`iBEC @ 0x7bf0`, `iBoot @ 0x11f30`) for `FindNode(0, "", &root)`; `SerialNumber`, `ModelNumber`, `RegionInfo`, and `MLBSerialNumber` display in Settings and `ideviceinfo` |
| Cydia / Jailbreak + OpenSSH (`--jailbreak`) | **Optional (Working)** | 12 audited `8B117` kernel patches + Cydia, APT, dpkg, MobileSubstrate, and OpenSSH (verified on real hardware) |
| Untethered Cold Boot (`--untethered`) | **Optional (Working)** | Verified M68AP 3.1.3 LLB + GPT-patched iBoot cold-boots iOS 4.1 without USB tethered boot (verified on real hardware) |
| SpringBoard Feature Toggles | **Optional (Working)** | `--homescreen-wallpaper`, `--multitasking`, and `--battery-percentage` supported in `M68AP.plist` |
| Verbose Boot (`-v`) | **Optional (Default ON)** | Scrolling kernel logs enabled by default; pass `--no-verbose-boot` (or answer `n` in `./flash_m68.sh`) to boot with the **stock Apple logo** |

---

## Repository Layout

```text
iPhone2G-iOS4.1/
├── README.md                    # English documentation (default)
├── README.zh-CN.md              # Simplified Chinese documentation
├── FLASHING.md                  # English flashing & tethered boot guide
├── FLASHING.zh-CN.md            # Simplified Chinese flashing & tethered boot guide
├── LICENSE                      # MIT License (+ notes on bundled GPL/LGPL tools)
├── requirements.txt             # Python dependencies (pycryptodome)
├── build_all.sh                 # One-command reproducible build pipeline
├── flash_m68.sh                 # Interactive macOS build/flash/boot CLI (with Finder shield)
├── ipsw/
│   └── README.md                # Required stock IPSW filenames & SHA-256 hashes
├── scripts/
│   ├── unpack_ipsw.py           # Decrypts kernelcaches, DeviceTrees, iBoot from stock IPSWs
│   ├── parse_dt.py              # Binary DeviceTree decoder & structural diff tool
│   ├── analyze_kernels.py       # Mach-O & __PRELINK_INFO kext analyzer
│   ├── vfdecrypt.py             # Pure-Python encrcdsa v2 DMG decryptor
│   ├── hfs_audit.py             # Pure-Python UDIF blkx + HFS+/HFSX reader
│   ├── decrypt_and_audit_fs.py  # Decrypts 3.1.3 RootFS, 4.1 RootFS, 4.1 Restore Ramdisk
│   ├── build_hybrid_dt.py       # Generates M68AP + 4.1 hybrid DeviceTree IMG3
│   ├── patch_bootchain.py       # Patches LLB/iBSS/iBEC/iBoot and 4.1 kernelcache (--no-verbose-boot supported)
│   ├── patch_ramdisk_usb.py     # Patches 4.1 Restore Ramdisk USB mode, asr check, SystemPartitionSize=800 MiB
│   ├── build_custom_ipsw.py     # Patches 4.1 RootFS (incl. vibrator/keybagd/toggles) -> out/custom_ipsw_4.1_m68ap/
│   ├── build_m68_jb.py          # Optional Jailbreak + Cydia + OpenSSH IPSW/kernel -> out/custom_ipsw_4.1_m68ap_jb/
│   ├── build_m68_untethered.py  # Optional M68AP Untethered NOR LLB/GPT-iBoot staging -> out/untethered_m68ap/
│   ├── test_untethered_ram.sh   # Safe zero-NOR-write RAM fsboot harness for untethered iBoot
│   ├── tethered_boot.sh         # Native Pwnage 2.0 (--pwn) & tethered loader (--check, --ramdisk, --jb, --no-verbose-boot, --dry-run)
│   └── flash_4.1_rootfs.sh      # Safe NAND RootFS flasher (-e -c -x -R, --jailbreak, --write-nor-untethered --confirm-nor-write, zero .bbfw)
└── tools/
    └── macos/                   # Prebuilt universal (x86_64 + arm64) CLI utilities & dylibs
        ├── dmg, hfsplus, xpwntool, irecovery, idevicerestore, idevicesyslog, ideviceinfo, usbmuxd
        └── lib/
```

No Apple copyrighted files, IPSWs, firmware images, or personal device identifiers are included in this repository. All outputs are deterministically generated from the two official Apple IPSWs you supply in `ipsw/`.

---

## Local Build Environment & Dependencies

### Verified Build Host Environment
- **OS**: macOS `15.8.3` (Build `24H241`, `x86_64`; bundled tools in `tools/macos/` are **universal `x86_64` + `arm64`** Mach-O binaries)
- **Python**: `Python 3.11.5`
- **Python Packages**: `pycryptodome 3.20.0` (`pip3 install -r requirements.txt`)
- **Compiler / Disassembler Tools**: Xcode Command Line Tools (`Apple LLVM version 17.0.0` `objdump`, installed via `xcode-select --install`)
- **Bundled macOS CLI Tools (`tools/macos/`)**:
  - From `xpwn`: `xpwntool`, `dmg`, `hfsplus` (linked only against system `libz` / `libbz2` / `libSystem`)
  - From `libimobiledevice`: `irecovery`, `idevicerestore`, `idevicesyslog`, `ideviceinfo`, `usbmuxd` + all 7 `@executable_path/lib/*.dylib` shared libraries (`libimobiledevice`, `libirecovery`, `libusbmuxd`, `libimobiledevice-glue`, `libplist`, `libtatsu`, `libideviceactivation`)
- **Native macOS DFU Entry (Zero Windows / Zero iREB)**:
  - `./build_all.sh` generates `out/WTF.s5l8900xall.pwned.dfu` (Pwnage 2.0, `SRTG: iBoot-636.66.3x`, matching Legacy-iOS-Kit `device_s5l8900xall()`).
  - `./flash_m68.sh` and `./scripts/tethered_boot.sh --pwn` suspend macOS Finder device agents (`AMPDevicesAgent`, `AMPDeviceDiscoveryAgent`, `MobileDeviceUpdater`) so macOS never steals `WTF Mode (0x1222)` before Pwnage 2.0 runs. On USB-C / Apple Silicon Macs, use a simple USB-C-to-USB-A dongle rather than a multi-port hub if WTF/DFU enumeration is finicky.

### Reproducing the Build

> **Release Package Note**: The Release archive (`iPhone2G-iOS4.1-release.zip`) packages the build/flashing scripts, universal macOS CLI tools, and documentation with **zero Apple or modified firmware**. Unzip it (or clone this repository), place the two official IPSWs into `ipsw/` (or run `./flash_m68.sh` `[1]` to auto-download `iPhone1,2` 4.1), and build locally.

1. Install Python dependency and Xcode CLI tools:
   ```zsh
   xcode-select --install
   pip3 install -r requirements.txt
   ```
2. Place both unmodified official Apple IPSWs into `ipsw/` (see [`ipsw/README.md`](ipsw/README.md)):
   - `ipsw/iPhone1,1_3.1.3_7E18_Restore.ipsw` (`SHA-256: ae27cb853cb57ba679f576400bee71ffe689ccd55763383ec8b9c6f422874e4e`)
   - `ipsw/iPhone1,2_4.1_8B117_Restore.ipsw` (`SHA-256: c3b82ba016c633bfe3b52b6758e3c208135c32bbd33c54790c84d37d21dee3e9`)
3. Run the full build (or launch `./flash_m68.sh` for interactive setup + flashing):
   ```zsh
   ./build_all.sh
   ```
   Optional flags:
   - `--jailbreak` / `--jb`: also build the Jailbroken + Cydia + MobileSubstrate + OpenSSH (`--no-openssh` to omit SSH; `--stashing` to enable Legacy-iOS-Kit stashing) kernelcache & IPSW (`out/custom_ipsw_4.1_m68ap_jb/`).
   - `--untethered`: also build M68AP Untethered NOR candidates & staging IPSWs under `out/untethered_m68ap/` (never auto-flashed).
   - `--no-verbose-boot`: omit `-v` and `debug=0x14e` from normal boot-args so iOS 4.1 boots with the **stock Apple logo** instead of scrolling kernel logs (Verbose Boot is **on by default**).
   - `--homescreen-wallpaper`: enable home screen wallpaper in `M68AP.plist` (off by default like stock ARMv6 4.1).
   - `--multitasking`: enable iOS 4 multitasking (`multitasking=True`) in `M68AP.plist`.
   - `--battery-percentage`: enable battery percentage toggle (`gas-gauge-battery=True`) in `M68AP.plist`.
   - `--diag-variants`: also generate bisection/screen-logging diagnostic kernelcaches under `out/diag/` (such as `noh5`, `h5trace`, `h5_screenlog`).

4. Proceed to **[`FLASHING.md`](FLASHING.md)** (or **[`FLASHING.zh-CN.md`](FLASHING.zh-CN.md)**) or run `./flash_m68.sh`.

---

## Technical Deep Dive

### 1. Bootchain (`scripts/patch_bootchain.py`)
Extracted from stock `3.1.3` (`iBoot-636.66.33` — `LLB`, `iBSS`, `iBEC`, `iBoot`):
- **In-place IMG3 & `8900` wrapping**:
  - `iBSS` (`0x22000000`), `iBEC` (`0x18000000`), and `LLB` (`0x22000000`) are patched *in place* inside their original IMG3 `DATA` payloads (`patch_img3_in_place`), preserving original `SHSH`/`CERT`/`sigCheckArea` tags so S5L8900 WTF/iBSS signature checks accept the chained stages in Pwned DFU.
  - Also wraps patched `iBSS` and `iBEC` into plaintext `fmt=4` `8900` containers (`wrap_8900`) reusing `WTF.m68ap.RELEASE.dfu`'s `0x800` header (`iBSS.m68ap.pwned.8900.dfu`, `WTF.m68ap.4.1.dfu`).
- **Binary patches applied to `LLB`, `iBSS`, `iBEC`, and `iBoot`**:
  - **IMG3 signature check bypass**: replaces `bl image3_validate_signature; subs r4, r0, #0` (`fff7abfd041e`) with `movs r4, #0; str r4, [sp, #0x20]; b +0x138` (`002408949ce0`).
  - **`gBootArgs.virtBase` fix (`0xc0000000 -> 0x80000000`)**: updates `movs r3, #0xc0` (`c0231b064360`) to `movs r3, #0x80` because the iOS 4.1 kernel expects `0x80000000` instead of iOS 3.x's `0xc0000000`.
  - **Kernelcache path**: `/System/Library/Caches/com.apple.kernelcaches/kernelcache.s5l8900x` -> `.../kernelcache`.
  - **RAMDisk physical address fix (`patch_ramdisk_phys`)**: patches `59466368326882460868a168c91a5144` -> `6368a168c91a09188a46584600683268` so `/chosen/memory-map/RAMDisk` stores the physical base (`0x09...`) instead of virtual base for iOS 4.1 `ml_static_ptovirt`.
  - **Release `iBEC` normal boot-args & `debug-enabled`**: redirects the single-reference `snprintf` `"%s "` format literal @ `0x7ea8` (`0x18013ff0 -> 0x18016be8`) to `"%s -v debug=0x14e amfi=0xff amfi_get_out_of_my_way=1 cs_enforcement_disable=1 "` (or omits `-v debug=0x14e` when `--no-verbose-boot` is passed), while intentionally keeping the compiler-merged empty string literal @ `0x7bf0` (`0x18013684`) untouched for `FindNode(0, "", &root)` so `SerialNumber`, `ModelNumber`, `RegionInfo`, and `MLBSerialNumber` resolve properly; unlocks `debug-enabled=1` @ `0x7f3a` (`03f0fdfc -> 01200120`).

### 2. Hybrid DeviceTree (`scripts/build_hybrid_dt.py`)
Built on `3.1.3 M68AP` DeviceTree with surgical `4.1 N82AP` upgrades and newly allocated `AAPL,phandle`s:
1. Replace `/arm-io/usb-otg` with 4.1 `/arm-io/usb-complex` (fixing `function-dock_parent` -> `/dock` and `function-usb_500_100` -> `/charger`).
2. Add `/arm-io/otgphyctrl/phy-tuning-val = 0`.
3. Add `/arm-io/uart0/iap/function-dock_parent` pointing to M68 `/dock`.
4. Port `/dock` properties `function-acc_sleep_pwr`, `function-usb_dock_control`, `primary-port-id`.
5. Add `/arm-io/clcd/dot-pitch` (`163`).
6. Port `/arm-io/i2c0/pmu` (`backlight-id`, `chargetrap-enabled`) and `/charger/pmu-measured` (fixes 0% battery).
7. Populate `/chosen` placeholders (`die-id`, `display-rotation=0`, `display-scale=1`, `software-bundle-version`, `debug-enabled=1`).
8. Copy `/defaults` node from 4.1 DT.
9. Append 31 new NAND properties to `/arm-io/flash-controller0/disk`.
10. Copy `effaceable` child node into `/arm-io/nor-flash` (so `AppleEffaceableNOR` matches without altering M68 `/arm-io/nor-flash/raw-device` layout or touching `spi2` multitouch).

### 3. iOS 4.1 Kernelcache Patches (`scripts/patch_bootchain.py`)
Base binary: `iPhone1,2` (`N82AP`) 4.1 (`8B117`) Mach-O (`8,015,872 B`), repacked via `xpwntool` into unencrypted `complzss` IMG3 (`kernelcache.m68ap.4.1.img3`, decompressed Mach-O SHA-256: `bab529c39fc1bf9bd31aee06d25408abc6f8816ff735b459ec348eaf25d0941f`):

1. **`AppleS5L8900XAES::start` UID key unlock (`0x57ed00` / `0x805b5d00`)**:
   - `0030a0e3 -> 0130a0e3` (`mov r3, #1`), forcing `fHasUIDKey = 1`.
2. **`AppleKeyStore::load_effaceable_key` (`0x644b40` / `0x8067bb40`)**:
   - Writes deterministic 32-byte `M68AP_DKEY_4.1_8B117_KEYSTORE_01` into `[r6, #0x58]`, sets `fHaveDKey = 1`, branches to `0x8067bcd8`.
3. **`AppleKeyStore` selector 14 auto-bootstrap (`0x64729c` -> `0x644ba0..0x644c18`)**:
   - Intercepts `aks_get_system_keybag` miss and runs `create_keybag` (`0x8067d73c`) + `set_system_keybag` (`0x8067cd94`) automatically in a dead-code cave (`0x8067bba0`).
4. **Mutable pure-RAM `AppleEffaceableNOR` / `AppleEffaceableStorage` (`0x5d7000..0x5dce40`)**:
   - Stubs NOR I/O methods (`getGroupCount=2`, `getUnitSize=4096`, `eraseGroup/writeUnit/readUnit/formatStorage/effaceLocker -> 0`, `isFormatted -> 1`) so NOR is never touched.
   - Trampolines `getLocker` (`0x8060e050`) and `setLocker` (`0x8060e07a`) to Thumb-1 handlers in the RWX cave (`0x80613c00`, `0x80613c50`) backed by a mutable 52-byte `BAG1` buffer (`0x80613dfc..0x80613e40`), enabling `keybagd` to persist `systembag.kb` and fixing 4-digit simple passcodes.
5. **Transplanted 3.1.3 `MuxIOH5Adapter` + restored H5 ioctls (`0x803324e0..0x8035c9a0`)**:
   - iOS 4.1 for iPhone 3G (`N82AP`) compiled out `MuxIOH5Adapter` and left only `MuxIOSPIAdapter`. This patch transplants 3.1.3 `MuxIOH5Adapter` (`0xc0610e18..0xc0611c8c`, `3700 B` code; `1076 B` strings; `163` relocated Thumb literal pool entries; adjusted `MuxBuffer` offsets `+0x28/+0x2c -> +0x24/+0x28`; added `MuxBufferManager::getBuffer` 4-arg shim @ `0x80333944` -> `0x8034ae79`) into dead `BasebandSPI` caves (`0x803324e0`, `0x80333500`), patches `MuxIOSPIAdapter` vtable (`0x8035b400`) and instance size (`0x80 -> 0x84`), and restores `ASMIOCGETFLAGS` (`0x4004792c`) / `ASMIOCSETFLAGS` (`0xc0087936`) in `AppleSerialMultiplexer::bsdIoctl` (`0x80348418`) calling `MuxIOH5Adapter::enableH5` via a dedicated trampoline at `0x80333A34` so `0x8034841e` retains stock `movs r0, #0; b 0x803484ec` for CommCenter's sleep ioctl (`0x200078c8`).
   - Note: `AppleBaseband.kext` in 4.1 already retained the `baseband,m68` personality natively.
6. **`Sandbox.kext` builtin `CommCenter` profile H5 fix (`0x380b9c`, `0x380ec0`, `0x384a38`, `0x384d5c`)**:
   - In 4.1 `Sandbox.kext`, the compiled AppleMatch NFA bytecode for the builtin `CommCenter` profile (`fo=0x3807a4..0x38624c`) only whitelisted `/dev/mux.spi-baseband` and `/dev/dlci.spi-baseband.`, silently returning `EPERM` when `CommCenter` tried to `open("/dev/mux.h5-baseband", O_RDWR)` (causing a crash-loop of 35+ PIDs before `cdevsw->d_open` was ever reached).
   - Patching all 4 big-endian NFA chains (`0x10` literal states) from `spi-` to `h5-` (bypassing the unused `'i'` state directly to `'-'`) unblocked both `/dev/mux.h5-baseband` and `/dev/dlci.h5-baseband.*`, resolving both 2G baseband bring-up and Bluetooth power initialization cleanly.

### 4. Restore Ramdisk (`scripts/patch_ramdisk_usb.py`)
- `/System/Library/AppleUSBDevice/USBDeviceConfiguration.plist`: sets `devices["iPhone1,1"]["ConfigurationDescriptors"] = "standardMuxOnly"` (fixes macOS USB enumeration in 4.1 Restore Ramdisk).
- `/usr/sbin/asr`: patches `0x1340e` (`10 48 -> f5 e7`) to skip DMG signature check and recalculates CodeDirectory (`0xfade0c02`) page 19 SHA-1 digest in place.
- `/usr/local/share/restore/options.plist`: increases `SystemPartitionSize` from `680` to `800` MiB so ASR accepts the `+32 MiB` grown jailbreak RootFS (`702.1 MiB`).

### 5. Custom RootFS & IPSW (`scripts/build_custom_ipsw.py`)
Injected into `4.1 N82AP` RootFS (`018-7060-114.dmg`, `HFSX`, grown `+32 MiB` before injection and verified via byte-for-byte HFSX readback for all injected files; `MinimumSystemPartition=800`, stock 3.1.3 `LLB`/`iBoot` retained inside `all_flash.m68ap.production/` by default, validated with `idevicerestore --ipsw-info`):
- `/System/Library/CoreServices/SpringBoard.app/M68AP.plist`: programmatically generated from 4.1 `N82AP.plist` with 6 M68 overrides (`delay-sleep-for-headset-click=True`, `gps=False`, `marketing-name="iPhone"`, `mms=False`, `peer-peer=False`, `telephony-maximum-generation=2.5`) plus optional `--homescreen-wallpaper`, `--multitasking`, and `--battery-percentage`.
- `/private/etc/bluetool/iPhone1,1.{boot,deepsleep,init}.script`: extracted from 3.1.3 RootFS.
- `/System/Library/PrivateFrameworks/Celestial.framework/M68/` (12 plists) & `/System/Library/Frameworks/AVFoundation.framework/M68/` (4 plists): cloned from `N82`.
- `/System/Library/LaunchDaemons/`: adds `iPhone1,1` to `fairplayd.N82.plist` and `securekeyvaultd.N82.plist`, and excludes `iPhone1,1` in `fairplayd.default.plist`.
- `/usr/libexec/lockdownd`: patches `0xd830` (`va 0xe830`, `2c209de5 -> 5f0100ea` `b 0xedb4`) for FactoryActivated boot without Apple activation servers.
- `/usr/libexec/keybagd`: redirects `effaceable_get_locker` (`0x5458`) and `effaceable_set_locker` (`0x558c`) to persist `BAG1` in `/private/var/keybags/effaceable_bag1.bin`, and NOPs 3 `main()` guards (`0x3c04`, `0x3c2c`, `0x3cb0`) so existing passcodes always reload on reboot.
- `/usr/sbin/mediaserverd`: hooks `_CMSessionMgrVibrateForSystemSound` (`0xb788 -> 0x1a04`) to drive M68AP's baseband vibrator via `CoreTelephony` (`_CTServerConnectionCreate` + `_CTServerConnectionSetVibratorState`).
- `/Library/Audio/Plug-Ins/HAL/VirtualAudio.plugin/VirtualAudio`: transplants stock 3.1.3 M68AP `VirtualAudio` (`1,125,696 B`, retaining `RoutingHandler_*_M68` and `CoreTelephony` baseband audio routing) with 3 iOS 4.1 compatibility patches:
  1. Stubs removed `_IAPAudioGetDeviceState` lazy stub @ `0x104d88` (`08f49fe5 -> 1eff2fe1` `bx lr`).
  2. Updates `CoreTelephony.framework` `dlopen()` path @ `0xf9b60` (`PrivateFrameworks -> Frameworks`).
  3. Renames `_IAPAudioGetDeviceState` in `lazy_bind` (`0x10d2d6`) and `LC_SYMTAB` (`0x11073c`) to exported 23-char `IAP.framework` symbol `_IAPAudioStartRecording` so `dlopen(..., RTLD_NOW)` succeeds.
- `/System/Library/Caches/com.apple.kernelcaches/kernelcache`: installs patched `kernelcache.m68ap.4.1.img3`.

### 6. Optional Jailbreak & Untethered Cold Boot (`scripts/build_m68_jb.py`, `scripts/build_m68_untethered.py`)
- **Jailbreak + Cydia (`--jailbreak`)**: Applies 12 audited `8B117` ARMv6 kernel patches (zero overlap with M68AP hardware patches) -> `out/kernelcache.m68ap.4.1.jb.img3`, grows RootFS by `+32 MiB` (`702.1 MiB`), integrates Legacy-iOS-Kit ARMv6 `fstab_old`, `freeze` (Cydia/APT/dpkg), `melder`, `cydiasubstrate5`, `nostash`, and optional `openssh`/`openssl` -> `out/custom_ipsw_4.1_m68ap_jb/`.
- **Untethered Cold Boot (`--untethered`)**: Builds NOR-ready `LLB.m68ap.4.1.untether.img3` (RSA `0x95DC` bypass) and `iBoot.m68ap.4.1.untether.img3` (RSA `0x1A29C`, `debug-enabled` `0x126A2`, relocated 865-byte Thumb-1 GPT/MBR parser hook @ `0x18026700`, safe single-ref `"%s "` cold boot-args @ `0x121E8 -> 0x18025F38` honoring `--no-verbose-boot`) + `AppleImage3NORAccess` restore kernel (`649,944 B` NOR total vs stock `654,308 B`, `~300 KiB` free before NVRAM @ `0xFC000`). Includes `scripts/test_untethered_ram.sh` for safe zero-NOR-write RAM `fsboot` verification before flashing NOR.

---

## Credits

- **[@PeterDobbyojtu](https://github.com/Peterdobby) & [`Peterdobby/iPodTouch1G-iOS4.1`](https://github.com/Peterdobby/iPodTouch1G-iOS4.1)**: Special thanks to **`@PeterDobbyojtu`** and the **`iPodTouch1G-iOS4.1`** repository, whose foundational S5L8900 iOS 4.1 reverse engineering, untethered GPT/MBR Thumb-1 `iBoot` parser hook, native macOS Pwnage 2.0 integration, `idevicerestore --ipsw-info` validation, and HFSX hardening made this release possible.
- **planetbeing & `xpwn` contributors**: `xpwntool`, `dmg`, `hfsplus`, IMG3/8900 and `complzss`/`encrcdsa` format tooling.
- **libimobiledevice Project** (`Nikias Bassen / nikias` & contributors): `irecovery`, `libirecovery`, `idevicerestore`, `idevicesyslog`, `ideviceinfo`, `usbmuxd`, `libplist`, `libtatsu`.
- **LukeZGD / Legacy-iOS-Kit**: Universal macOS (`x86_64` + `arm64`) prebuilt CLI binaries and dynamic libraries bundled in `tools/macos/`, ARMv6 Cydia/OpenSSH jailbreak bundles, and S5L8900 Pwnage 2.0 (`device_s5l8900xall()`) & macOS Finder device-agent shielding.
- **iH8sn0w**: **iREB** (historical S5L8900 Pwned DFU utility for Windows).
- **iPhone Dev-Team**: Historical S5L8900 `Pwnage` / `redsn0w` research.
- **The iPhone Wiki & AppleDB**: Public firmware keys and IPSW metadata for iPhone 2G 3.1.3 (`7E18`) and iPhone 3G 4.1 (`8B117`).
- And special thanks to all researchers, testers, and contributors in the legacy iOS community whose open-source tools, scripts, and documentation made running iOS 4.1 smoothly on the original iPhone 2G a reality.

---

## License & Legal Disclaimer

Build/patching scripts and documentation in this repository are released under the [MIT License](LICENSE). Third-party open-source tools in `tools/macos/` retain their respective upstream licenses (GPL/LGPL).

iOS, IPSW packages, kernels, DeviceTrees, and system binaries are the intellectual property of Apple Inc. This repository does **not** contain or distribute any Apple copyrighted firmware or binaries. Use at your own risk.
