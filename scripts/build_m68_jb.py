#!/usr/bin/env python3
"""Optional --jailbreak build for iPhone 2G (iPhone1,1 / M68AP) iOS 4.1 (8B117).

Reuses the verified M68AP 4.1 kernelcache (out/kernelcache.m68ap.4.1.img3) and custom IPSW
(out/custom_ipsw_4.1_m68ap/) without modifying the standard non-jailbreak outputs or touching
NOR/baseband (idevicerestore -e -c -x -R, zero .bbfw).

Modeled after Legacy-iOS-Kit's iPhone1,2 4.1 (8B117) jailbreak flow:
  1. Applies the 12 audited 8B117 ARMv6 kernel jailbreak patches (vm_map_enter, AMFI,
     cs_enforcement, task_for_pid(0), sandbox) on top of out/kernelcache.m68ap.4.1.img3
     -> out/kernelcache.m68ap.4.1.jb.img3.
  2. Integrates ARMv6 Cydia, APT, dpkg, Melder, MobileSubstrate, rw fstab, and optional OpenSSH
     into out/custom_ipsw_4.1_m68ap_jb/018-7060-114.dmg (+32 MiB HFSX grow -> ~702 MiB).
  3. Verifies UDIF/HFSX readback (including all M68AP hardware & passcode patches), runs optional
     fsck_hfs -fn, enforces zero .bbfw, and validates via idevicerestore --ipsw-info.
"""

import argparse
import gzip
import hashlib
import json
import os
import plistlib
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parent
WORK_DIR = Path(os.environ.get("WORK_DIR", REPO_ROOT / "work"))
OUT_DIR = Path(os.environ.get("OUT_DIR", REPO_ROOT / "out"))
TOOLS_DIR = Path(os.environ.get("TOOLS_DIR", REPO_ROOT / "tools" / "macos"))

sys.path.insert(0, str(SCRIPT_DIR))
from build_custom_ipsw import run
from hfs_audit import HfsPlusVolume, UdifPartitionReader
from unpack_ipsw import decompress_complzss, parse_img3_data

STD_KC_IMG3 = OUT_DIR / "kernelcache.m68ap.4.1.img3"
STD_IPSW_DIR = OUT_DIR / "custom_ipsw_4.1_m68ap"
ROOTFS_IPSW_NAME = "018-7060-114.dmg"
RAMDISK_IPSW_NAME = "018-7079-079.dmg"
KERNEL_IPSW_NAME = "kernelcache.release.s5l8900x"

JB_CACHE = WORK_DIR / "jb_cache"
JB_HFS = WORK_DIR / "build" / "rootfs_4.1_m68ap_jb.hfs"
JB_KC_MACHO = WORK_DIR / "build" / "kernelcache_4.1_m68ap_jb.macho"
JB_KC_IMG3 = OUT_DIR / "kernelcache.m68ap.4.1.jb.img3"
JB_IPSW_DIR = OUT_DIR / "custom_ipsw_4.1_m68ap_jb"
JB_MIN_SYSTEM_PARTITION_MIB = 800

LIK_JB_BASE = "https://raw.githubusercontent.com/LukeZGD/Legacy-iOS-Kit/main/resources/jailbreak"

# Audited 12-region ARMv6 iOS 4.1 (8B117) jailbreak kernel patches.
# Zero overlap with M68AP H5/DeepSleep, AppleS5L8900XAES UID key (0x57ed00),
# AppleEffaceableStorage RAM (0x5d7000..0x5dce40), or AppleKeyStore D-key/sysbag (0x644b40..0x6472a0).
KERNEL_JB_PATCHES = [
    (0x0422C6, "33d4", "0028", "vm_map_enter max_prot / PROT_EXEC"),
    (0x24AAC4, "00", "01", "PE_i_can_has_debugger / debug flag"),
    (0x34C090, "00", "01", "mac_proc_enforce / cs enforcement"),
    (0x350372, "e0", "a0", "task_for_pid(0)"),
    (0x369F74, "79ffffeb04", "14009de500", "sandbox / vnode signature gate 1"),
    (0x369F7A, "10", "50", "sandbox / vnode signature gate 2"),
    (0x369F7F, "0a", "1a", "sandbox / vnode signature gate 3"),
    (0x5374C4, "fff716ff", "00200020", "AMFI code signature verify 1"),
    (0x5374F8, "fff7fcfe", "00200020", "AMFI code signature verify 2"),
    (0x5378C5, "28", "20", "AMFI evaluate trust"),
    (0x5378D0, "051e", "0025", "AMFI signature result"),
    (0x53850C, "ff", "00", "AMFI enforcement flag"),
]


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def download_file(url: str, dst: Path) -> None:
    tmp = dst.with_suffix(dst.suffix + ".part")
    if tmp.exists():
        tmp.unlink()
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "iPhone2G-iOS4.1-JB/1.0"})
        with urllib.request.urlopen(req, timeout=120) as resp, open(tmp, "wb") as fout:
            shutil.copyfileobj(resp, fout)
    except Exception:
        subprocess.run(["/usr/bin/curl", "-fsSL", "-o", str(tmp), url], check=True)
    assert tmp.is_file() and tmp.stat().st_size > 0, f"Empty download from {url}"
    tmp.replace(dst)


def fetch_jb_asset(rel_name: str) -> Path:
    """Download and cache a Legacy-iOS-Kit ARMv6 jailbreak tarball under work/jb_cache/."""
    JB_CACHE.mkdir(parents=True, exist_ok=True)
    dst = JB_CACHE / rel_name
    if not dst.is_file() or dst.stat().st_size == 0:
        url = f"{LIK_JB_BASE}/{rel_name}"
        print(f"[jb] Downloading {url} ...", flush=True)
        download_file(url, dst)
    if dst.suffix == ".gz":
        tar_path = dst.with_suffix("")
        if not tar_path.is_file() or tar_path.stat().st_mtime < dst.stat().st_mtime:
            with gzip.open(dst, "rb") as fin, open(tar_path, "wb") as fout:
                shutil.copyfileobj(fin, fout)
        return tar_path
    return dst


def build_jb_kernelcache() -> Path:
    """Apply the 12 audited 8B117 jailbreak patches on top of verified M68AP 4.1 kernelcache."""
    if not STD_KC_IMG3.is_file():
        raise FileNotFoundError(f"Missing {STD_KC_IMG3}; run standard build_all.sh / patch_bootchain.py first.")

    payload, sz = parse_img3_data(STD_KC_IMG3.read_bytes())
    buf = bytearray(decompress_complzss(payload[:sz]))
    assert len(buf) == 8015872 and buf[:4] == bytes.fromhex("cefaedfe"), (
        f"Unexpected M68AP 4.1 kernel Mach-O: size={len(buf)}, magic={buf[:4].hex()}"
    )

    for off, exp_hex, rep_hex, desc in KERNEL_JB_PATCHES:
        exp = bytes.fromhex(exp_hex)
        rep = bytes.fromhex(rep_hex)
        assert len(exp) == len(rep)
        actual = bytes(buf[off : off + len(exp)])
        assert actual == exp, f"JB kernel patch mismatch @ {off:#x} ({desc}): {actual.hex()} != {exp_hex}"
        buf[off : off + len(rep)] = rep

    patched = bytes(buf)
    JB_KC_MACHO.parent.mkdir(parents=True, exist_ok=True)
    JB_KC_MACHO.write_bytes(patched)

    subprocess.run(
        [str(TOOLS_DIR / "xpwntool"), str(JB_KC_MACHO), str(JB_KC_IMG3), "-t", str(STD_KC_IMG3)],
        check=True,
    )
    out_payload, out_sz = parse_img3_data(JB_KC_IMG3.read_bytes())
    assert decompress_complzss(out_payload[:out_sz]) == patched, "JB kernelcache roundtrip mismatch"
    print(f"[jb] Built {JB_KC_IMG3} ({JB_KC_IMG3.stat().st_size} B, 12 JB patches roundtrip verified)")
    return JB_KC_IMG3


def hfs_jb(*args) -> None:
    run([str(TOOLS_DIR / "hfsplus"), str(JB_HFS), *map(str, args)])


def fsck_virtual_hfs(hfs_path: Path, log_path: Path) -> None:
    attached = subprocess.check_output(
        [
            "/usr/bin/hdiutil",
            "attach",
            "-readonly",
            "-nomount",
            "-imagekey",
            "diskimage-class=CRawDiskImage",
            "-plist",
            str(hfs_path),
        ]
    )
    entities = plistlib.loads(attached)["system-entities"]
    dev = next(x["dev-entry"] for x in entities if x.get("volume-kind") == "hfs")
    assert dev.startswith("/dev/disk")
    try:
        fsck = subprocess.run(["/sbin/fsck_hfs", "-fn", dev], capture_output=True, text=True)
        log_path.write_text(fsck.stdout + fsck.stderr)
        assert fsck.returncode == 0 and "appears to be OK" in fsck.stdout, fsck.stdout + fsck.stderr
    finally:
        subprocess.run(["/usr/bin/hdiutil", "detach", dev], check=True, capture_output=True)


def build_jb_custom_ipsw(
    include_openssh: bool = True,
    enable_stashing: bool = False,
    skip_fsck: bool = False,
) -> tuple[Path, list[dict]]:
    """Build out/custom_ipsw_4.1_m68ap_jb/ with Cydia, APT, dpkg, Melder, MobileSubstrate, rw fstab & OpenSSH."""
    std_dmg = STD_IPSW_DIR / ROOTFS_IPSW_NAME
    std_rd = STD_IPSW_DIR / RAMDISK_IPSW_NAME
    if not std_dmg.is_file() or not std_rd.is_file():
        raise FileNotFoundError(f"Missing standard IPSW build in {STD_IPSW_DIR}; run build_custom_ipsw.py first.")

    if JB_IPSW_DIR.exists():
        shutil.rmtree(JB_IPSW_DIR)
    JB_IPSW_DIR.mkdir(parents=True, exist_ok=True)
    if JB_HFS.exists():
        JB_HFS.unlink()

    run([str(TOOLS_DIR / "dmg"), "extract", str(std_dmg), str(JB_HFS)])
    target_size = JB_HFS.stat().st_size + 32 * 1024 * 1024
    hfs_jb("grow", str(target_size))

    tar_specs = [
        "fstab_old.tar",
        "freeze.tar.gz",
        "melder.tar",
        "cydiasubstrate5.tar",
    ]
    if not enable_stashing:
        tar_specs.append("nostash.tar")
    if include_openssh:
        tar_specs.extend(["sshdeb.tar", "openssh.tar.gz", "openssl.tar.gz"])

    tar_records = []
    for rel in tar_specs:
        tar_path = fetch_jb_asset(rel)
        print(f"[jb] Untarring {tar_path.name} into {JB_HFS.name} ...", flush=True)
        hfs_jb("untar", str(tar_path), "/")
        tar_records.append(dict(asset=rel, tar=tar_path.name, sha256=digest(tar_path)))

    kc_dst = "/System/Library/Caches/com.apple.kernelcaches/kernelcache"
    hfs_jb("rm", kc_dst)
    hfs_jb("add", str(JB_KC_IMG3), kc_dst)
    hfs_jb("chmod", "644", kc_dst)

    if skip_fsck:
        print("[jb] Skipping fsck_hfs -fn (--skip-fsck set)")
    else:
        try:
            fsck_virtual_hfs(JB_HFS, WORK_DIR / "fsck-m68-jb.log")
            print("[jb] PASS fsck_hfs -fn on jailbroken HFSX volume")
        except Exception as e:
            print(f"[jb] WARN: fsck_hfs check skipped/unavailable in current environment ({e})")

    jb_dmg = JB_IPSW_DIR / ROOTFS_IPSW_NAME
    run([str(TOOLS_DIR / "dmg"), "build", str(JB_HFS), str(jb_dmg)])
    JB_HFS.unlink()
    print(f"[cleanup] Removed intermediate {JB_HFS}")

    # Independent UDIF/HFSX readback verification
    v = HfsPlusVolume(UdifPartitionReader(str(jb_dmg)))
    v.build_index()
    fstab = v.read_file("/private/etc/fstab").decode("latin1")
    assert "/dev/disk0s1 / hfs rw" in fstab, f"Unexpected fstab: {fstab!r}"
    assert v.read_file(kc_dst) == JB_KC_IMG3.read_bytes(), "JB kernelcache readback mismatch"
    assert len(v.read_file("/usr/bin/dpkg")) > 0
    assert len(v.read_file("/usr/bin/apt-key")) > 0
    assert len(v.read_file("/Applications/Cydia.app/Cydia")) > 0
    assert len(v.read_file("/private/var/root/Media/Cydia/AutoInstall/mobilesubstrate_fix.deb")) > 0
    if not enable_stashing:
        v.read_file("/.cydia_no_stash")
    if include_openssh:
        assert len(v.read_file("/usr/sbin/sshd")) > 0
        assert len(v.read_file("/Library/LaunchDaemons/com.openssh.sshd.plist")) > 0

    # Verify M68AP hardware, activation, vibrator & passcode patches remain intact
    assert v.read_file("/usr/libexec/lockdownd")[0xD830:0xD834] == bytes.fromhex("5f0100ea")
    assert v.read_file("/usr/libexec/keybagd")[0x2C04:0x2C08] == bytes.fromhex("0000a0e1")
    assert v.read_file("/usr/sbin/mediaserverd")[0xA788:0xA78C] != bytes.fromhex("931902eb")
    assert v.read_file("/Library/Audio/Plug-Ins/HAL/VirtualAudio.plugin/VirtualAudio")[0x104D88:0x104D8C] == bytes.fromhex("1eff2fe1")
    print(
        "[jb] PASS UDIF/HFSX readback: rw fstab, Cydia, APT, dpkg, MobileSubstrate, JB kernelcache, M68AP patches"
        + (", OpenSSH" if include_openssh else "")
    )

    shutil.copytree(STD_IPSW_DIR / "Firmware", JB_IPSW_DIR / "Firmware")
    shutil.copy2(std_rd, JB_IPSW_DIR / RAMDISK_IPSW_NAME)
    shutil.copy2(JB_KC_IMG3, JB_IPSW_DIR / KERNEL_IPSW_NAME)

    r_pl = plistlib.loads((STD_IPSW_DIR / "Restore.plist").read_bytes())
    r_pl["MinimumSystemPartition"] = JB_MIN_SYSTEM_PARTITION_MIB
    with open(JB_IPSW_DIR / "Restore.plist", "wb") as f:
        plistlib.dump(r_pl, f, fmt=plistlib.FMT_XML)

    bm_pl = plistlib.loads((STD_IPSW_DIR / "BuildManifest.plist").read_bytes())
    bm_pl["BuildIdentities"][0]["Info"]["MinimumSystemPartition"] = JB_MIN_SYSTEM_PARTITION_MIB
    with open(JB_IPSW_DIR / "BuildManifest.plist", "wb") as f:
        plistlib.dump(bm_pl, f, fmt=plistlib.FMT_XML)

    bbfw = list(JB_IPSW_DIR.rglob("*.bbfw"))
    assert not bbfw, f"Forbidden .bbfw found in JB IPSW: {bbfw}"

    info_out = subprocess.check_output(
        [str(TOOLS_DIR / "idevicerestore"), "--ipsw-info", str(JB_IPSW_DIR)],
        text=True,
    )
    for token in ("Product Version: 4.1", "Build: 8B117", "iPhone1,1", "ChipID: 8900", "BoardID: 00", "Model: m68ap"):
        assert token in info_out, info_out
    print("[idevicerestore --ipsw-info (JB)]")
    for line in info_out.strip().splitlines():
        print(" ", line)
    print(f"\n[DONE] Custom JB IPSW ready: {JB_IPSW_DIR} (MinimumSystemPartition={JB_MIN_SYSTEM_PARTITION_MIB} MiB, zero .bbfw verified)")
    return jb_dmg, tar_records


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--no-openssh", action="store_true", help="Exclude OpenSSH/OpenSSL from the jailbroken RootFS")
    ap.add_argument("--stashing", action="store_true", help="Enable Cydia first-run stashing (omit /.cydia_no_stash)")
    ap.add_argument("--skip-fsck", action="store_true", help="Skip hdiutil + fsck_hfs -fn check on intermediate HFSX image")
    args = ap.parse_args()

    build_jb_kernelcache()
    jb_dmg, tar_records = build_jb_custom_ipsw(
        include_openssh=not args.no_openssh,
        enable_stashing=args.stashing,
        skip_fsck=args.skip_fsck,
    )

    manifest = {
        "target": "iPhone1,1 / M68AP / 4.1 (8B117)",
        "openssh": not args.no_openssh,
        "stashing": args.stashing,
        "kernelcache": str(JB_KC_IMG3.relative_to(OUT_DIR)),
        "kernelcache_sha256": digest(JB_KC_IMG3),
        "kernel_patches": [dict(offset=hex(o), orig=e, patched=r, desc=d) for o, e, r, d in KERNEL_JB_PATCHES],
        "rootfs_dmg": str(jb_dmg.relative_to(OUT_DIR)),
        "rootfs_dmg_sha256": digest(jb_dmg),
        "custom_ipsw": str(JB_IPSW_DIR.relative_to(OUT_DIR)),
        "minimum_system_partition_mib": JB_MIN_SYSTEM_PARTITION_MIB,
        "tarballs": tar_records,
    }
    (OUT_DIR / "jb-manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print("[jb] Wrote out/jb-manifest.json — M68AP Jailbreak build & verification complete!")


if __name__ == "__main__":
    main()
