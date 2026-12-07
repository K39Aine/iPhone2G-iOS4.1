#!/usr/bin/env python3
"""Build & audit S5L8900 M68AP untethered NOR bootchain candidates (NEVER flashes NOR).

Produces out/untethered_m68ap/:
  - LLB.m68ap.4.1.untether.img3          (M68 3.1.3 LLB: IMG3 sig + RSA 0x95dc bypass, in-place)
  - iBoot.m68ap.4.1.untether.img3        (M68 3.1.3 iBoot: sig/RSA bypass, virtBase=0x80000000,
                                          kc path, ramdisk phys, cold-boot boot-args & debug-enabled,
                                          relocated Thumb-1 GPT/MBR partition hook)
  - iBoot.m68ap.4.1.untether.ram.dfu     (same patched iBoot tagged 'ibec' for safe RAM fsboot test)
  - kernelcache.m68ap.4.1.norflash.img3  (4.1 M68AP kernelcache + 5 AppleImage3NORAccess patches)
  - nor-layout-audit.json                (exact byte budget against S5L8900 1 MiB CFI NOR < 0xFC000)
  - untether-manifest.json               (patch offsets, objdump checks, SHA-256 checksums)
  - custom_ipsw_4.1_m68ap_nor_staging/   (and _jb_nor_staging/ if JB IPSW exists; NOT auto-flashed)
"""

import argparse
import base64
import hashlib
import json
import os
import plistlib
import shutil
import struct
import subprocess
import sys
import zipfile
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parent
IPSW_DIR = Path(os.environ.get("IPSW_DIR", REPO_ROOT / "ipsw"))
WORK_DIR = Path(os.environ.get("WORK_DIR", REPO_ROOT / "work"))
OUT_DIR = Path(os.environ.get("OUT_DIR", REPO_ROOT / "out"))
TOOLS_DIR = Path(os.environ.get("TOOLS_DIR", REPO_ROOT / "tools" / "macos"))

sys.path.insert(0, str(SCRIPT_DIR))
import patch_bootchain as up
from build_hybrid_dt import build_img3
from unpack_ipsw import decompress_complzss, parse_img3_data

# Pre-compiled pure Thumb-1 GPT/MBR hook from iPodTouch1G-iOS4.1 (originally built for N45AP at 0x18025b00),
# relocated cleanly below into the M68AP 3.1.3 iBoot zero cave @ GPT_HOOK_VA (0x18026700).
PREBUILT_GPT_HOOK_SHA256 = "e50b8fef4223aef6087142d45d60f71350acc9b601fffdb30fb80e1bfc16fa5f"
PREBUILT_GPT_HOOK_B64 = (
    "8LWZsAyTA3kFAA2RBZLuKxXQA33uKxLQQx3bf+4rDtADADQzG3juKwnQHpsAkwybrUwoAKBHBAAgABmw"
    "8L0FmwWY22kUMBSTAPBg+RKQBZgYMADwW/kWkIAgACIgIaNLQAGYRwcABB7m0AkmASINmbJAikIA0Zfg"
    "ATYPLvbRACMCkwSTBJpTHASTBisA0Y/gl0uSANNADyYeQAKbs0Lx0AEjs0AXk4AjmwAAkzkAACMXmgWY"
    "FJygR4AjmwCYQuHROAAA8CP5i0uYQtvROB0A8B35iUuYQtXROABIMADwFvkEADgATDAA8BH5BJA4AFAw"
    "APAM+QUAOABUMADwB/kCAMAjgDoQkFsAmkIC2QE7/zsQkxGVIC0B2SAjEZMQmxGdXUOAI1sBnUIA2R0A"
    "ICMiAJsbFZMVmQSbykCzQBNDIgA5ALJABZgUnACVoEcAI6hCANDG4BKbBJcCkxabA5MAIxwAFJMUmxGa"
    "k0IC0B6bnEIr2yMAIh4N0AybDJpbaRJpGwUSCwyZmxgMmolp0mkJCxIFUhgAkheZIgBYTVhIqEc4AFhL"
    "mEdH5wAjApYEk3fnDZlSS1RImEdSSzgAmEcemwWaAJMNmQybMucEmADwnvgEmwUAGB0A8Jn4BUMEmAgw"
    "APCU+AVDBJgMMADwj/gFQ2/QBJggMADwifgWkASYJDAA8IT4BQAEmCgwAPB/+BKQBJgsMADwevgWmwmV"
    "CJMSmwuQCpOFQlTYA9EImwqak0JP2AqaC5sBIAAhEhhLQQiYCZkSGotBFpkSkhOTFZu1QNlAFpsVmrNA"
    "DUMGkxOZEpuxQNNAEpoZQ7JAA5sHlQ6SD5GrQgTYGNECmwaak0IU2QaYB5kOmg+bEhhLQQOZi0ID2ArR"
    "ApmKQgfZApoDmwaYB5kSGotBDpIPkwyaYwHTGAWaATQaYAEiWmCuMppgDZraYAaZB5oZYVphDpkPmplh"
    "2mEUmxCaATMUkwSbmxgEk0DnHAAaAFXnQbMBGHUDARi82QoARUZJIFBBUlRlwgEYPl4CGOUAARgiXgIY"
    "QngDeBICGkODeMB4GwQTQwAGGENwR1tHUFRdIG5vIEVGSSBQQVJUIChibGs9JXUpCgBbR1BUXSB1bml0"
    "PSV1IGNudD0lZCBwMD0weCV4KzB4JXgKAA=="
)

# 5 AppleImage3NORAccess kernel patches (8B117) allowing restored_external to flash NOR images
NOR_ACCESS_KC_PATCHES = [
    (0x5374C4, "fff716ff", "00200020", "AppleImage3NORAccess verify NORImageData #1"),
    (0x5374F8, "fff7fcfe", "00200020", "AppleImage3NORAccess verify NORImageData #2"),
    (0x5378C5, "28",       "20",       "AppleImage3NORAccess verify LLBImageData #1"),
    (0x5378D0, "051e",     "0025",     "AppleImage3NORAccess verify LLBImageData #2"),
    (0x53850C, "ff",       "00",       "AppleImage3NORAccess security flag bypass"),
]

UNTETHER_DIR = OUT_DIR / "untethered_m68ap"
NOR_TOTAL_BYTES = 0x100000
NOR_NVRAM_START = 0x0FC000
NOR_IMAGES_START_EST = 0x024000
UNTETHER_BOOT_ARGS_VERBOSE_FMT = b"%s -v debug=0x14e amfi=0xff amfi_get_out_of_my_way=1 cs_enforcement_disable=1 \0"
UNTETHER_BOOT_ARGS_QUIET_FMT = b"%s amfi=0xff amfi_get_out_of_my_way=1 cs_enforcement_disable=1 \0"
UNTETHER_BOOT_ARGS_FMT = UNTETHER_BOOT_ARGS_VERBOSE_FMT

GPT_HOOK_VA = 0x18026700
GPT_HOOK_OFF = GPT_HOOK_VA - 0x18000000
GPT_HOOK_MAX_SIZE = 0x500

# Relocation table for PREBUILT_GPT_HOOK_B64 -> M68AP 3.1.3 iBoot @ 0x18026700
GPT_HOOK_RELOCS = [
    (0x2E8, 0x1801B341, 0x1801BE81, "parse_mbr_partitions"),
    (0x2EC, 0x18010375, 0x18010E75, "memalign"),
    (0x2FC, 0x1801C265, 0x1801CDA5, "printf"),
    (0x300, 0x18025E3E, GPT_HOOK_VA + 0x33E, "fmt_gpt_unit"),
    (0x304, 0x180100E5, 0x18010BE5, "free"),
    (0x308, 0x18025E22, GPT_HOOK_VA + 0x322, "fmt_no_efi_part"),
]


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def relocate_gpt_hook() -> bytes:
    raw = bytearray(base64.b64decode(PREBUILT_GPT_HOOK_B64))
    assert hashlib.sha256(raw).hexdigest() == PREBUILT_GPT_HOOK_SHA256, "Prebuilt GPT hook SHA-256 mismatch"
    assert len(raw) <= GPT_HOOK_MAX_SIZE
    for off, old_val, new_val, label in GPT_HOOK_RELOCS:
        got = struct.unpack_from("<I", raw, off)[0]
        assert got == old_val, f"GPT hook reloc {label} @ {off:#x}: {got:#x} != {old_val:#x}"
        struct.pack_into("<I", raw, off, new_val)
    # Confirm zero leftover N45AP 0x180xxxxx addresses remain anywhere in the literal words
    for off in range(0, len(raw) - 4, 4):
        w = struct.unpack_from("<I", raw, off)[0]
        if 0x18000000 <= w < 0x18040000:
            expected_addrs = {nv for _, _, nv, _ in GPT_HOOK_RELOCS}
            assert w in expected_addrs, f"Unexpected unrelocated pointer {w:#x} @ {off:#x}"
    return bytes(raw)


def build_norflash_restore_kernel() -> Path:
    """Build a restore-only kernelcache with AppleImage3NORAccess patches so NOR images can be flashed."""
    std_kc_img3 = OUT_DIR / "kernelcache.m68ap.4.1.img3"
    assert std_kc_img3.is_file(), f"Missing {std_kc_img3}; run patch_bootchain.py first."
    payload, sz = parse_img3_data(std_kc_img3.read_bytes())
    buf = bytearray(decompress_complzss(payload[:sz]))
    assert len(buf) == 8015872 and buf[:4] == bytes.fromhex("cefaedfe")

    for off, exp_hex, rep_hex, desc in NOR_ACCESS_KC_PATCHES:
        exp = bytes.fromhex(exp_hex)
        rep = bytes.fromhex(rep_hex)
        assert buf[off : off + len(exp)] == exp, f"{desc} @ {off:#x}: expected {exp_hex}, got {buf[off:off+len(exp)].hex()}"
        buf[off : off + len(rep)] = rep

    out_macho = WORK_DIR / "build" / "kernelcache_4.1_m68ap_norflash.macho"
    out_img3 = UNTETHER_DIR / "kernelcache.m68ap.4.1.norflash.img3"
    out_macho.parent.mkdir(parents=True, exist_ok=True)
    out_macho.write_bytes(buf)
    subprocess.run([str(TOOLS_DIR / "xpwntool"), str(out_macho), str(out_img3), "-t", str(std_kc_img3)], check=True)
    out_payload, out_sz = parse_img3_data(out_img3.read_bytes())
    assert decompress_complzss(out_payload[:out_sz]) == bytes(buf), "NOR-flash restore kernel roundtrip mismatch"
    print(f"[untether] Built NOR-flash Restore Ramdisk kernelcache -> {out_img3} ({out_img3.stat().st_size} B)")
    return out_img3


def build_untethered_bootchain(verbose_boot: bool = True) -> dict:
    boot_args_fmt = UNTETHER_BOOT_ARGS_VERBOSE_FMT if verbose_boot else UNTETHER_BOOT_ARGS_QUIET_FMT
    UNTETHER_DIR.mkdir(parents=True, exist_ok=True)
    ipsw_313 = IPSW_DIR / "iPhone1,1_3.1.3_7E18_Restore.ipsw"
    iboot_orig_path = WORK_DIR / "analysis" / "iBoot_3.1.3_m68ap.bin"
    assert ipsw_313.is_file(), f"Missing {ipsw_313}"
    assert iboot_orig_path.is_file(), f"Missing {iboot_orig_path}; run unpack_ipsw.py first."

    with zipfile.ZipFile(ipsw_313) as z:
        llb_tmpl = z.read("Firmware/all_flash/all_flash.m68ap.production/LLB.m68ap.RELEASE.img3")
        iboot_tmpl = z.read("Firmware/all_flash/all_flash.m68ap.production/iBoot.m68ap.RELEASE.img3")
        ibec_tmpl = z.read("Firmware/dfu/iBEC.m68ap.RELEASE.dfu")

    # --- 1. Untethered M68AP LLB ---
    llb_raw, llb_sz = parse_img3_data(llb_tmpl)
    assert llb_sz == 69632, f"Unexpected M68 LLB size: {llb_sz}"
    llb = bytearray(llb_raw[:llb_sz])
    up.patch_img3_sig(llb, "LLB-untether", 0x22000000)
    assert llb[0x95DC:0x95DE] == bytes.fromhex("4042"), f"Unexpected LLB @ 0x95dc: {llb[0x95DC:0x95DE].hex()}"
    llb[0x95DC:0x95DE] = bytes.fromhex("0020")  # rsbs r0, r0, #0 -> movs r0, #0

    dis_llb = up.disasm_region(bytes(llb), 0x22000000, 0x95D8, 0x95E2)
    assert "movs\tr0, #0x0" in dis_llb and "<unknown>" not in dis_llb, f"Unexpected LLB RSA disasm:\n{dis_llb}"

    llb_img3 = up.patch_img3_in_place(llb_tmpl, bytes(llb))
    llb_out = UNTETHER_DIR / "LLB.m68ap.4.1.untether.img3"
    llb_out.write_bytes(llb_img3)
    (UNTETHER_DIR / "LLB.m68ap.4.1.untether.bin").write_bytes(llb)

    # --- 2. Untethered M68AP iBoot ---
    iboot_orig = iboot_orig_path.read_bytes()
    assert len(iboot_orig) == 163840, f"Unexpected M68 iBoot size: {len(iboot_orig)}"
    iboot = bytearray(iboot_orig)
    up.patch_img3_sig(iboot, "iBoot-untether", 0x18000000)
    assert iboot[0x1A29C:0x1A29E] == bytes.fromhex("4042"), f"Unexpected iBoot @ 0x1a29c: {iboot[0x1A29C:0x1A29E].hex()}"
    iboot[0x1A29C:0x1A29E] = bytes.fromhex("0020")

    up.patch_virtbase(iboot, "iBoot-untether", 0x18000000)
    up.patch_kc_path(iboot, "iBoot-untether")
    up.patch_ramdisk_phys(iboot, "iBoot-untether", 0x18000000)

    old_rd = b"rd=md0 nand-enable-reformat=1 -progress\0"
    new_rd = b"rd=md0\0"
    rd_pos = iboot.index(old_rd)
    iboot[rd_pos : rd_pos + len(old_rd)] = new_rd.ljust(len(old_rd), b"\0")

    # Preserve shared "" literal @ 0x11F30 (0x1801F990) for FindNode(0, "", &root);
    # instead redirect the snprintf format literal "%s " @ 0x121E8 -> Apple CA CPS slot @ 0x25F38.
    assert iboot[0x11F30:0x11F34] == struct.pack("<I", 0x1801F990), (
        f"Unexpected iBoot empty string literal @ 0x11f30: {iboot[0x11F30:0x11F34].hex()}"
    )
    assert iboot[0x121E8:0x121EC] == struct.pack("<I", 0x18022BCC), (
        f"Unexpected iBoot boot-args format literal @ 0x121e8: {iboot[0x121E8:0x121EC].hex()}"
    )
    assert iboot[0x25F38 : 0x25F38 + 28] == b"Reliance on this certificate"
    assert len(boot_args_fmt) <= 128
    iboot[0x25F38 : 0x25F38 + len(boot_args_fmt)] = boot_args_fmt
    struct.pack_into("<I", iboot, 0x121E8, 0x18025F38)
    print(f"[iBoot-untether] Cold-boot args ({'verbose' if verbose_boot else 'apple-logo'}): {boot_args_fmt[:-1].decode()}")

    assert iboot[0x126A2:0x126A6] == bytes.fromhex("04f0fdfc"), (
        f"Unexpected iBoot debug-enabled gate @ 0x126a2: {iboot[0x126A2:0x126A6].hex()}"
    )
    iboot[0x126A2:0x126A6] = bytes.fromhex("01200120")

    gpt_blob = relocate_gpt_hook()
    assert all(b == 0 for b in iboot[GPT_HOOK_OFF : GPT_HOOK_OFF + len(gpt_blob)]), (
        f"Non-zero bytes in M68 iBoot GPT hook code cave @ {GPT_HOOK_OFF:#x}"
    )
    iboot[GPT_HOOK_OFF : GPT_HOOK_OFF + len(gpt_blob)] = gpt_blob
    assert iboot[0x1BFC8:0x1BFCC] == bytes.fromhex("fff75aff"), (
        f"Unexpected bl parse_mbr_partitions @ 0x1bfc8: {iboot[0x1BFC8:0x1BFCC].hex()}"
    )
    hw1, hw2 = up.thumb_bl(0x1801BFC8, GPT_HOOK_VA)
    iboot[0x1BFC8:0x1BFCC] = struct.pack("<HH", hw1, hw2)
    assert len(iboot) == len(iboot_orig) == 163840

    # Disassembly checks on all patched M68AP iBoot regions
    for name, s_off, e_off, reqs in [
        ("iBoot_rsa", 0x1A298, 0x1A2A2, ["movs\tr0, #0x0"]),
        ("iBoot_dbg", 0x126A0, 0x126A8, ["movs\tr0, #0x1"]),
        ("iBoot_gpt_bl", 0x1BFC4, 0x1BFD0, ["bl\t0x18026700"]),
        ("iBoot_gpt_hook", GPT_HOOK_OFF, GPT_HOOK_OFF + 0x2E0, ["blx\t", "pop\t"]),
    ]:
        dis = up.disasm_region(bytes(iboot), 0x18000000, s_off, e_off)
        assert "<unknown>" not in dis, f"Invalid Thumb opcode in {name}:\n{dis}"
        for req in reqs:
            assert req in dis, f"Missing {req!r} in {name}:\n{dis}"
    print(f"[iBoot-untether] Injected & objdump-verified Thumb-1 GPT/MBR parser hook ({len(gpt_blob)} B @ {GPT_HOOK_VA:#010x})")

    iboot_nor_img3 = build_img3("ibot", bytes(iboot), iboot_tmpl)
    iboot_ram = bytearray(iboot)
    assert iboot_ram[0x0CB4:0x0CB6] == bytes.fromhex("00d1"), (
        f"Unexpected iBoot auto-boot branch @ 0x0cb4: {iboot_ram[0x0CB4:0x0CB6].hex()}"
    )
    iboot_ram[0x0CB4:0x0CB6] = bytes.fromhex("c046")  # Thumb NOP -> drop into Recovery (0x1281)
    assert struct.unpack_from("<II", iboot_ram, 0x24598) == (0x1801FB04, 0x18000809), (
        f"Unexpected bootx cmd table entry @ 0x24598: {struct.unpack_from('<II', iboot_ram, 0x24598)}"
    )
    assert iboot_ram[0x1FCC8:0x1FCCF] == b"fsboot\0"
    assert iboot_ram[0x00798:0x0079A] == bytes.fromhex("f0b5")
    struct.pack_into("<II", iboot_ram, 0x24598, 0x1801FCC8, 0x18000799)
    iboot_ram_dfu = build_img3("ibec", bytes(iboot_ram), ibec_tmpl)

    iboot_out = UNTETHER_DIR / "iBoot.m68ap.4.1.untether.img3"
    iboot_ram_out = UNTETHER_DIR / "iBoot.m68ap.4.1.untether.ram.dfu"
    iboot_out.write_bytes(iboot_nor_img3)
    iboot_ram_out.write_bytes(iboot_ram_dfu)
    (UNTETHER_DIR / "iBoot.m68ap.4.1.untether.bin").write_bytes(iboot)

    # --- 3. Audit S5L8900 CFI NOR 1 MiB layout & size budget ---
    nor_entries = []
    stock_total = 0
    untether_total = 0
    dt_img3 = OUT_DIR / "DeviceTree.m68ap.4.1.img3"
    assert dt_img3.is_file(), f"Missing {dt_img3}; run build_hybrid_dt.py first."

    with zipfile.ZipFile(ipsw_313) as z:
        prefix = "Firmware/all_flash/all_flash.m68ap.production/"
        manifest_lines = [ln.strip() for ln in z.read(prefix + "manifest").decode().splitlines() if ln.strip()]
        for name in manifest_lines:
            stock_sz = len(z.read(prefix + name))
            stock_total += stock_sz
            if name == "LLB.m68ap.RELEASE.img3":
                new_sz = len(llb_img3)
                src = str(llb_out.relative_to(OUT_DIR))
            elif name == "iBoot.m68ap.RELEASE.img3":
                new_sz = len(iboot_nor_img3)
                src = str(iboot_out.relative_to(OUT_DIR))
            elif name == "DeviceTree.m68ap.img3":
                new_sz = dt_img3.stat().st_size
                src = "DeviceTree.m68ap.4.1.img3"
            else:
                new_sz = stock_sz
                src = "stock 3.1.3"
            untether_total += new_sz
            nor_entries.append(dict(name=name, stock_bytes=stock_sz, untether_bytes=new_sz, delta=new_sz - stock_sz, source=src))

    llb_sz_img3 = nor_entries[0]["untether_bytes"]
    non_llb_total = untether_total - llb_sz_img3
    usable_img3_window = NOR_NVRAM_START - NOR_IMAGES_START_EST
    headroom = usable_img3_window - non_llb_total
    assert headroom > 100 * 1024, f"Insufficient NOR headroom before NVRAM (0xFC000): {headroom} B"
    assert untether_total <= stock_total, f"Untethered NOR images larger than stock ({untether_total} > {stock_total})"

    nor_audit = {
        "nor_base": "0x1c000000",
        "nor_total_bytes": NOR_TOTAL_BYTES,
        "nvram_reserved_range": "0x0fc000..0x100000 (16 KiB)",
        "diagnostic_data_range": "0x004000..0x008000 (16 KiB)",
        "stock_all_flash_bytes": stock_total,
        "untether_all_flash_bytes": untether_total,
        "delta_bytes": untether_total - stock_total,
        "non_llb_img3_chain_bytes": non_llb_total,
        "estimated_headroom_before_nvram_bytes": headroom,
        "fits_safely_under_nvram": True,
        "entries": nor_entries,
    }
    (UNTETHER_DIR / "nor-layout-audit.json").write_text(json.dumps(nor_audit, indent=2) + "\n")
    print(
        f"[untether] LLB ({len(llb_img3)} B) + iBoot ({len(iboot_nor_img3)} B) built & objdump-verified. "
        f"NOR budget: {untether_total} B vs stock {stock_total} B (delta {untether_total - stock_total:+d} B, "
        f"~{headroom // 1024} KiB free before NVRAM @ 0xFC000)."
    )
    return {
        "llb_img3": str(llb_out.relative_to(OUT_DIR)),
        "llb_sha256": digest(llb_out),
        "iboot_img3": str(iboot_out.relative_to(OUT_DIR)),
        "iboot_sha256": digest(iboot_out),
        "iboot_ram_dfu": str(iboot_ram_out.relative_to(OUT_DIR)),
        "iboot_ram_sha256": digest(iboot_ram_out),
        "verbose_boot": verbose_boot,
        "iboot_cold_boot_args": boot_args_fmt[:-1].decode(),
        "nor_audit": "untethered_m68ap/nor-layout-audit.json",
    }


def build_staged_nor_ipsw(use_jb: bool = False) -> Path:
    """Assemble a STAGED NOR-flashing IPSW directory (requires explicit user confirmation to flash)."""
    stage_name = "custom_ipsw_4.1_m68ap_jb_nor_staging" if use_jb else "custom_ipsw_4.1_m68ap_nor_staging"
    src_name = "custom_ipsw_4.1_m68ap_jb" if use_jb else "custom_ipsw_4.1_m68ap"
    stage_dir = UNTETHER_DIR / stage_name
    src_ipsw = OUT_DIR / src_name
    if not src_ipsw.is_dir():
        raise FileNotFoundError(f"Missing base custom IPSW directory: {src_ipsw}")
    if stage_dir.exists():
        shutil.rmtree(stage_dir)
    shutil.copytree(src_ipsw, stage_dir)

    flash_dir = stage_dir / "Firmware" / "all_flash" / "all_flash.m68ap.production"
    shutil.copy2(UNTETHER_DIR / "LLB.m68ap.4.1.untether.img3", flash_dir / "LLB.m68ap.RELEASE.img3")
    shutil.copy2(UNTETHER_DIR / "iBoot.m68ap.4.1.untether.img3", flash_dir / "iBoot.m68ap.RELEASE.img3")
    shutil.copy2(OUT_DIR / "DeviceTree.m68ap.4.1.img3", flash_dir / "DeviceTree.m68ap.img3")

    assert not list(stage_dir.rglob("*.bbfw")), "Forbidden .bbfw in NOR staging IPSW"
    info_out = subprocess.check_output([str(TOOLS_DIR / "idevicerestore"), "--ipsw-info", str(stage_dir)], text=True)
    for token in ("Product Version: 4.1", "Build: 8B117", "iPhone1,1", "ChipID: 8900", "BoardID: 00", "Model: m68ap"):
        assert token in info_out, info_out
    print(f"[untether] Staged NOR-enabled IPSW (NOT auto-flashed): {stage_dir}")
    return stage_dir


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--jb", action="store_true", help="Also require & stage NOR-enabled IPSW from the jailbroken RootFS variant")
    ap.add_argument(
        "--no-verbose-boot",
        action="store_true",
        help="Disable verbose boot (-v) on cold boot so the stock Apple logo is displayed.",
    )
    args = ap.parse_args()

    meta = build_untethered_bootchain(verbose_boot=not args.no_verbose_boot)
    nor_kc = build_norflash_restore_kernel()
    meta["norflash_restore_kernelcache"] = str(nor_kc.relative_to(OUT_DIR))
    meta["norflash_restore_kernelcache_sha256"] = digest(nor_kc)
    staged = [str(build_staged_nor_ipsw(use_jb=False).relative_to(OUT_DIR))]
    if args.jb or (OUT_DIR / "custom_ipsw_4.1_m68ap_jb").is_dir():
        staged.append(str(build_staged_nor_ipsw(use_jb=True).relative_to(OUT_DIR)))
    meta["staged_nor_ipsws"] = staged
    (UNTETHER_DIR / "untether-manifest.json").write_text(json.dumps(meta, indent=2) + "\n")
    print("[untether] Wrote out/untethered_m68ap/untether-manifest.json")


if __name__ == "__main__":
    main()
