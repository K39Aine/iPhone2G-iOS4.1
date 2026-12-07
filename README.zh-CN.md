[English](README.md) | [简体中文](README.zh-CN.md) | [Flashing Guide (EN)](FLASHING.md) | [刷入教程 (简体中文)](FLASHING.zh-CN.md)

# iPhone 2G (`M68AP`) — iOS 4.1 (`8B117`) 移植项目

在初代 **iPhone 2G（`iPhone1,1` / `M68AP`，S5L8900）** 上构建并运行 **iPhone 3G（`iPhone1,2` / `N82AP`）iOS 4.1（`8B117`）** 的完整可复现工具链与发布套件 —— 默认采用**零 NOR/基带写入的不完美引导（Tethered Boot）**，同时支持**可选 Cydia 越狱（`--jailbreak`）**、**可选完美冷启动引导（`--untethered`）**、**可选 SpringBoard 功能开关**以及**可选 Verbose Boot 开关**（默认开启滚动日志；传入 `--no-verbose-boot` 可恢复默认苹果标志开机）。

> **防止变砖保障**：
> - **无 `.bbfw` 基带固件**：所有模式（含 `--jailbreak` 与 `--untethered`）均严格校验并排除任何 `.bbfw` 文件，完整保留初代 2G 原厂基带。
> - **默认非完美模式（`-x`）零 NOR 擦写**：板载 NOR 保持原厂 iOS 3.1.3（`7E18`），4.1 内核的 `AppleEffaceableNOR` 已被重定向至纯内存存储。
> - **可选完美引导模式（`--untethered`）**：仅写入经校验的 3.1.3 `LLB`、GPT 修补版 `iBoot` 与混合 `DeviceTree`（总计 `649,944 B`，比原厂少 `4,364 B`，NVRAM `0xFC000` 前保留约 `300 KiB` 余量），必须经过 `--write-nor-untethered --confirm-nor-write` 双重确认，且绝不触碰基带。
> - **完全可逆**：S5L8900 BootROM 不可篡改且基带未动，随时长按 `电源键 + Home`（10 秒）-> `Home`（10 秒）进入 DFU/恢复模式刷回官方 `iPhone1,1_3.1.3_7E18_Restore.ipsw` 即可恢复原厂 3.1.3 系统。

---

## 当前功能与硬件状态（所有已知问题已全部修复）

以下状态均已在 **iPhone 2G（`iPhone1,1` / `M68AP`）实机** 验证确认：

| 模块 / 功能 | 当前状态 | 实测详情与说明 |
|---|---|---|
| 实体按键 | **正常** | 电源键（Hold）、Home 键（Menu）、音量加减、静音拨片全部工作正常 |
| 多点触控 | **正常** | 保留 M68 `spi2` 触控控制器与 3.1.3 触控固件，触摸响应正常 |
| 30-pin 尾插 | **正常** | USB 复用枚举（`0x05ac:0x1290`）、充电、`idevicesyslog` 与 `ideviceinfo` 均正常 |
| 基带通信 | **正常** | `MuxIOH5Adapter` 移植 + `Sandbox.kext` H5 放行修复后：可正常读取 IMEI，SIM 就绪，并已接收到 **2G 手机信号**（`04.05.04_G`） |
| Wi-Fi（含自动重连） | **正常** | `AppleMRVL868x` 连接及断开重连已平稳可用 |
| 蓝牙 | **正常** | 正常开启（`BTServer` / `BlueTool` / `AppleBasebandUserClient` 初始化通过） |
| 电池状态 | **正常** | PMU 电量百分比与充电状态正常读取（已通过 DeviceTree `/charger/pmu-measured` 修复 0% 问题） |
| 后置相机 | **正常** | 可正常取景拍照 |
| 3.5mm 耳机接口 | **正常** | 插入有线耳机音频输出正常（`hp_detect` 检测正常） |
| 锁屏密码与重启保留 | **正常** | **已修复！** 通过 `keybagd` `effaceable_bag1.bin` 持久化与 `main()` 始终加载 / 跳过 `fatality()` NOP 修复，包括 4 位简易密码在内重启后完整保留 |
| 电脑同步（iTunes Sync） | **正常** | USB 同步稳定可用 |
| 睡眠（DeepSleep） | **正常** | **已修复！** 通过独立 `0x80333A34` 跳板消除 `AppleSerialMultiplexer::bsdIoctl` `0x803483e8 -> 0x8034841e` 分支冲突，实机深睡与唤醒已恢复正常 |
| 底部扬声器（外放） | **正常** | **已修复！** 移植 3.1.3 M68AP `VirtualAudio`（含 3 处 4.1 兼容性修补）配合 4.1 `CommCenter` M68 基带音频路由 |
| 麦克风 | **正常** | **已修复！** 内置麦克风录音与采集恢复正常 |
| 震动器 | **正常** | **已修复！** Hook `mediaserverd` `_CMSessionMgrVibrateForSystemSound`（`0xb788 -> 0x1a04`）调用 `CoreTelephony` `_CTServerConnectionSetVibratorState` 驱动 M68 基带马达 |
| 传感器（重力/距离/光线） | **正常** | **实机验证可用！** 重力旋转（`LIS302DL`）、距离传感器（`Z1F50`）与环境光传感器（`TSL2561`）全部工作正常 |
| 序列号与型号显示 | **正常** | **已修复！** 保留 `iBEC @ 0x7bf0` / `iBoot @ 0x11f30` 与 `FindNode(0, "", &root)` 共用的空字符串字面量，设置「关于本机」及 `ideviceinfo` 中序列号、型号、地区代码、MLB 均完整显示 |
| Cydia 越狱 + OpenSSH（`--jailbreak`） | **可选（正常）** | 12 处已审计 `8B117` ARMv6 内核越狱补丁 + Cydia、APT、dpkg、MobileSubstrate、OpenSSH（实机验证正常） |
| 完美冷启动引导（`--untethered`） | **可选（正常）** | 3.1.3 `LLB` + GPT 补丁版 `iBoot` 写入 NOR 后可断电冷启动直接进入 iOS 4.1（实机验证正常） |
| SpringBoard 功能开关 | **可选（正常）** | 支持 `--homescreen-wallpaper`（桌面壁纸）、`--multitasking`（后台多任务）、`--battery-percentage`（电量百分比） |
| Verbose Boot（滚动启动日志） | **可选（默认开启）** | 默认开启 `-v` 滚动内核日志；传入 `--no-verbose-boot`（或在 `./flash_m68.sh` 向导中选 `n`）即可以**原厂 Apple 标志**显示开机 |

---

## 仓库目录结构

```text
iPhone2G-iOS4.1/
├── README.md                    # 英文主说明文档（默认）
├── README.zh-CN.md              # 简体中文说明文档
├── FLASHING.md                  # 英文刷入与引导教程
├── FLASHING.zh-CN.md            # 简体中文刷入与引导教程
├── LICENSE                      # MIT 协议（含 tools/macos 第三方工具许可证说明）
├── requirements.txt             # Python 依赖（pycryptodome）
├── build_all.sh                 # 一键端到端复现构建脚本
├── flash_m68.sh                 # 交互式 macOS 构建/刷机/引导工具箱（自动屏蔽访达）
├── ipsw/
│   └── README.md                # 所需的两个官方原厂 IPSW 文件名与 SHA-256 校验值
├── scripts/
│   ├── unpack_ipsw.py           # 从原厂 IPSW 解密内核、DeviceTree、iBoot 等组件
│   ├── parse_dt.py              # 二进制 DeviceTree 解析与结构对比工具
│   ├── analyze_kernels.py       # 内核 Mach-O 段与 __PRELINK_INFO kext 对比工具
│   ├── vfdecrypt.py             # 纯 Python 实现 encrcdsa v2 DMG 解密器
│   ├── hfs_audit.py             # 纯 Python UDIF blkx + HFS+/HFSX 只读审计工具
│   ├── decrypt_and_audit_fs.py  # 解密 3.1.3 RootFS、4.1 RootFS 与 4.1 恢复 Ramdisk
│   ├── build_hybrid_dt.py       # 构建 M68AP 混合 4.1 DeviceTree IMG3
│   ├── patch_bootchain.py       # 修补 LLB/iBSS/iBEC/iBoot 与 4.1 内核缓存（支持 --no-verbose-boot）
│   ├── patch_ramdisk_usb.py     # 修补 4.1 恢复 Ramdisk USB 配置、asr 校验与 SystemPartitionSize=800
│   ├── build_custom_ipsw.py     # 定制 4.1 RootFS（含震动/keybagd/开关）并生成 out/custom_ipsw_4.1_m68ap/
│   ├── build_m68_jb.py          # 可选 Cydia 越狱 + OpenSSH 内核与 IPSW 构建 -> out/custom_ipsw_4.1_m68ap_jb/
│   ├── build_m68_untethered.py  # 可选 M68AP 完美越狱 NOR 引导链与缓存区生成 -> out/untethered_m68ap/
│   ├── test_untethered_ram.sh   # 零 NOR 写入 RAM fsboot 完美 iBoot 安全验证脚本
│   ├── tethered_boot.sh         # 原生 Pwnage 2.0（--pwn）与内存引导（--check/--ramdisk/--jb/--no-verbose-boot/--dry-run）
│   └── flash_4.1_rootfs.sh      # 安全刷写脚本（-e -c -x -R、--jailbreak、--write-nor-untethered --confirm-nor-write、零 .bbfw）
└── tools/
    └── macos/                   # 随库附带的 macOS 通用架构（x86_64 + arm64）命令行工具及动态库
        ├── dmg, hfsplus, xpwntool, irecovery, idevicerestore, idevicesyslog, ideviceinfo, usbmuxd
        └── lib/
```

本仓库**不包含**任何苹果受版权保护的固件或二进制文件，也不含任何个人设备标识。全部构建产物均由你在本地提供的两份苹果原厂 IPSW 确定性生成。

---

## 本地构建环境与依赖

### 已验证的本地构建环境
- **操作系统**：`macOS 15.8.3`（Build `24H241`，`x86_64`；`tools/macos/` 内附带工具均为 **`x86_64` + `arm64` 通用二进制**）
- **Python 版本**：`Python 3.11.5`
- **Python 依赖**：`pycryptodome 3.20.0`（`pip3 install -r requirements.txt`）
- **反汇编校验工具**：Xcode Command Line Tools（`Apple LLVM version 17.0.0` `objdump`，通过 `xcode-select --install` 安装）
- **附带 macOS CLI 工具（`tools/macos/`）**：
  - 来自 `xpwn`：`xpwntool`、`dmg`、`hfsplus`（仅依赖 macOS 系统 `libz` / `libbz2` / `libSystem`）
  - 来自 `libimobiledevice`：`irecovery`、`idevicerestore`、`idevicesyslog`、`ideviceinfo`、`usbmuxd` 及全部 7 个 `@executable_path/lib/*.dylib` 依赖库（`libimobiledevice`、`libirecovery`、`libusbmuxd`、`libimobiledevice-glue`、`libplist`、`libtatsu`、`libideviceactivation`）
- **原生 macOS Pwnage 2.0 引导入口（无需 Windows / 无需 iREB）**：
  - `./build_all.sh` 自动生成 `out/WTF.s5l8900xall.pwned.dfu`（Pwnage 2.0，`SRTG: iBoot-636.66.3x`，与 Legacy-iOS-Kit `device_s5l8900xall()` 逐字节一致）。
  - `./flash_m68.sh` 与 `./scripts/tethered_boot.sh --pwn` 会自动临时挂起 macOS 访达设备守护进程（`AMPDevicesAgent` / `AMPDeviceDiscoveryAgent` / `MobileDeviceUpdater`），防止访达在 WTF Mode（`0x1222`）抢先写入原厂载荷。在 USB-C / Apple Silicon Mac 上建议使用简单的单口 USB-C 转 USB-A 转接头连接，避免复杂多口扩展坞。

### 一键复现构建

> **Release 压缩包说明**：Release 压缩包（`iPhone2G-iOS4.1-release.zip`）仅打包构建/刷机脚本、macOS 通用 CLI 工具与文档，**不包含任何苹果原厂或修改后的固件**。下载解压（或克隆本仓库）后，将两份官方 IPSW 放入 `ipsw/`（或通过 `./flash_m68.sh` `[1]` 自动下载 `iPhone1,2` 4.1）并在本地构建即可。

1. 安装依赖与 Xcode Command Line Tools：
   ```zsh
   xcode-select --install
   pip3 install -r requirements.txt
   ```
2. 将两份未修改的苹果原厂固件放入 `ipsw/` 目录（详见 [`ipsw/README.md`](ipsw/README.md)）：
   - `ipsw/iPhone1,1_3.1.3_7E18_Restore.ipsw`（`SHA-256: ae27cb853cb57ba679f576400bee71ffe689ccd55763383ec8b9c6f422874e4e`）
   - `ipsw/iPhone1,2_4.1_8B117_Restore.ipsw`（`SHA-256: c3b82ba016c633bfe3b52b6758e3c208135c32bbd33c54790c84d37d21dee3e9`）
3. 执行完整构建（或直接运行 `./flash_m68.sh` 启动交互式向导）：
   ```zsh
   ./build_all.sh
   ```
   可选参数：
   - `--jailbreak` / `--jb`：额外构建内置 Cydia / APT / MobileSubstrate / OpenSSH 的越狱内核与刷机包 `out/custom_ipsw_4.1_m68ap_jb/`（加 `--no-openssh` 可不装 OpenSSH，加 `--stashing` 可启用 stashing）。
   - `--untethered`：额外在 `out/untethered_m68ap/` 下生成经验证的 M68AP 完美 NOR 引导链与暂存 IPSW（绝不自动刷写）。
   - `--no-verbose-boot`：关闭 `-v` 与 `debug=0x14e` 启动参数，使设备以**默认 Apple 标志**开机（Verbose Boot **默认开启**）。
   - `--homescreen-wallpaper`：在 `M68AP.plist` 中开启主屏幕壁纸（默认与原版 ARMv6 4.1 一致关闭）。
   - `--multitasking`：在 `M68AP.plist` 中开启后台多任务（`multitasking=True`）。
   - `--battery-percentage`：在 `M68AP.plist` 中开启电池百分比开关（`gas-gauge-battery=True`）。
   - `--diag-variants`：额外在 `out/diag/` 生成用于二分排错的诊断内核（如 `noh5`、`h5trace`、`h5_screenlog`）。

4. 构建完成后，请运行 `./flash_m68.sh` 或按照 **[`FLASHING.zh-CN.md`](FLASHING.zh-CN.md)** 执行刷入与引导。

---

## 技术实现细节

### 1. 引导链修补（`scripts/patch_bootchain.py`）
以原厂 3.1.3 `LLB`、`iBSS`、`iBEC`、`iBoot` 为基底：
- **原位 IMG3 与 `8900` 容器封装**：
  - `LLB`（基址 `0x22000000`）、`iBSS`（`0x22000000`）和 `iBEC`（`0x18000000`）均在原 IMG3 的 `DATA` 分区**原位覆盖（`patch_img3_in_place`）**，保留原始 `SHSH`/`CERT`/`sigCheckArea` 结构；同时借助 `WTF.m68ap.RELEASE.dfu` 的 `0x800` 头部封装明文 `fmt=4` `8900` 容器（`iBSS.m68ap.pwned.8900.dfu`、`WTF.m68ap.4.1.dfu`）。
- **核心二进制补丁**：
  - **跳过后续阶段签名校验**：将 `bl image3_validate_signature; subs r4, r0, #0`（`fff7abfd041e`）改为 `movs r4, #0; str r4, [sp, #0x20]; b +0x138`（`002408949ce0`）。
  - **修复 `gBootArgs.virtBase`（`0xc0000000 -> 0x80000000`）**：将 `movs r3, #0xc0`（`c0231b064360`）改为 `movs r3, #0x80`，匹配 iOS 4.1 内核虚拟地址布局。
  - **内核缓存路径**：将 `kernelcache.s5l8900x` 缩短为 `.../kernelcache`。
  - **修复 `RAMDisk` 物理地址传递（`patch_ramdisk_phys`）**：将 `59466368326882460868a168c91a5144` 替换为 `6368a168c91a09188a46584600683268`，确保 `/chosen/memory-map/RAMDisk` 记录物理地址而非虚拟地址，满足 4.1 `ml_static_ptovirt` 要求。
  - **解锁发布版 `iBEC` 普通引导参数与 `debug-enabled`**：改写单次引用的 `snprintf` `"%s "` 格式串指针 `@ 0x7ea8`（`0x18013ff0 -> 0x18016be8`，写入 `-v debug=0x14e amfi=0xff amfi_get_out_of_my_way=1 cs_enforcement_disable=1 `；若指定 `--no-verbose-boot` 则省略 `-v debug=0x14e`），同时完整保留与 `FindNode(0, "", &root)` 共用的空字符串 `@ 0x7bf0`（`0x18013684`），彻底解决序列号/型号/地区/MLB 空白问题；并在 `0x7f3a`（`03f0fdfc -> 01200120`）解锁 `/chosen/debug-enabled=1`。

### 2. 混合 DeviceTree（`scripts/build_hybrid_dt.py`）
以 `3.1.3 M68AP` 设备树为基底并分配新 `AAPL,phandle`：
1. 将 `/arm-io/usb-otg` 替换为 4.1 `/arm-io/usb-complex`（修正 `function-dock_parent` -> `/dock` 与 `function-usb_500_100` -> `/charger`）。
2. 为 `/arm-io/otgphyctrl` 添加 `phy-tuning-val = 0`。
3. 为 `/arm-io/uart0/iap` 补充 `function-dock_parent` 引用 M68 `/dock`。
4. 移植 `/dock` 的 `function-acc_sleep_pwr`、`function-usb_dock_control`、`primary-port-id`。
5. 为 `/arm-io/clcd` 添加 `dot-pitch`（`163`）。
6. 移植 `/arm-io/i2c0/pmu` 的 `backlight-id`、`chargetrap-enabled` 及 `/charger/pmu-measured`（修复电量显示 0%）。
7. 填充 `/chosen` 占位属性（`die-id`、`display-rotation=0`、`display-scale=1`、`software-bundle-version`、`debug-enabled=1`）。
8. 复制 4.1 `/defaults` 节点。
9. 为 `/arm-io/flash-controller0/disk` 补充 31 个 4.1 NAND 属性。
10. 将 `effaceable` 子节点挂入 `/arm-io/nor-flash` 供 `AppleEffaceableNOR` 匹配，同时**保持 `/arm-io/nor-flash/raw-device` 及 `spi2` 多点触控节点原样不变**。

### 3. iOS 4.1 内核缓存补丁（`scripts/patch_bootchain.py`）
基于 `iPhone1,2`（`N82AP`）4.1（`8B117`）Mach-O（`8,015,872 B`），经 `xpwntool` 重压缩为未加密 `complzss` IMG3（`kernelcache.m68ap.4.1.img3`，解压后 Mach-O SHA-256：`bab529c39fc1bf9bd31aee06d25408abc6f8816ff735b459ec348eaf25d0941f`）：

1. **`AppleS5L8900XAES::start` 解锁 UID 密钥（`0x57ed00` / `0x805b5d00`）**：
   - 将 `0030a0e3` 改为 `0130a0e3`（`mov r3, #1`），强制 `fHasUIDKey = 1`。
2. **`AppleKeyStore::load_effaceable_key`（`0x644b40` / `0x8067bb40`）**：
   - 写入固定 32 字节 `M68AP_DKEY_4.1_8B117_KEYSTORE_01` 到 `[r6, #0x58]`，置 `fHaveDKey = 1` 并跳转至 `0x8067bcd8`。
3. **`AppleKeyStore` selector 14 自动构建系统 Keybag（`0x64729c` -> `0x644ba0..0x644c18`）**：
   - 当 `aks_get_system_keybag` 未命中时，在死代码洞 `0x8067bba0` 中调用 `create_keybag`（`0x8067d73c`）+ `set_system_keybag`（`0x8067cd94`）。
4. **纯内存可变 `AppleEffaceableNOR` / `AppleEffaceableStorage`（`0x5d7000..0x5dce40`）**：
   - 屏蔽所有 NOR 读写与擦除驱动接口（`getGroupCount=2`、`getUnitSize=4096`、`eraseGroup/writeUnit/readUnit/formatStorage/effaceLocker -> 0`、`isFormatted -> 1`），保证零 NOR 操作。
   - 将 `getLocker`（`0x8060e050`）与 `setLocker`（`0x8060e07a`）跳板至 RWX 洞（`0x80613c00` / `0x80613c50`），后端采用 52 字节纯内存 `BAG1` 缓冲区（`0x80613dfc..0x80613e40`），使 `keybagd` 可正常持久化 `systembag.kb`，**彻底修复 4 位简易密码**。
5. **移植 3.1.3 `MuxIOH5Adapter` 并恢复 H5 ioctl（`0x803324e0..0x8035c9a0`）**：
   - 4.1 针对 3G（`N82AP`）移除了 `MuxIOH5Adapter` 仅保留 `MuxIOSPIAdapter`。本补丁将 3.1.3 的 `MuxIOH5Adapter`（`0xc0610e18..0xc0611c8c`，`3700 B` 代码、`1076 B` 字符串、重定位 `163` 个 Thumb 字面量、修正 `MuxBuffer` 字段偏移 `+0x28/+0x2c -> +0x24/+0x28`、构造 `MuxBufferManager::getBuffer` 垫片 `0x80333944 -> 0x8034ae79`）整体移植进 4.1 `BasebandSPI` 死代码洞（`0x803324e0` / `0x80333500`），替换 `MuxIOSPIAdapter` 虚表（`0x8035b400`）与实例大小（`0x80 -> 0x84`），并在 `AppleSerialMultiplexer::bsdIoctl`（`0x80348418`）恢复 `ASMIOCGETFLAGS`（`0x4004792c`）与 `ASMIOCSETFLAGS`（`0xc0087936`）——通过独立跳板 `0x80333A34` 调用 `MuxIOH5Adapter::enableH5`，完整保留 `0x8034841e` 原厂 `movs r0, #0; b 0x803484ec` 落点以修复 CommCenter 睡眠 ioctl（`0x200078c8`）触发的 DeepSleep 睡死问题。
   - 4.1 原生 `AppleBaseband.kext` 内置已保留 `baseband,m68` 匹配项。
6. **修补 `Sandbox.kext` 内置 `CommCenter` 规则放行 H5 节点（`0x380b9c`、`0x380ec0`、`0x384a38`、`0x384d5c`）**：
   - 4.1 `Sandbox.kext` 编译后的 `CommCenter` AppleMatch 正则字节码（`fo=0x3807a4..0x38624c`）仅放行了 `/dev/mux.spi-baseband` 与 `/dev/dlci.spi-baseband.`，导致 `CommCenter` 打开 `/dev/mux.h5-baseband` 时在内核 `mac_vnode_check_open` 阶段被 `EPERM` 拦截，触发 35+ 次崩溃重启循环并卡死在启动画面。
   - 本补丁将全部 4 处大端 AppleMatch NFA 状态链（两份 `mux`、两份 `dlci`）中的 `spi-` 改写为 `h5-`（并让 `'5'` 状态直接越过冗余的 `'i'` 指向 `'-'`），同时恢复了 **2G 基带信号与蓝牙开启功能**。

### 4. 恢复 Ramdisk 修补（`scripts/patch_ramdisk_usb.py`）
- `/System/Library/AppleUSBDevice/USBDeviceConfiguration.plist`：将 `devices["iPhone1,1"]["ConfigurationDescriptors"]` 设为 `"standardMuxOnly"`，修复 4.1 恢复 Ramdisk 在 macOS 上的 USB 枚举。
- `/usr/sbin/asr`：修补偏移 `0x1340e`（`10 48 -> f5 e7`）跳过镜像签名校验，并原位重算更新 `CodeDirectory`（`0xfade0c02`）第 19 页 SHA-1 哈希槽。
- `/usr/local/share/restore/options.plist`：将 `SystemPartitionSize` 从 `680` 提升至 `800` MiB，确保扩充 `+32 MiB` 的越狱 RootFS（`702.1 MiB`）通过 ASR 校验。

### 5. 定制 RootFS 与刷机包（`scripts/build_custom_ipsw.py`）
注入 `4.1 N82AP` RootFS（`018-7060-114.dmg`，`HFSX`，注入前先扩容 `+32 MiB` 并对全部注入文件执行 `hfsplus extract` 逐字节回读校验；`MinimumSystemPartition=800`，默认在 `all_flash.m68ap.production/` 保留原厂 3.1.3 `LLB`/`iBoot`，并通过 `idevicerestore --ipsw-info` 校验）：
- `/System/Library/CoreServices/SpringBoard.app/M68AP.plist`：由原厂 4.1 `N82AP.plist` 程序化生成并应用 6 项 M68 差异覆写（`delay-sleep-for-headset-click=True`、`gps=False`、`marketing-name="iPhone"`、`mms=False`、`peer-peer=False`、`telephony-maximum-generation=2.5`），支持 `--homescreen-wallpaper`、`--multitasking`、`--battery-percentage`。
- `/private/etc/bluetool/iPhone1,1.{boot,deepsleep,init}.script`：自 3.1.3 RootFS 提取并注入。
- `/System/Library/PrivateFrameworks/Celestial.framework/M68/`（12 个 plist）与 `/System/Library/Frameworks/AVFoundation.framework/M68/`（4 个 plist）：克隆自 `N82`。
- `/System/Library/LaunchDaemons/`：为 `fairplayd.N82.plist`、`securekeyvaultd.N82.plist` 添加 `iPhone1,1`，并在 `fairplayd.default.plist` 中排除 `iPhone1,1` 避免无限重启。
- `/usr/libexec/lockdownd`：修补 `0xd830`（`va 0xe830`，`2c209de5 -> 5f0100ea` `b 0xedb4`）启用出厂已激活（FactoryActivated）路径。
- `/usr/libexec/keybagd`：将 `effaceable_get_locker`（`0x5458`）与 `effaceable_set_locker`（`0x558c`）重定向读写 `/private/var/keybags/effaceable_bag1.bin`，并用 3 处 `nop`（`0x3c04`、`0x3c2c`、`0x3cb0`）修复 `main()` 逻辑，确保重启后锁屏密码完整保留且无需接触 NOR。
- `/usr/sbin/mediaserverd`：Hook `_CMSessionMgrVibrateForSystemSound`（`0xb788 -> 0x1a04`）调用 `CoreTelephony` `_CTServerConnectionCreate` 与 `_CTServerConnectionSetVibratorState` 驱动 M68 基带震动。
- `/Library/Audio/Plug-Ins/HAL/VirtualAudio.plugin/VirtualAudio`：移植 3.1.3 M68AP 原版 `VirtualAudio`（`1,125,696 B`，保留完整 `RoutingHandler_*_M68` 与 `CoreTelephony` 基带音频路由），并应用 3 处 iOS 4.1 兼容补丁：
  1. 将 4.1 移除的 `_IAPAudioGetDeviceState` 懒加载桩 `@ 0x104d88` 改为 `bx lr`（`08f49fe5 -> 1eff2fe1`）。
  2. 将 `0xf9b60` 的 `CoreTelephony.framework` `dlopen()` 路径从 `PrivateFrameworks` 改为 `Frameworks`。
  3. 将 `lazy_bind`（`0x10d2d6`）与 `LC_SYMTAB`（`0x11073c`）中的 `_IAPAudioGetDeviceState` 重命名为同长度导出符号 `_IAPAudioStartRecording`，确保 `dlopen(..., RTLD_NOW)` 顺利通过。
- `/System/Library/Caches/com.apple.kernelcaches/kernelcache`：写入修补后的 `kernelcache.m68ap.4.1.img3`。

### 6. 可选 Cydia 越狱与完美引导（`scripts/build_m68_jb.py`、`scripts/build_m68_untethered.py`）
- **Cydia 越狱 + OpenSSH（`--jailbreak`）**：在 M68AP 4.1 内核上叠加 12 处 `8B117` ARMv6 越狱补丁（与 M68 硬件补丁零冲突）生成 `out/kernelcache.m68ap.4.1.jb.img3`，RootFS 扩容 `+32 MiB`（`702.1 MiB`）并集成 Legacy-iOS-Kit ARMv6 套件（`fstab_old`、`freeze` Cydia/APT/dpkg、`melder`、`cydiasubstrate5`、`nostash` 与可选 `openssh`/`openssl`）输出 `out/custom_ipsw_4.1_m68ap_jb/`。
- **完美冷启动引导（`--untethered`）**：构建支持 NOR 写入的 `LLB.m68ap.4.1.untether.img3`（`0x95DC` RSA 绕过）与 `iBoot.m68ap.4.1.untether.img3`（`0x1A29C` RSA、`0x126A2` `debug-enabled`、`0x18026700` 重定位 865B Thumb-1 GPT/MBR 解析钩子、`0x121E8 -> 0x18025F38` 单引用冷启动参数并支持 `--no-verbose-boot`），配合 `AppleImage3NORAccess` 恢复内核（NOR 总体积 `649,944 B`，比原厂少 `4,364 B`，NVRAM 前空余约 `300 KiB`）；附带 `scripts/test_untethered_ram.sh` 用于零 NOR 写入 RAM `fsboot` 验证。

---

## 致谢（Credits）

- **[@PeterDobbyojtu](https://github.com/Peterdobby) 与 [`Peterdobby/iPodTouch1G-iOS4.1`](https://github.com/Peterdobby/iPodTouch1G-iOS4.1)**：特别感谢 **`@PeterDobbyojtu`** 及 **`iPodTouch1G-iOS4.1`** 仓库！该项目针对 S5L8900 iOS 4.1 的底层逆向研究、Thumb-1 GPT/MBR `iBoot` 完美引导钩子、原生 macOS Pwnage 2.0 整合、`idevicerestore --ipsw-info` 校验以及 HFSX 分区扩容加固思路，对本项目的完成和本次发布起到了至关重要的作用。
- **planetbeing 与 `xpwn` 贡献者**：提供 `xpwntool`、`dmg`、`hfsplus` 以及 IMG3/8900/`complzss`/`encrcdsa` 格式工具。
- **libimobiledevice 项目组**（`Nikias Bassen / nikias` 及所有贡献者）：提供 `irecovery`、`libirecovery`、`idevicerestore`、`idevicesyslog`、`ideviceinfo`、`usbmuxd`、`libplist`、`libtatsu`。
- **LukeZGD / Legacy-iOS-Kit**：提供 `tools/macos/` 中打包使用的 macOS 通用架构（`x86_64` + `arm64`）工具链预编译二进制、ARMv6 Cydia/OpenSSH 越狱资源包，以及 S5L8900 Pwnage 2.0（`device_s5l8900xall()`）与 macOS 访达设备进程屏蔽思路。
- **iH8sn0w**：**iREB**（早期 Windows 下支持 iPhone 2G S5L8900 Pwned DFU 的经典工具）。
- **iPhone Dev-Team**：早期 S5L8900 `Pwnage` / `redsn0w` 技术研究。
- **The iPhone Wiki & AppleDB**：公开整理 iPhone 2G 3.1.3（`7E18`）与 iPhone 3G 4.1（`8B117`）固件解密密钥。
- 特别感谢 Legacy iOS 社区中所有研究人员、测试者与贡献者，正是开源工具、脚本与技术文档的积累让初代 iPhone 2G 平稳运行 iOS 4.1 成为现实。

---

## 开源协议与免责声明

本仓库中的构建脚本、补丁代码及文档采用 [MIT License](LICENSE) 开源；`tools/macos/` 目录下的第三方开源工具遵循其原有上游协议（GPL/LGPL）。

iOS 系统、IPSW 固件包、内核、DeviceTree 及系统二进制文件的知识产权归 Apple Inc. 所有，本仓库**不分发**任何苹果原厂二进制或固件文件。使用本工具刷机存在一定风险，请在完全理解操作后自行承担风险使用。
