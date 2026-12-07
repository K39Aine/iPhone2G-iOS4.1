#!/usr/bin/env python3
"""
Build the iOS 4.1 (8B117) Custom RootFS and Custom IPSW directory in out/custom_ipsw_4.1_m68ap/
for iPhone 2G (M68AP / iPhone1,1) without modifying NOR or baseband.
"""

import argparse
import os
import plistlib
import shutil
import struct
import subprocess
import sys
import zipfile

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(SCRIPT_DIR)
IPSW_DIR = os.environ.get("IPSW_DIR", os.path.join(REPO_ROOT, "ipsw"))
WORK_DIR = os.environ.get("WORK_DIR", os.path.join(REPO_ROOT, "work"))
OUT_DIR = os.environ.get("OUT_DIR", os.path.join(REPO_ROOT, "out"))
TOOLS_DIR = os.environ.get("TOOLS_DIR", os.path.join(REPO_ROOT, "tools", "macos"))

DMG_BIN = os.path.join(TOOLS_DIR, "dmg")
HFSPLUS_BIN = os.path.join(TOOLS_DIR, "hfsplus")
OBJDUMP_BIN = (
    os.environ.get("OBJDUMP_BIN")
    or (
        "/Library/Developer/CommandLineTools/usr/bin/objdump"
        if os.path.isfile("/Library/Developer/CommandLineTools/usr/bin/objdump")
        else (shutil.which("objdump") or "objdump")
    )
)

IPSW_313 = os.path.join(IPSW_DIR, "iPhone1,1_3.1.3_7E18_Restore.ipsw")
IPSW_41 = os.path.join(IPSW_DIR, "iPhone1,2_4.1_8B117_Restore.ipsw")
ANALYSIS_DIR = os.path.join(WORK_DIR, "analysis")
BUILD_DIR = os.path.join(WORK_DIR, "build")
ROOTFS_313_DMG = os.path.join(BUILD_DIR, "rootfs_3.1.3_decrypted.dmg")
ROOTFS_41_DMG = os.path.join(BUILD_DIR, "rootfs_4.1_decrypted.dmg")
WORK_HFS = os.path.join(BUILD_DIR, "rootfs_4.1_m68ap_work.hfs")
STAGE_DIR = os.path.join(BUILD_DIR, "stage_m68ap")
OUT_IPSW_DIR = os.path.join(OUT_DIR, "custom_ipsw_4.1_m68ap")

sys.path.insert(0, SCRIPT_DIR)
from hfs_audit import HfsPlusVolume, UdifPartitionReader


def run(cmd):
    print("+", " ".join(cmd))
    res = subprocess.run(cmd, check=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if res.stdout.strip():
        for line in res.stdout.strip().splitlines()[-8:]:
            print(" ", line)
    return res


def hfs_ls(hfs_path: str, target: str) -> str:
    res = subprocess.run(
        [HFSPLUS_BIN, hfs_path, "ls", target],
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    return res.stdout


def patch_lockdownd_bytes(src_path: str, dst_path: str):
    data = bytearray(open(src_path, "rb").read())
    off = 0xD830
    va = 0xE830
    expected_830 = bytes.fromhex("2c209de5")  # ldr r2, [sp, #0x2c]
    expected_838 = bytes.fromhex("0400000a")  # beq 0xe850
    actual_830 = bytes(data[off : off + 4])
    actual_838 = bytes(data[off + 8 : off + 12])
    assert actual_830 == expected_830, f"Unexpected lockdownd @ {off:#x}: {actual_830.hex()} != {expected_830.hex()}"
    assert actual_838 == expected_838, f"Unexpected lockdownd @ {off+8:#x}: {actual_838.hex()} != {expected_838.hex()}"

    # Redirect lockdownd to FactoryActivated path when no activation record is stored
    data[off : off + 4] = bytes.fromhex("5f0100ea")
    open(dst_path, "wb").write(data)

    out = subprocess.check_output(
        [
            OBJDUMP_BIN,
            "-d",
            "--triple=armv6-apple-darwin",
            f"--start-address={va - 8:#x}",
            f"--stop-address={va + 20:#x}",
            dst_path,
        ],
        text=True,
    )
    print("[lockdownd] Disassembly verification:")
    ok = False
    for line in out.splitlines():
        if ":" in line:
            print(" ", line.strip())
            if "e830:" in line and "0xedb4" in line:
                ok = True
    assert ok, f"Disassembly check failed for lockdownd patch at {va:#x}:\n{out}"


def arm_b(src_va: int, dst_va: int, cond: int = 0xE, link: bool = False) -> int:
    diff = dst_va - (src_va + 8)
    assert diff % 4 == 0, f"Unaligned ARM branch target: {src_va:#x} -> {dst_va:#x}"
    op = 0x0B000000 if link else 0x0A000000
    return (cond << 28) | op | ((diff >> 2) & 0x00FFFFFF)


def arm_bl(src_va: int, dst_va: int) -> int:
    return arm_b(src_va, dst_va, cond=0xE, link=True)


def arm_ldr_pc(rd: int, pc_va: int, lit_va: int) -> int:
    diff = lit_va - (pc_va + 8)
    assert -0xFFF <= diff <= 0xFFF, f"PC-relative LDR out of range: {pc_va:#x} -> {lit_va:#x}"
    u = 1 if diff >= 0 else 0
    return 0xE51F0000 | (u << 23) | (rd << 12) | abs(diff)


def patch_keybagd_bytes(src_path: str, dst_path: str):
    """Redirect keybagd effaceable_get_locker (0x5458) & effaceable_set_locker (0x558c)
    to persist the 52-byte BAG1 locker in /private/var/keybags/effaceable_bag1.bin
    so passcodes survive reboots without touching NOR flash.
    """
    data = bytearray(open(src_path, "rb").read())
    magic, _, _, _, _, _, flags = struct.unpack_from("<7I", data, 0)
    assert magic == 0xFEEDFACE and (flags & 0x200000) == 0, f"Unexpected keybagd Mach-O header/PIE flags: {magic:#x}, {flags:#x}"

    va_bias = 0x1000
    assert data[0x5460 - va_bias : 0x5464 - va_bias] == bytes.fromhex("000d2de9"), "Unexpected keybagd effaceable_get_locker @ 0x5460"
    assert data[0x558C - va_bias : 0x5594 - va_bias] == bytes.fromhex("f0402de90c708de2"), "Unexpected keybagd effaceable_set_locker @ 0x558c"

    # Layout for effaceable_get_locker @ 0x5458..0x5588 (304 B available)
    get_va = 0x5458
    get_n_insns = 25
    get_lit_va = get_va + get_n_insns * 4
    lit_get_path = get_lit_va + 0x00
    lit_enotfound = get_lit_va + 0x04
    lit_eio = get_lit_va + 0x08
    get_path_va = get_lit_va + 0x0C
    get_path_bytes = b"/private/var/keybags/effaceable_bag1.bin\x00"
    get_nf_va = get_va + 21 * 4
    get_err_va = get_va + 23 * 4

    get_insns = [
        0xE92D4070,                                  # +00: push {r4, r5, r6, lr}
        0xE1A04001,                                  # +04: mov r4, r1 (out_buf)
        0xE1A05002,                                  # +08: mov r5, r2 (inout_len)
        arm_ldr_pc(0, get_va + 3 * 4, lit_get_path), # +0c: ldr r0, =get_path_va
        0xE3A01000,                                  # +10: mov r1, #0 (O_RDONLY)
        0xE3A02000,                                  # +14: mov r2, #0
        arm_bl(get_va + 6 * 4, 0x6FBC),              # +18: bl _open
        0xE3500000,                                  # +1c: cmp r0, #0
        arm_b(get_va + 8 * 4, get_nf_va, cond=0xB),  # +20: blt not_found
        0xE1A06000,                                  # +24: mov r6, r0 (fd)
        0xE1A01004,                                  # +28: mov r1, r4 (out_buf)
        0xE5952000,                                  # +2c: ldr r2, [r5] (*inout_len)
        arm_bl(get_va + 12 * 4, 0x6FD4),             # +30: bl _read
        0xE1A04000,                                  # +34: mov r4, r0 (n)
        0xE1A00006,                                  # +38: mov r0, r6 (fd)
        arm_bl(get_va + 15 * 4, 0x6F68),             # +3c: bl _close
        0xE3540000,                                  # +40: cmp r4, #0
        arm_b(get_va + 17 * 4, get_err_va, cond=0xD),# +44: ble err_io
        0xE5854000,                                  # +48: str r4, [r5] (*inout_len = n)
        0xE3A00000,                                  # +4c: mov r0, #0
        0xE8BD8070,                                  # +50: pop {r4, r5, r6, pc}
        arm_ldr_pc(0, get_nf_va, lit_enotfound),     # +54: ldr r0, =0xE00002F0
        0xE8BD8070,                                  # +58: pop {r4, r5, r6, pc}
        arm_ldr_pc(0, get_err_va, lit_eio),          # +5c: ldr r0, =0xE00002BC
        0xE8BD8070,                                  # +60: pop {r4, r5, r6, pc}
    ]
    assert len(get_insns) == get_n_insns
    get_blob = struct.pack(f"<{get_n_insns}I3I", *get_insns, get_path_va, 0xE00002F0, 0xE00002BC) + get_path_bytes
    assert get_va + len(get_blob) <= 0x5588, f"effaceable_get_locker overflow: {get_va + len(get_blob):#x}"
    data[get_va - va_bias : get_va - va_bias + len(get_blob)] = get_blob

    # Layout for effaceable_set_locker @ 0x558c..0x5688 (252 B available)
    set_va = 0x558C
    set_n_insns = 25
    set_lit_va = set_va + set_n_insns * 4
    lit_dir = set_lit_va + 0x00
    lit_set_path = set_lit_va + 0x04
    lit_oflags = set_lit_va + 0x08
    lit_set_eio = set_lit_va + 0x0C
    dir_str_va = set_lit_va + 0x10
    dir_str_bytes = b"/private/var/keybags\x00"
    set_err_va = set_va + 23 * 4

    set_insns = [
        0xE92D4070,                                   # +00: push {r4, r5, r6, lr}
        0xE1A04001,                                   # +04: mov r4, r1 (in_buf)
        0xE1A05002,                                   # +08: mov r5, r2 (len)
        arm_ldr_pc(0, set_va + 3 * 4, lit_dir),       # +0c: ldr r0, =dir_str_va
        0xE3A01D07,                                   # +10: mov r1, #0x1c0
        arm_bl(set_va + 5 * 4, 0x6FB8),               # +14: bl _mkdir
        arm_ldr_pc(0, set_va + 6 * 4, lit_set_path),  # +18: ldr r0, =get_path_va
        arm_ldr_pc(1, set_va + 7 * 4, lit_oflags),    # +1c: ldr r1, =0x0601 (O_WRONLY|O_CREAT|O_TRUNC)
        0xE3A02D06,                                   # +20: mov r2, #0x180
        arm_bl(set_va + 9 * 4, 0x6FBC),               # +24: bl _open
        0xE3500000,                                   # +28: cmp r0, #0
        arm_b(set_va + 11 * 4, set_err_va, cond=0xB), # +2c: blt set_err
        0xE1A06000,                                   # +30: mov r6, r0 (fd)
        0xE1A01004,                                   # +34: mov r1, r4 (in_buf)
        0xE1A02005,                                   # +38: mov r2, r5 (len)
        arm_bl(set_va + 15 * 4, 0x6FFC),              # +3c: bl _write
        0xE1A04000,                                   # +40: mov r4, r0 (n)
        0xE1A00006,                                   # +44: mov r0, r6 (fd)
        arm_bl(set_va + 18 * 4, 0x6F68),              # +48: bl _close
        0xE1540005,                                   # +4c: cmp r4, r5
        arm_b(set_va + 20 * 4, set_err_va, cond=0x1), # +50: bne set_err
        0xE3A00000,                                   # +54: mov r0, #0
        0xE8BD8070,                                   # +58: pop {r4, r5, r6, pc}
        arm_ldr_pc(0, set_err_va, lit_set_eio),       # +5c: ldr r0, =0xE00002BC
        0xE8BD8070,                                   # +60: pop {r4, r5, r6, pc}
    ]
    assert len(set_insns) == set_n_insns
    set_blob = struct.pack(f"<{set_n_insns}I4I", *set_insns, dir_str_va, get_path_va, 0x0601, 0xE00002BC) + dir_str_bytes
    assert set_va + len(set_blob) <= 0x5688, f"effaceable_set_locker overflow: {set_va + len(set_blob):#x}"
    data[set_va - va_bias : set_va - va_bias + len(set_blob)] = set_blob

    # In main(): always attempt loadKeyBag("/private/var/keybags", "systembag") even when
    # kernel sel14 auto-bootstrap already created an empty keybag, and NOP the two
    # fatality() -> reboot() calls so first boot cleanly falls back to the empty keybag.
    main_nops = [
        (0x3C04, "3200001a", "always attempt loadKeyBag after sel14"),
        (0x3C2C, "a6ffffeb", "skip fatality() when loadKeyBag returns NULL"),
        (0x3CB0, "85ffffeb", "skip fatality() when kb_deserialize/kb_set fails"),
    ]
    arm_nop = bytes.fromhex("0000a0e1")  # mov r0, r0 / nop
    for patch_va, exp_hex, desc in main_nops:
        off = patch_va - va_bias
        exp_bytes = bytes.fromhex(exp_hex)
        assert data[off : off + 4] == exp_bytes, (
            f"Unexpected keybagd main() bytes ({desc}) @ {patch_va:#x}: {data[off : off + 4].hex()} != {exp_hex}"
        )
        data[off : off + 4] = arm_nop

    with open(dst_path, "wb") as f:
        f.write(data)

    for label, start_va, end_va, reqs in [
        ("effaceable_get_locker", get_va, get_lit_va, ["0x6fbc", "0x6fd4", "0x6f68"]),
        ("effaceable_set_locker", set_va, set_lit_va, ["0x6fb8", "0x6fbc", "0x6ffc", "0x6f68"]),
    ]:
        out = subprocess.check_output(
            [OBJDUMP_BIN, "-d", "--triple=armv6-apple-darwin", f"--start-address={start_va:#x}", f"--stop-address={end_va:#x}", dst_path],
            text=True,
        )
        assert "<unknown>" not in out, f"Invalid instruction in keybagd {label}:\n{out}"
        for r in reqs:
            assert r in out, f"Missing {r} in keybagd {label}:\n{out}"

    for patch_va, _, desc in main_nops:
        out = subprocess.check_output(
            [OBJDUMP_BIN, "-d", "--triple=armv6-apple-darwin", f"--start-address={patch_va - 4:#x}", f"--stop-address={patch_va + 8:#x}", dst_path],
            text=True,
        )
        assert "<unknown>" not in out, f"Invalid instruction in keybagd main() ({desc}):\n{out}"
        addr_tag = f"{patch_va:x}:"
        matched = [line for line in out.splitlines() if addr_tag in line and ("nop" in line or "mov\tr0, r0" in line)]
        assert matched, f"Expected nop at {patch_va:#x} ({desc}):\n{out}"

    print(
        "[keybagd] Redirected effaceable_get_locker (0x5458) & effaceable_set_locker (0x558c) "
        "-> /private/var/keybags/effaceable_bag1.bin + main() always-load/no-fatality-reboot (objdump verified)"
    )


def patch_mediaserverd_vibrator_bytes(src_path: str, dst_path: str):
    """Hook mediaserverd _CMSessionMgrVibrateForSystemSound call @ 0xb788 to trigger
    M68AP baseband vibrator via CoreTelephony _CTServerConnectionSetVibratorState.
    """
    data = bytearray(open(src_path, "rb").read())
    magic, _, _, _, _, _, flags = struct.unpack_from("<7I", data, 0)
    assert magic == 0xFEEDFACE and (flags & 0x200000) == 0, f"Unexpected mediaserverd Mach-O header/PIE flags: {magic:#x}, {flags:#x}"

    va_bias = 0x1000
    cave_va = 0x1A00
    cave_off = cave_va - va_bias
    assert bytes(data[cave_off : cave_off + 0x180]) == b"\x00" * 0x180, "mediaserverd header pad @ 0x1a00 is not zero"
    call_va = 0xB788
    call_off = call_va - va_bias
    assert bytes(data[call_off : call_off + 4]) == bytes.fromhex("931902eb"), (
        f"Unexpected _CMSessionMgrVibrateForSystemSound call @ {call_va:#x}: {data[call_off : call_off + 4].hex()}"
    )

    # 0x1a00: dummy callback `bx lr`
    dummy_cb_va = 0x1A00
    fn_va = 0x1A04
    n_insns = 44
    lit_va = fn_va + n_insns * 4
    lit_globals = lit_va + 0x00
    lit_ct_path = lit_va + 0x04
    lit_sym_create = lit_va + 0x08
    lit_sym_setvib = lit_va + 0x0C
    lit_dummy_cb = lit_va + 0x10
    lit_on_ms = lit_va + 0x14

    str_ct_path = b"/System/Library/Frameworks/CoreTelephony.framework/CoreTelephony\x00"
    str_create = b"_CTServerConnectionCreate\x00"
    str_setvib = b"_CTServerConnectionSetVibratorState\x00"
    str_ct_path_va = lit_va + 0x18
    str_create_va = str_ct_path_va + len(str_ct_path)
    str_setvib_va = str_create_va + len(str_create)

    do_vib_va = fn_va + 30 * 4
    done_va = fn_va + 41 * 4

    insns = [
        0xE92D4070,                                   #  0: push {r4, r5, r6, lr}
        0xE24DD010,                                   #  1: sub sp, sp, #16
        arm_ldr_pc(4, fn_va + 2 * 4, lit_globals),    #  2: ldr r4, =0x93400 (&gCTConn, +4=&gSetVibFn)
        0xE5945004,                                   #  3: ldr r5, [r4, #4]
        0xE3550000,                                   #  4: cmp r5, #0
        arm_b(fn_va + 5 * 4, do_vib_va, cond=0x1),    #  5: bne do_vibrate
        arm_ldr_pc(0, fn_va + 6 * 4, lit_ct_path),    #  6: ldr r0, =str_ct_path_va
        0xE3A01001,                                   #  7: mov r1, #1 (RTLD_LAZY)
        arm_bl(fn_va + 8 * 4, 0x91EB8),               #  8: bl _dlopen
        0xE2506000,                                   #  9: subs r6, r0, #0
        arm_b(fn_va + 10 * 4, done_va, cond=0x0),     # 10: beq done
        0xE1A00006,                                   # 11: mov r0, r6
        arm_ldr_pc(1, fn_va + 12 * 4, lit_sym_create),# 12: ldr r1, =str_create_va
        arm_bl(fn_va + 13 * 4, 0x91EBC),              # 13: bl _dlsym
        0xE2505000,                                   # 14: subs r5, r0, #0
        arm_b(fn_va + 15 * 4, done_va, cond=0x0),     # 15: beq done
        0xE1A00006,                                   # 16: mov r0, r6
        arm_ldr_pc(1, fn_va + 17 * 4, lit_sym_setvib),# 17: ldr r1, =str_setvib_va
        arm_bl(fn_va + 18 * 4, 0x91EBC),              # 18: bl _dlsym
        0xE2506000,                                   # 19: subs r6, r0, #0
        arm_b(fn_va + 20 * 4, done_va, cond=0x0),     # 20: beq done
        0xE3A00000,                                   # 21: mov r0, #0
        arm_ldr_pc(1, fn_va + 22 * 4, lit_dummy_cb),  # 22: ldr r1, =dummy_cb_va
        0xE3A02000,                                   # 23: mov r2, #0
        0xE12FFF35,                                   # 24: blx r5 (_CTServerConnectionCreate)
        0xE3500000,                                   # 25: cmp r0, #0
        arm_b(fn_va + 26 * 4, done_va, cond=0x0),     # 26: beq done
        0xE5840000,                                   # 27: str r0, [r4]
        0xE5846004,                                   # 28: str r6, [r4, #4]
        0xE1A05006,                                   # 29: mov r5, r6
        0xE5941000,                                   # 30 (do_vibrate): ldr r1, [r4]
        0xE3510000,                                   # 31: cmp r1, #0
        arm_b(fn_va + 32 * 4, done_va, cond=0x0),     # 32: beq done
        0xE28D0008,                                   # 33: add r0, sp, #8 (&err)
        0xE3A02001,                                   # 34: mov r2, #1 (one-shot)
        0xE3A0300A,                                   # 35: mov r3, #10 (intensity)
        arm_ldr_pc(6, fn_va + 36 * 4, lit_on_ms),     # 36: ldr r6, =400 (on_ms)
        0xE58D6000,                                   # 37: str r6, [sp, #0]
        0xE2466001,                                   # 38: sub r6, r6, #1 (off_ms = 399)
        0xE58D6004,                                   # 39: str r6, [sp, #4]
        0xE12FFF35,                                   # 40: blx r5 (_CTServerConnectionSetVibratorState)
        0xE3A00000,                                   # 41 (done): mov r0, #0
        0xE28DD010,                                   # 42: add sp, sp, #16
        0xE8BD8070,                                   # 43: pop {r4, r5, r6, pc}
    ]
    assert len(insns) == n_insns
    blob = (
        struct.pack(
            f"<I{n_insns}I6I",
            0xE12FFF1E,
            *insns,
            0x00093400,
            str_ct_path_va,
            str_create_va,
            str_setvib_va,
            dummy_cb_va,
            400,
        )
        + str_ct_path
        + str_create
        + str_setvib
    )
    assert len(blob) <= 0x180, f"mediaserverd vibrator payload overflow: {len(blob)}"
    data[cave_off : cave_off + len(blob)] = blob
    data[call_off : call_off + 4] = struct.pack("<I", arm_bl(call_va, fn_va))

    with open(dst_path, "wb") as f:
        f.write(data)

    import tempfile
    hdr = struct.pack("<7I", 0xFEEDFACE, 12, 6, 2, 1, 124, 0)
    code_region = bytes(data[cave_off : lit_va - va_bias])
    seg = struct.pack("<II16s8I", 1, 124, b"__TEXT".ljust(16, b"\x00"), dummy_cb_va - 0x1000, len(code_region) + 0x1000, 0, len(code_region) + 0x1000, 7, 5, 1, 0)
    sect = struct.pack("<16s16s9I", b"__text".ljust(16, b"\x00"), b"__TEXT".ljust(16, b"\x00"), dummy_cb_va, len(code_region), 0x1000, 2, 0, 0, 0x80000400, 0, 0)
    with tempfile.NamedTemporaryFile(suffix=".macho", delete=False) as tf:
        tf.write(hdr + seg + sect + b"\x00" * (0x1000 - 152) + code_region)
        tmp_macho = tf.name
    try:
        out_cave = subprocess.check_output([OBJDUMP_BIN, "-d", "--triple=armv6-apple-darwin", tmp_macho], text=True)
    finally:
        os.unlink(tmp_macho)
    out_hook = subprocess.check_output(
        [OBJDUMP_BIN, "-d", "--triple=armv6-apple-darwin", f"--start-address={call_va - 4:#x}", f"--stop-address={call_va + 8:#x}", dst_path],
        text=True,
    )
    assert "<unknown>" not in out_cave, f"Invalid opcode in mediaserverd vibrator payload:\n{out_cave}"
    for req in ("0x91eb8", "0x91ebc", "blx\tr5", "bx\tlr"):
        assert req in out_cave, f"Missing {req} in mediaserverd vibrator payload:\n{out_cave}"
    assert "b788:" in out_hook and "0x1a04" in out_hook, f"Unexpected mediaserverd hook @ 0xb788:\n{out_hook}"
    print("[mediaserverd] Hooked _CMSessionMgrVibrateForSystemSound @ 0xb788 -> M68 baseband vibrator @ 0x1a04 (objdump verified)")


def patch_virtualaudio_313_bytes(raw3: bytes, dst_path: str):
    """Transplant 3.1.3 M68AP VirtualAudio (retains RoutingHandler_*_M68 + CoreTelephony baseband audio/vibrator)
    with iOS 4.1 compatibility patches:
      1. Stub removed _IAPAudioGetDeviceState lazy import @ 0x104d88 -> bx lr (callers pre-zero *outState and ignore r0)
      2. Update CoreTelephony dlopen path @ 0xf9b60 from PrivateFrameworks -> Frameworks
      3. Rename _IAPAudioGetDeviceState in lazy_bind (0x10d2d6) and LC_SYMTAB strtab (0x11073c) to exported
         23-char IAP.framework symbol _IAPAudioStartRecording so dlopen(..., RTLD_NOW) succeeds
    """
    assert len(raw3) == 1125696, f"Unexpected 3.1.3 VirtualAudio size: {len(raw3)}"
    data = bytearray(raw3)

    stub_off = 0x104D88
    assert bytes(data[stub_off : stub_off + 4]) == bytes.fromhex("08f49fe5"), (
        f"Unexpected _IAPAudioGetDeviceState stub @ {stub_off:#x}: {data[stub_off : stub_off + 4].hex()}"
    )
    data[stub_off : stub_off + 4] = bytes.fromhex("1eff2fe1")  # bx lr

    ct_off = 0xF9B60
    old_ct = b"/System/Library/PrivateFrameworks/CoreTelephony.framework/CoreTelephony\x00"
    new_ct = b"/System/Library/Frameworks/CoreTelephony.framework/CoreTelephony\x00".ljust(len(old_ct), b"\x00")
    assert bytes(data[ct_off : ct_off + len(old_ct)]) == old_ct, (
        f"Unexpected CoreTelephony path @ {ct_off:#x}: {bytes(data[ct_off : ct_off + len(old_ct)])!r}"
    )
    data[ct_off : ct_off + len(old_ct)] = new_ct

    old_sym = b"_IAPAudioGetDeviceState\x00"
    new_sym = b"_IAPAudioStartRecording\x00"
    for sym_off in (0x10D2D6, 0x11073C):
        assert bytes(data[sym_off : sym_off + len(old_sym)]) == old_sym, (
            f"Unexpected symbol @ {sym_off:#x}: {bytes(data[sym_off : sym_off + len(old_sym)])!r}"
        )
        data[sym_off : sym_off + len(old_sym)] = new_sym
    assert b"_IAPAudioGetDeviceState" not in data, "_IAPAudioGetDeviceState still present in VirtualAudio"

    with open(dst_path, "wb") as f:
        f.write(data)

    out = subprocess.check_output(
        [
            OBJDUMP_BIN,
            "-d",
            "--triple=armv6-apple-darwin",
            f"--start-address={stub_off - 4:#x}",
            f"--stop-address={stub_off + 8:#x}",
            dst_path,
        ],
        text=True,
    )
    print("[VirtualAudio] Patched 3.1.3 M68AP VirtualAudio for iOS 4.1 (disassembly verification):")
    ok = False
    for line in out.splitlines():
        if ":" in line:
            print(" ", line.strip())
            if "104d88:" in line and "bx\tlr" in line:
                ok = True
    assert ok, f"Disassembly check failed for _IAPAudioGetDeviceState stub @ {stub_off:#x}:\n{out}"
    print(f"[VirtualAudio] Updated CoreTelephony dlopen path @ {ct_off:#x} -> /System/Library/Frameworks/CoreTelephony.framework/CoreTelephony")
    print("[VirtualAudio] Renamed lazy_bind/symtab _IAPAudioGetDeviceState -> _IAPAudioStartRecording (RTLD_NOW safe)")


def generate_m68ap_springboard_plist(
    v4: HfsPlusVolume,
    dst_path: str,
    homescreen_wallpaper: bool = False,
    multitasking: bool = False,
    battery_percentage: bool = False,
):
    """Derive SpringBoard M68AP.plist cleanly from stock 4.1 N82AP.plist."""
    n82_raw = v4.read_file("/System/Library/CoreServices/SpringBoard.app/N82AP.plist")
    pl = plistlib.loads(n82_raw)
    caps = pl["capabilities"]
    caps["delay-sleep-for-headset-click"] = True
    caps["gps"] = False
    caps["marketing-name"] = "iPhone"
    caps["mms"] = False
    caps["peer-peer"] = False
    caps["telephony-maximum-generation"] = 2.5
    if homescreen_wallpaper:
        caps["homescreen-wallpaper"] = True
    if multitasking:
        caps["multitasking"] = True
    if battery_percentage:
        caps["gas-gauge-battery"] = True
    with open(dst_path, "wb") as f:
        plistlib.dump(pl, f, fmt=plistlib.FMT_BINARY)
    print(
        f"[stage] Generated SpringBoard M68AP.plist from 4.1 N82AP.plist "
        f"({len(n82_raw)} B -> {os.path.getsize(dst_path)} B, "
        f"homescreen-wallpaper={homescreen_wallpaper}, "
        f"multitasking={multitasking}, "
        f"gas-gauge-battery={battery_percentage})"
    )


def stage_files(
    homescreen_wallpaper: bool = False,
    multitasking: bool = False,
    battery_percentage: bool = False,
):
    if os.path.exists(STAGE_DIR):
        shutil.rmtree(STAGE_DIR)
    os.makedirs(STAGE_DIR, exist_ok=True)

    r3 = UdifPartitionReader(ROOTFS_313_DMG)
    v3 = HfsPlusVolume(r3)
    v3.build_index()

    r4 = UdifPartitionReader(ROOTFS_41_DMG)
    v4 = HfsPlusVolume(r4)
    v4.build_index()

    # 1. SpringBoard M68AP.plist derived from stock 4.1 N82AP.plist
    sb_dst = os.path.join(STAGE_DIR, "M68AP.plist")
    generate_m68ap_springboard_plist(
        v4,
        sb_dst,
        homescreen_wallpaper=homescreen_wallpaper,
        multitasking=multitasking,
        battery_percentage=battery_percentage,
    )

    # 2. Extract 3.1.3 bluetool scripts for iPhone1,1
    bt_dir = os.path.join(STAGE_DIR, "bluetool")
    os.makedirs(bt_dir, exist_ok=True)
    bt_scripts = []
    for name in ("iPhone1,1.boot.script", "iPhone1,1.deepsleep.script", "iPhone1,1.init.script"):
        raw = v3.read_file(f"/private/etc/bluetool/{name}")
        p = os.path.join(bt_dir, name)
        open(p, "wb").write(raw)
        bt_scripts.append((name, p))
    print(f"[stage] Extracted {len(bt_scripts)} bluetool scripts from 3.1.3 RootFS")

    # 3. Extract 4.1 Celestial/N82 plists and AVFoundation/N82 plists + LaunchDaemons + lockdownd
    cel_dir = os.path.join(STAGE_DIR, "Celestial_M68")
    avf_dir = os.path.join(STAGE_DIR, "AVFoundation_M68")
    ld_dir = os.path.join(STAGE_DIR, "LaunchDaemons")
    os.makedirs(cel_dir, exist_ok=True)
    os.makedirs(avf_dir, exist_ok=True)
    os.makedirs(ld_dir, exist_ok=True)

    cel_files = []
    for name, (kind, _, _) in v4.list_dir("/System/Library/PrivateFrameworks/Celestial.framework/N82"):
        if kind == "file":
            p = os.path.join(cel_dir, name)
            open(p, "wb").write(v4.read_file(f"/System/Library/PrivateFrameworks/Celestial.framework/N82/{name}"))
            cel_files.append((name, p))
    assert len(cel_files) == 12, f"Expected 12 Celestial plists, got {len(cel_files)}"

    avf_files = []
    for name in (
        "AVAssetExportPresets.plist",
        "AVCaptureSession.plist",
        "AVFoundationSupport.plist",
        "AVVideoComposition.plist",
    ):
        p = os.path.join(avf_dir, name)
        open(p, "wb").write(v4.read_file(f"/System/Library/Frameworks/AVFoundation.framework/N82/{name}"))
        avf_files.append((name, p))
    assert len(avf_files) == 4

    # LaunchDaemons: add iPhone1,1 to LimitLoadToHardware['machine']
    daemon_files = []
    for name in ("com.apple.fairplayd.N82.plist", "com.apple.securekeyvaultd.N82.plist"):
        raw = v4.read_file(f"/System/Library/LaunchDaemons/{name}")
        pl = plistlib.loads(raw)
        machines = pl.setdefault("LimitLoadToHardware", {}).setdefault("machine", [])
        if "iPhone1,1" not in machines:
            machines.append("iPhone1,1")
        p = os.path.join(ld_dir, name)
        with open(p, "wb") as f:
            plistlib.dump(pl, f, fmt=plistlib.FMT_BINARY)
        daemon_files.append((name, p))
        print(f"[stage] {name} LimitLoadToHardware.machine = {machines}")

    # Disable com.apple.fairplayd.default respawn loop by excluding iPhone1,1 via LimitLoadFromHardware
    fp_def_name = "com.apple.fairplayd.default.plist"
    fp_raw = v4.read_file(f"/System/Library/LaunchDaemons/{fp_def_name}")
    fp_pl = plistlib.loads(fp_raw)
    from_machines = fp_pl.setdefault("LimitLoadFromHardware", {}).setdefault("machine", [])
    if "iPhone1,1" not in from_machines:
        from_machines.append("iPhone1,1")
    fp_p = os.path.join(ld_dir, fp_def_name)
    with open(fp_p, "wb") as f:
        plistlib.dump(fp_pl, f, fmt=plistlib.FMT_BINARY)
    daemon_files.append((fp_def_name, fp_p))
    print(f"[stage] {fp_def_name} LimitLoadFromHardware.machine = {from_machines}")

    lock_orig = os.path.join(STAGE_DIR, "lockdownd.orig")
    lock_patched = os.path.join(STAGE_DIR, "lockdownd")
    run([HFSPLUS_BIN, WORK_HFS, "extract", "/usr/libexec/lockdownd", lock_orig])
    patch_lockdownd_bytes(lock_orig, lock_patched)

    va3_raw = v3.read_file("/Library/Audio/Plug-Ins/HAL/VirtualAudio.plugin/VirtualAudio")
    va_patched = os.path.join(STAGE_DIR, "VirtualAudio")
    patch_virtualaudio_313_bytes(va3_raw, va_patched)

    kb_orig = os.path.join(STAGE_DIR, "keybagd.orig")
    kb_patched = os.path.join(STAGE_DIR, "keybagd")
    run([HFSPLUS_BIN, WORK_HFS, "extract", "/usr/libexec/keybagd", kb_orig])
    patch_keybagd_bytes(kb_orig, kb_patched)

    ms_orig = os.path.join(STAGE_DIR, "mediaserverd.orig")
    ms_patched = os.path.join(STAGE_DIR, "mediaserverd")
    run([HFSPLUS_BIN, WORK_HFS, "extract", "/usr/sbin/mediaserverd", ms_orig])
    patch_mediaserverd_vibrator_bytes(ms_orig, ms_patched)

    return {
        "sb_plist": sb_dst,
        "bluetool": bt_scripts,
        "celestial": cel_files,
        "avfoundation": avf_files,
        "launchdaemons": daemon_files,
        "lockdownd": lock_patched,
        "virtualaudio": va_patched,
        "keybagd": kb_patched,
        "mediaserverd": ms_patched,
    }


def verify_hfs_readback(dst_path: str, expected_src: str, readback_tmp: str) -> None:
    """Extract an injected HFSX file and verify its contents match the staged source byte-for-byte."""
    if os.path.exists(readback_tmp):
        os.remove(readback_tmp)
    subprocess.run(
        [HFSPLUS_BIN, WORK_HFS, "extract", dst_path, readback_tmp],
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    with open(readback_tmp, "rb") as fr, open(expected_src, "rb") as fs:
        assert fr.read() == fs.read(), f"RootFS readback mismatch: {dst_path}"


def inject_rootfs(staged):
    readback_tmp = os.path.join(STAGE_DIR, "_readback.tmp")
    injected = []

    def put_hfs(src: str, dst: str, mode: str, replace: bool = False) -> None:
        if replace:
            run([HFSPLUS_BIN, WORK_HFS, "rm", dst])
        run([HFSPLUS_BIN, WORK_HFS, "add", src, dst])
        run([HFSPLUS_BIN, WORK_HFS, "chmod", mode, dst])
        verify_hfs_readback(dst, src, readback_tmp)
        injected.append((dst, src))

    sb_target = "/System/Library/CoreServices/SpringBoard.app/M68AP.plist"
    put_hfs(staged["sb_plist"], sb_target, "644")

    cel_root = "/System/Library/PrivateFrameworks/Celestial.framework/M68"
    run([HFSPLUS_BIN, WORK_HFS, "mkdir", cel_root])
    for name, p in staged["celestial"]:
        put_hfs(p, f"{cel_root}/{name}", "644")

    avf_root = "/System/Library/Frameworks/AVFoundation.framework/M68"
    run([HFSPLUS_BIN, WORK_HFS, "mkdir", avf_root])
    for name, p in staged["avfoundation"]:
        put_hfs(p, f"{avf_root}/{name}", "644")

    for name, p in staged["launchdaemons"]:
        put_hfs(p, f"/System/Library/LaunchDaemons/{name}", "644", replace=True)

    lock_dst = "/usr/libexec/lockdownd"
    put_hfs(staged["lockdownd"], lock_dst, "755", replace=True)

    va_dst = "/Library/Audio/Plug-Ins/HAL/VirtualAudio.plugin/VirtualAudio"
    put_hfs(staged["virtualaudio"], va_dst, "755", replace=True)

    kb_dst = "/usr/libexec/keybagd"
    put_hfs(staged["keybagd"], kb_dst, "755", replace=True)

    ms_dst = "/usr/sbin/mediaserverd"
    put_hfs(staged["mediaserverd"], ms_dst, "755", replace=True)

    bt_root = "/private/etc/bluetool"
    run([HFSPLUS_BIN, WORK_HFS, "mkdir", bt_root])
    for name, p in staged["bluetool"]:
        put_hfs(p, f"{bt_root}/{name}", "644")

    kc_src = os.path.join(OUT_DIR, "kernelcache.m68ap.4.1.img3")
    assert os.path.isfile(kc_src), f"Missing {kc_src}"
    kc_dst = "/System/Library/Caches/com.apple.kernelcaches/kernelcache"
    put_hfs(kc_src, kc_dst, "644")

    if os.path.exists(readback_tmp):
        os.remove(readback_tmp)

    print("\n=== Verifying injected HFSX paths ===")
    assert "M68AP.plist" in hfs_ls(WORK_HFS, sb_target)
    cel_ls = hfs_ls(WORK_HFS, cel_root)
    for name, _ in staged["celestial"]:
        assert name in cel_ls, f"Missing {name} in {cel_root}"
    avf_ls = hfs_ls(WORK_HFS, avf_root)
    for name, _ in staged["avfoundation"]:
        assert name in avf_ls, f"Missing {name} in {avf_root}"
    for name, _ in staged["launchdaemons"]:
        assert name in hfs_ls(WORK_HFS, f"/System/Library/LaunchDaemons/{name}")
    assert "lockdownd" in hfs_ls(WORK_HFS, lock_dst)
    assert "VirtualAudio" in hfs_ls(WORK_HFS, va_dst)
    assert "keybagd" in hfs_ls(WORK_HFS, kb_dst)
    assert "mediaserverd" in hfs_ls(WORK_HFS, ms_dst)
    bt_ls = hfs_ls(WORK_HFS, bt_root)
    for name, _ in staged["bluetool"]:
        assert name in bt_ls, f"Missing {name} in {bt_root}"
    assert "kernelcache" in hfs_ls(WORK_HFS, kc_dst)
    print(f"All {len(injected)} injected HFSX files verified via ls and byte-for-byte readback!")


def build_ipsw_directory(
    homescreen_wallpaper: bool = False,
    multitasking: bool = False,
    battery_percentage: bool = False,
):
    if os.path.exists(OUT_IPSW_DIR):
        shutil.rmtree(OUT_IPSW_DIR)
    dfu_dir = os.path.join(OUT_IPSW_DIR, "Firmware", "dfu")
    flash_dir = os.path.join(OUT_IPSW_DIR, "Firmware", "all_flash", "all_flash.m68ap.production")
    os.makedirs(dfu_dir, exist_ok=True)
    os.makedirs(flash_dir, exist_ok=True)

    if os.path.exists(WORK_HFS):
        os.remove(WORK_HFS)
    run([DMG_BIN, "extract", ROOTFS_41_DMG, WORK_HFS])
    hfs_sz = os.path.getsize(WORK_HFS)
    print(f"[dmg] Extracted {WORK_HFS}: {hfs_sz} B ({hfs_sz / 1024 / 1024:.1f} MB)")
    assert hfs_sz > 500 * 1024 * 1024
    # Leave +32 MiB working room for the 4.1 kernelcache and injected files.
    run([HFSPLUS_BIN, WORK_HFS, "grow", str(hfs_sz + 32 * 1024 * 1024)])

    staged = stage_files(
        homescreen_wallpaper=homescreen_wallpaper,
        multitasking=multitasking,
        battery_percentage=battery_percentage,
    )
    inject_rootfs(staged)

    out_rootfs_dmg = os.path.join(OUT_IPSW_DIR, "018-7060-114.dmg")
    run([DMG_BIN, "build", WORK_HFS, out_rootfs_dmg])
    assert os.path.isfile(out_rootfs_dmg) and os.path.getsize(out_rootfs_dmg) > 100 * 1024 * 1024

    os.remove(WORK_HFS)
    print(f"[cleanup] Removed intermediate {WORK_HFS}")

    shutil.copy2(os.path.join(OUT_DIR, "ramdisk_4.1_restore.img3"), os.path.join(OUT_IPSW_DIR, "018-7079-079.dmg"))
    shutil.copy2(os.path.join(OUT_DIR, "kernelcache.m68ap.4.1.img3"), os.path.join(OUT_IPSW_DIR, "kernelcache.release.s5l8900x"))
    shutil.copy2(os.path.join(OUT_DIR, "iBSS.m68ap.pwned.dfu"), os.path.join(dfu_dir, "iBSS.m68ap.RELEASE.dfu"))
    shutil.copy2(os.path.join(OUT_DIR, "iBEC.m68ap.4.1.dfu"), os.path.join(dfu_dir, "iBEC.m68ap.RELEASE.dfu"))

    # Keep stock Apple-signed 3.1.3 LLB/iBoot in all_flash as defense-in-depth since
    # NOR flashing is strictly excluded via idevicerestore -x.
    with zipfile.ZipFile(IPSW_313) as z3:
        for fn in ("WTF.m68ap.RELEASE.dfu", "WTF.s5l8900xall.RELEASE.dfu"):
            open(os.path.join(dfu_dir, fn), "wb").write(z3.read(f"Firmware/dfu/{fn}"))
        prefix3 = "Firmware/all_flash/all_flash.m68ap.production/"
        for info in z3.infolist():
            if info.filename.startswith(prefix3) and not info.is_dir():
                rel = info.filename[len(prefix3) :]
                if rel == "DeviceTree.m68ap.img3":
                    continue
                open(os.path.join(flash_dir, rel), "wb").write(z3.read(info.filename))

    shutil.copy2(os.path.join(OUT_DIR, "DeviceTree.m68ap.4.1.img3"), os.path.join(flash_dir, "DeviceTree.m68ap.img3"))

    r3_pl = plistlib.load(open(os.path.join(ANALYSIS_DIR, "Restore_3.1.3.plist"), "rb"))
    r4_pl = dict(r3_pl)
    r4_pl["ProductVersion"] = "4.1"
    r4_pl["ProductBuildVersion"] = "8B117"
    r4_pl["ProductType"] = "iPhone1,1"
    r4_pl["SupportedProductTypes"] = ["iPhone1,1"]
    r4_pl["DeviceMap"] = [{"BDID": 0, "BoardConfig": "m68ap", "CPID": 35072, "Platform": "s5l8900x", "SCEP": 5}]
    r4_pl["SystemRestoreImages"] = {"User": "018-7060-114.dmg"}
    r4_pl["RestoreRamDisks"] = {"User": "018-7079-079.dmg", "Update": "018-7079-079.dmg"}
    r4_pl["RamDisksByPlatform"] = {"s5l8900x": {"User": "018-7079-079.dmg", "Update": "018-7079-079.dmg"}}
    r4_pl["RestoreKernelCaches"] = {"Release": "kernelcache.release.s5l8900x"}
    r4_pl["KernelCachesByPlatform"] = {"s5l8900x": {"Release": "kernelcache.release.s5l8900x"}}
    r4_pl["KernelCachesByTarget"] = {"m68": {"Release": "kernelcache.release.s5l8900x"}}
    r4_pl["MinimumSystemPartition"] = 800
    r4_pl["SystemPartitionPadding"] = {"4": 128, "8": 128, "16": 128}
    with open(os.path.join(OUT_IPSW_DIR, "Restore.plist"), "wb") as f:
        plistlib.dump(r4_pl, f, fmt=plistlib.FMT_XML)

    with zipfile.ZipFile(IPSW_41) as z4:
        bm4 = plistlib.loads(z4.read("BuildManifest.plist"))
    bi0 = next(
        bi for bi in bm4["BuildIdentities"] if bi.get("Info", {}).get("RestoreBehavior") == "Erase"
    )
    bi0["ApBoardID"] = "0x00"
    bi0["ApChipID"] = "0x8900"
    bi0["ApSecurityDomain"] = "0x01"
    bi0["Info"]["DeviceClass"] = "m68ap"
    bi0["Info"]["MinimumSystemPartition"] = 800
    manifest = bi0["Manifest"]
    for key, entry in list(manifest.items()):
        info = entry.get("Info", {})
        path = info.get("Path", "")
        if path == "kernelcache.release.n82":
            info["Path"] = "kernelcache.release.s5l8900x"
        elif "all_flash.n82ap.production/" in path:
            info["Path"] = path.replace("all_flash.n82ap.production/", "all_flash.m68ap.production/").replace("n82ap", "m68ap")
        elif "Firmware/dfu/" in path:
            info["Path"] = path.replace("n82ap", "m68ap")
        assert os.path.isfile(os.path.join(OUT_IPSW_DIR, info["Path"])), f"Missing manifest file for {key}: {info['Path']}"
        entry.pop("Digest", None)
        entry.pop("PartialDigest", None)

    bm_out = {
        "BuildIdentities": [bi0],
        "ManifestVersion": bm4.get("ManifestVersion", 0),
        "ProductBuildVersion": "8B117",
        "ProductVersion": "4.1",
        "SupportedProductTypeIDs": r3_pl["SupportedProductTypeIDs"],
        "SupportedProductTypes": ["iPhone1,1"],
    }
    with open(os.path.join(OUT_IPSW_DIR, "BuildManifest.plist"), "wb") as f:
        plistlib.dump(bm_out, f, fmt=plistlib.FMT_XML)

    bbfw = []
    for root, _, files in os.walk(OUT_IPSW_DIR):
        for fn in files:
            if fn.lower().endswith(".bbfw"):
                bbfw.append(os.path.join(root, fn))
    assert not bbfw, f"Forbidden baseband firmware found: {bbfw}"

    idevicerestore = os.path.join(TOOLS_DIR, "idevicerestore")
    if os.path.isfile(idevicerestore) and os.access(idevicerestore, os.X_OK):
        res = subprocess.run(
            [idevicerestore, "--ipsw-info", OUT_IPSW_DIR],
            capture_output=True,
            text=True,
            check=True,
        )
        info_out = res.stdout.strip()
        assert "Product Version: 4.1" in info_out and "Build: 8B117" in info_out, info_out
        assert "Supported Product Types: iPhone1,1" in info_out, info_out
        assert "ChipID: 8900" in info_out and "BoardID: 00" in info_out and "Model: m68ap" in info_out, info_out
        print("[idevicerestore --ipsw-info]")
        for line in info_out.splitlines():
            print(" ", line)

    print(
        f"\n[DONE] Custom IPSW directory ready: {OUT_IPSW_DIR} "
        f"(iPhone1,1 / M68AP, MinimumSystemPartition=800 MiB, zero .bbfw verified)"
    )


def main():
    parser = argparse.ArgumentParser(description="Build custom iOS 4.1 (8B117) RootFS and IPSW directory for iPhone 2G (M68AP).")
    parser.add_argument(
        "--homescreen-wallpaper",
        action="store_true",
        help="Enable homescreen-wallpaper capability in SpringBoard M68AP.plist (off by default like stock ARMv6 4.1).",
    )
    parser.add_argument(
        "--multitasking",
        action="store_true",
        help="Enable multitasking capability in SpringBoard M68AP.plist (off by default like stock ARMv6 4.1).",
    )
    parser.add_argument(
        "--battery-percentage",
        action="store_true",
        help="Enable gas-gauge-battery (Battery Percentage toggle) in SpringBoard M68AP.plist (off by default).",
    )
    args = parser.parse_args()
    build_ipsw_directory(
        homescreen_wallpaper=args.homescreen_wallpaper,
        multitasking=args.multitasking,
        battery_percentage=args.battery_percentage,
    )


if __name__ == "__main__":
    main()
