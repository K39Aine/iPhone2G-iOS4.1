[English](README.md) | [简体中文](README.zh-CN.md) | [Flashing Guide (EN)](FLASHING.md) | [刷入教程 (简体中文)](FLASHING.zh-CN.md)

# 刷入与引导教程（简体中文）

本文将指导如何完全在 **macOS 原生环境**（**无需 Windows、无需虚拟机、无需 iREB**）下完整构建、将定制 iOS 4.1（`8B117`）RootFS 刷入 **iPhone 2G（`iPhone1,1` / `M68AP`）** 的 NAND 闪存，并完成引导进入桌面。

> **操作前必读**：
> - **本教程具有实验性质，如果你的设备因为刷机产生任何后果均由操作者本人负责**。
> - **刷入前设备需运行已激活的 iOS 3.1.3 系统；过程采用擦除恢复（`-e`），会清空 iPhone 2G 上的全部原有 NAND 数据**（仅保留 3.1.3 NOR 与基带）。
> - **默认不触碰基带与 NOR**：默认使用 `-e -c -x -R` 参数、强制校验零 `.bbfw` 文件，并在 `all_flash` 内保留原厂 3.1.3 签名 `LLB`/`iBoot`；若显式选择完美引导（`--untethered`），同样**绝不触碰基带**。
> - **所有已知问题已全部修复**：Wi-Fi（含自动重连）、电脑同步、DeepSleep 睡眠、外放与麦克风、震动器、重启密码保留、全部传感器（重力/距离/光线）以及序列号/型号显示均已在 iPhone 2G 实机验证正常。
> - **完整可选功能**：可选 Cydia + OpenSSH 越狱（`--jailbreak`）、可选完美冷启动引导（`--untethered`）、SpringBoard 开关（`--homescreen-wallpaper`、`--multitasking`、`--battery-percentage`）以及 Verbose Boot（默认开启；传入 `--no-verbose-boot` 可恢复默认苹果标志开机）。

---

## 推荐方式：交互式工具箱 `./flash_m68.sh`（启动即屏蔽访达，退出自动恢复）

参考 **Legacy-iOS-Kit** 的交互式设计，直接运行仓库根目录的 `./flash_m68.sh` 即可一站式完成制作固件与刷机：
- **一运行即自动挂起** macOS 访达设备进程（`AMPDevicesAgent` / `AMPDeviceDiscoveryAgent` / `MobileDeviceUpdater`），防止访达抢先向 **WTF Mode（`0x1222`）** 写入原厂载荷，**退出时自动恢复**（如需退出后仍保持屏蔽，可加 `--no-finder`，之后用 `./flash_m68.sh --resume-finder` 恢复）。
- 自动追踪设备状态并在 Pwned DFU 中自动捕获 **ECID**。

```zsh
./flash_m68.sh
```

主菜单功能一览：
- **`[1] Build Custom iOS 4.1 Firmware`（制作自制固件）**：通过系统 `curl` 自动下载并校验 `iPhone1,2_4.1_8B117_Restore.ipsw`，引导放入或拖入 `iPhone1,1_3.1.3_7E18_Restore.ipsw`，可自由选择桌面壁纸、多任务、电量百分比、Cydia + OpenSSH 越狱（`--jailbreak`）、完美 NOR 候选镜像（`--untethered`）与 Verbose Boot（默认 `Y`；输入 `n` 传入 `--no-verbose-boot` 显示默认 Apple 标志），一键调用 `./build_all.sh` 完成构建与校验。
- **`[2] Flash iOS 4.1 to iPhone 2G`（刷入 iOS 4.1）**：向导式依次完成原生 Pwnage 2.0（`WTF 0x1222 -> Pwned DFU`）-> 4.1 Restore Ramdisk（`PID=0x1290`）-> 标准版/越狱版 RootFS 刷写（可选确认刷入完美 NOR）-> 开机引导。
- **`[3] Advanced Options`（高级选项）**：不完美引导开机（支持 `--no-verbose-boot`）、仅进 Pwnage 2.0 DFU、仅引导 Ramdisk、仅刷 RootFS（`-x`）、USB 诊断与 `ideviceinfo` / `idevicesyslog` 日志、零 NOR 写入 RAM `fsboot` 测试完美 iBoot（`test_untethered_ram.sh`）、恢复官方 3.1.3。

> 以下分步命令文档保留供单步调试或脚本自动化参考。

---

## 准备工作

1. **操作与构建主机**：macOS（已实测 `macOS 15.8.3` `x86_64`；`tools/macos/*` 为 `x86_64` + `arm64` 通用二进制），安装 `Python 3.11+`、Xcode Command Line Tools（`xcode-select --install`）以及 `pycryptodome`（`pip3 install -r requirements.txt`）。
2. **解压与解除隔离**：下载解压 Release 压缩包（`iPhone2G-iOS4.1-release.zip`，**不含任何苹果原厂或修改后的固件**）或克隆本仓库，移除 macOS Gatekeeper 隔离标记并进入目录：
   ```zsh
   unzip iPhone2G-iOS4.1-release.zip
   xattr -dr com.apple.quarantine iPhone2G-iOS4.1
   cd iPhone2G-iOS4.1
   ```
3. **无需 Windows / 无需 iREB（原生 macOS Pwnage 2.0）**：
   - `./build_all.sh` 会自动生成 `out/WTF.s5l8900xall.pwned.dfu`（Pwnage 2.0，`SRTG: iBoot-636.66.3x`，与 Legacy-iOS-Kit `device_s5l8900xall()` 逐字节一致）。
   - `./scripts/tethered_boot.sh --pwn` 与 `./flash_m68.sh` 会自动临时挂起 macOS 访达设备守护进程（`AMPDevicesAgent` / `AMPDeviceDiscoveryAgent` / `MobileDeviceUpdater`，退出自动恢复），避免 macOS 抢占 **WTF Mode（`0x1222`）**。
   - **S5L8900 USB 提示**：在 Apple Silicon 或 USB-C Mac 上，如 WTF/DFU 阶段无法稳定枚举，请使用**简单的单口 USB-C 转 USB-A 转接头**，不要通过复杂的多口扩展坞。
   - *备选方案*：如有需要，Windows 下的 **iREB**（选 `iPhone 2G`）仍可作为外部备选方式使用。
4. **苹果官方 IPSW**：将两份未修改原厂固件放入 `ipsw/` 目录（校验值见 [`ipsw/README.md`](ipsw/README.md)，或通过 `./flash_m68.sh` `[1]` 自动下载 `iPhone1,2` 4.1）：
   - `ipsw/iPhone1,1_3.1.3_7E18_Restore.ipsw`
   - `ipsw/iPhone1,2_4.1_8B117_Restore.ipsw`
5. **本地运行完整构建**：
   ```zsh
   ./build_all.sh
   ```
   构建成功后，`out/` 目录下会生成 `WTF.s5l8900xall.pwned.dfu`、`iBSS.m68ap.pwned.dfu`、`iBSS.m68ap.stock.dfu`、`iBEC.m68ap.4.1.dfu`、`DeviceTree.m68ap.4.1.img3`、`kernelcache.m68ap.4.1.img3`、`ramdisk_4.1_restore.img3` 及定制刷机包目录 `out/custom_ipsw_4.1_m68ap/`。
   可执行离线干跑校验全部脚本与产物就绪（不触碰 USB）：
   ```zsh
   ./flash_m68.sh --dry-run
   ```

---

## 第一步：在 macOS 原生环境进入 Pwned DFU（Pwnage 2.0）并校验

1. **先在 Mac 上运行 `--pwn`（务必先跑命令，再按手机按键，确保访达已挂起不会抢占 `0x1222`）**：
   ```zsh
   ./scripts/tethered_boot.sh --pwn
   ```
2. 按提示将连接 USB 的 iPhone 2G 置入 **WTF Mode（`0x1222`）**：
   - 同时长按 `电源键 + Home 键` 约 10 秒直至黑屏（黑屏后再多按约 2 秒）；
   - 松开 `电源键`，继续按住 `Home 键` 约 10 秒，直到终端提示 `[OK] Detected WTF Mode (0x1222)`。
3. 脚本会自动发送 `out/WTF.s5l8900xall.pwned.dfu`，等待设备重枚举进入 **Pwned DFU（`0x1227`）**，校验 **`SRTG: iBoot-636.66.3x`** 及 **`CPID: 0x8900 / BDID: 0x00 (m68ap)`**，并输出 **`Detected ECID: 0x...`**（记下它供第三步传入 `--ecid`）。
4. *（可选）* 运行预检验证修补后的 `iBSS` 正常引导进入定制 Recovery：
   ```zsh
   ./scripts/tethered_boot.sh --check
   ```
   - 正常输出应包含：`[OK] Pwnage 2.0 Pwned DFU confirmed (SRTG: iBoot-636.66.3x).` 与 `[OK] Pwned DFU check PASSED: patched iBSS booted into Recovery Mode.`。
   - *说明*：若设备已处于 `WTF Mode (0x1222)`，直接运行 `--check`、`--ramdisk` 或 `./scripts/tethered_boot.sh` 也会自动触发 Pwnage 2.0。

---

## 第二步：内存引导 4.1 恢复 Ramdisk 并验证 USB 枚举（`PID=0x1290`）

设备处于 Pwned DFU（或刚跑完第一步 `--check` 处于定制 Recovery）时执行：

```zsh
./scripts/tethered_boot.sh --ramdisk
```

脚本会自动执行：
1. 依次发送 `iBSS` -> `iBEC` -> 混合 `DeviceTree.m68ap.4.1.img3` -> 已修补的 `ramdisk_4.1_restore.img3`（已设为 `standardMuxOnly` 且绕过 `asr` 签名）-> `kernelcache.m68ap.4.1.img3`。
2. 手机屏幕滚动输出内核日志后进入 4.1 恢复环境（`restored_external`）。
3. 自动轮询 macOS `ioreg IOUSB` 最多 30 秒，等待 **`PID=0x1290`（`iPhone 2G Normal/Restore Mode`）** 枚举出现。

若 30 秒内未出现 `PID=0x1290`：
- **在手机保持运行 Ramdisk 的状态下拔插一次 30-pin 数据线**，随后检查枚举状态：
  ```zsh
  ./scripts/tethered_boot.sh --usb-check
  ```

---

## 第三步：安全擦写刷入定制 iOS 4.1 RootFS 到 NAND

当 `--usb-check` 确认看到 `PID=0x1290` 后，使用第一步查到的设备 ECID 执行刷机：

```zsh
./scripts/flash_4.1_rootfs.sh --ecid 0x<你的ECID>
```

脚本内置的安全与校验机制会自动生效：
- 调用 `idevicerestore --ipsw-info` 校验 `out/custom_ipsw_4.1_m68ap/` 确认为 `iPhone1,1 / m68ap / ChipID 8900 / BoardID 00 / 4.1 (8B117)`。
- 检查 `out/custom_ipsw_4.1_m68ap/` 中严格不存在任何 `.bbfw` 基带文件，一旦发现立即中止。
- 预检 USB 总线上存在 `PID=0x1290`（`4752`），并将完整刷机日志保存至 `work/flash_m68_<timestamp>.log`。
- 使用 `tools/macos/idevicerestore -i <ECID> -e -c -x -R -d -d -d -y out/custom_ipsw_4.1_m68ap/`：
  - `-x`：严格排除 NOR 与 Baseband 刷写；
  - `-c`：定制固件模式；
  - `-e`：擦除重刷 NAND 系统与数据分区。

### 如遇 macOS 系统 USB 句柄占用冲突
如果系统自带的 `/var/run/usbmuxd` 无法将连接转交 `idevicerestore`：
1. 可先尝试 `--exclusive-usb`：
   ```zsh
   ./scripts/flash_4.1_rootfs.sh --ecid 0x<你的ECID> --exclusive-usb
   ```
2. 或用自带私有 `usbmuxd` 探测日志：
   ```zsh
   ./scripts/flash_4.1_rootfs.sh --probe-only
   ```
3. 若日志显示被系统 `com.apple.usbmuxd` 或 `com.apple.deviceinterfaced` 独占，可加 `--stop-system-usbmuxd` 参数（需输入 `sudo` 密码，脚本退出时会自动恢复系统守护进程）：
   ```zsh
   ./scripts/flash_4.1_rootfs.sh --ecid 0x<你的ECID> --stop-system-usbmuxd
   ```

刷入完成后手机会自动重启。因为 NOR 仍保留 3.1.3 原厂引导链，此时请继续看第四步。

---

## 第四步：引导进入 iOS 4.1 桌面

1. 在 Mac 上运行 Pwnage 2.0 并将 iPhone 2G 置入 WTF/DFU（`电源 + Home` 10 秒 -> `Home` 10 秒）：
   ```zsh
   ./scripts/tethered_boot.sh --pwn
   ```
2. 引导进入 iOS 4.1：
   ```zsh
   ./scripts/tethered_boot.sh
   ```
3. 屏幕将滚动详细内核启动日志，随后进入 SpringBoard 桌面（iOS 4.1 `8B117`）。
4. 可在 Mac 上验证设备连接并抓取实时系统日志（`syslog`）：
   ```zsh
   ./scripts/tethered_boot.sh --usb-check
   ./tools/macos/ideviceinfo
   ./tools/macos/idevicesyslog > m68_4.1_syslog.txt
   ```
   - *提示*：每次手机完全关机或重启后，只需再次执行 `./scripts/tethered_boot.sh --pwn` 并进入 WTF/DFU，再跑 `./scripts/tethered_boot.sh` 即可重新回到桌面，NAND 中 `/private/var` 的应用与用户数据会完整保留。

---

## 诊断用内核（可选 / 面向开发者）

如果构建时加入了 `--diag-variants`（`./build_all.sh --diag-variants`），可在 `out/diag/` 下获得用于排错的多种二分内核缓存，并通过 `--kc` 无损直接加载测试，无需重刷 NAND：

```zsh
# 例如：解锁全局屏幕持续内核日志 + cdevsw/H5 IOLog 跟踪
./scripts/tethered_boot.sh --kc out/diag/kernelcache.m68ap.4.1.h5_screenlog.img3

# 例如：关闭 MuxIOH5Adapter 与 Sandbox H5 补丁
./scripts/tethered_boot.sh --kc out/diag/kernelcache.m68ap.4.1.noh5.img3
```

---

## 恢复官方原厂 iOS 3.1.3

整个过程未修改过 NOR 与 2G 基带：
1. 将手机置入标准 DFU 或 Recovery 模式（长按 `电源 + Home` 约 10 秒）。
2. 将原厂 `iPhone1,1_3.1.3_7E18_Restore.ipsw` 放入 `ipsw/` 目录（校验值见 [`ipsw/README.md`](ipsw/README.md)），直接通过 Finder / `./tools/macos/idevicerestore -e ipsw/iPhone1,1_3.1.3_7E18_Restore.ipsw` 或 `./flash_m68.sh` -> `[3] Advanced Options` -> `[7] Restore Stock Apple iOS 3.1.3` 刷回原厂 iOS 3.1.3 即可完全复原。
