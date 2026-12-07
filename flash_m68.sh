#!/usr/bin/env bash
set -euo pipefail

# Interactive macOS Build, Flashing & Boot Kit for iPhone 2G (iPhone1,1 / M68AP / S5L8900)
# Modeled after Legacy-iOS-Kit: suspends macOS Finder device agents immediately on launch and
# automatically resumes them on exit so Finder never hijacks WTF (0x1222) or Restore (0x1290).
# Baseband is NEVER modified (zero .bbfw); NOR stays untouched by default (tethered -x) unless
# you explicitly confirm the optional Untethered Cold Boot install.
#
# Usage:
#   ./flash_m68.sh                 # Launch interactive CLI kit (Finder shielded until exit)
#   ./flash_m68.sh --jailbreak     # Pre-select optional Jailbreak + Cydia + OpenSSH IPSW/kernel
#   ./flash_m68.sh --untethered    # Pre-select optional Untethered NOR Cold Boot install (asks confirm)
#   ./flash_m68.sh --no-verbose-boot # Disable verbose boot (-v) to show stock Apple logo
#   ./flash_m68.sh --no-finder     # Keep Finder device agents paused even after exiting
#   ./flash_m68.sh --resume-finder # Resume Finder device agents immediately and exit
#   ./flash_m68.sh --dry-run       # Offline check of scripts/artifacts without pausing Finder or touching USB

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SCRIPT_DIR="${REPO_ROOT}/scripts"
OUT_DIR="${OUT_DIR:-${REPO_ROOT}/out}"
WORK_DIR="${WORK_DIR:-${REPO_ROOT}/work}"
TOOLS_DIR="${TOOLS_DIR:-${REPO_ROOT}/tools/macos}"
IPSW_DIR="${IPSW_DIR:-${REPO_ROOT}/ipsw}"

TETHERED_SH="${SCRIPT_DIR}/tethered_boot.sh"
FLASH_SH="${SCRIPT_DIR}/flash_4.1_rootfs.sh"
UNTETHER_RAM_SH="${SCRIPT_DIR}/test_untethered_ram.sh"
BUILD_SH="${REPO_ROOT}/build_all.sh"
IRECOVERY="${TOOLS_DIR}/irecovery"
IDEVICERESTORE="${TOOLS_DIR}/idevicerestore"
IDEVICEINFO="${TOOLS_DIR}/ideviceinfo"
IDEVICESYSLOG="${TOOLS_DIR}/idevicesyslog"

STOCK_313_IPSW="${IPSW_DIR}/iPhone1,1_3.1.3_7E18_Restore.ipsw"
STOCK_41_N82_IPSW="${IPSW_DIR}/iPhone1,2_4.1_8B117_Restore.ipsw"

URL_41_N82="http://appldnld.apple.com/iPhone4/061-7932.20100908.3fgt5/iPhone1,2_4.1_8B117_Restore.ipsw"
SHA256_313_M68="ae27cb853cb57ba679f576400bee71ffe689ccd55763383ec8b9c6f422874e4e"
SHA256_41_N82="c3b82ba016c633bfe3b52b6758e3c208135c32bbd33c54790c84d37d21dee3e9"

CUSTOM_IPSW="${OUT_DIR}/custom_ipsw_4.1_m68ap"
JB_CUSTOM_IPSW="${OUT_DIR}/custom_ipsw_4.1_m68ap_jb"
NOR_IPSW_STD="${OUT_DIR}/untethered_m68ap/custom_ipsw_4.1_m68ap_nor_staging"
NOR_IPSW_JB="${OUT_DIR}/untethered_m68ap/custom_ipsw_4.1_m68ap_jb_nor_staging"
NOR_KC="${OUT_DIR}/untethered_m68ap/kernelcache.m68ap.4.1.norflash.img3"
JB_KC="${OUT_DIR}/kernelcache.m68ap.4.1.jb.img3"
WTF_PWNED="${OUT_DIR}/WTF.s5l8900xall.pwned.dfu"

USE_JB=0
USE_UNTETHER=0
NO_VERBOSE_BOOT=0
NO_FINDER_RESUME=0
RESUME_ONLY=0
DRY_RUN=0
FINDER_SHIELD_ACTIVE=0
SAVED_ECID=""

if [[ -t 1 ]]; then
  C_BOLD=$'\033[1m'
  C_RED=$'\033[31m'
  C_GREEN=$'\033[32m'
  C_YELLOW=$'\033[33m'
  C_CYAN=$'\033[36m'
  C_DIM=$'\033[2m'
  C_RESET=$'\033[0m'
else
  C_BOLD="" C_RED="" C_GREEN="" C_YELLOW="" C_CYAN="" C_DIM="" C_RESET=""
fi

usage() {
  cat <<EOF
Usage: $0 [--jailbreak] [--untethered] [--no-verbose-boot] [--no-finder | --resume-finder | --dry-run | -h]

Interactive CLI kit for building and flashing iOS 4.1 (8B117) on iPhone 2G
(iPhone1,1 / M68AP / S5L8900). Baseband is NEVER modified (zero .bbfw); default
mode keeps NOR untouched (-x, tethered boot), with optional --jailbreak and
--untethered cold boot support.

Suspends macOS Finder device agents (AMPDevicesAgent, AMPDeviceDiscoveryAgent,
MobileDeviceUpdater) immediately on start and automatically resumes them on exit.

Options:
  --jailbreak, --jb Pre-select optional Jailbreak + Cydia + OpenSSH IPSW and kernelcache
  --untethered      Pre-select optional Untethered NOR Cold Boot install (asks confirm)
  --no-verbose-boot Disable verbose boot (-v) so the device boots with the stock Apple logo
  --no-finder      Keep Finder device agents paused even after exiting this kit
  --resume-finder  Resume Finder device agents immediately and exit
  --dry-run        Verify all required scripts & M68AP artifacts offline (no USB/Finder changes)
  -h, --help       Show this help
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --jailbreak|--jb) USE_JB=1; shift ;;
    --untethered)     USE_UNTETHER=1; shift ;;
    --no-verbose-boot) NO_VERBOSE_BOOT=1; shift ;;
    --no-finder)     NO_FINDER_RESUME=1; shift ;;
    --resume-finder) RESUME_ONLY=1; shift ;;
    --dry-run)       DRY_RUN=1; shift ;;
    -h|--help)       usage; exit 0 ;;
    *) echo "Unknown option: $1" >&2; usage >&2; exit 1 ;;
  esac
done

pause_finder_shield() {
  killall -STOP AMPDevicesAgent AMPDeviceDiscoveryAgent MobileDeviceUpdater 2>/dev/null || true
  FINDER_SHIELD_ACTIVE=1
}

resume_finder_shield() {
  killall -CONT AMPDevicesAgent AMPDeviceDiscoveryAgent MobileDeviceUpdater 2>/dev/null || true
  FINDER_SHIELD_ACTIVE=0
}

if [[ "$RESUME_ONLY" -eq 1 ]]; then
  resume_finder_shield
  echo "${C_GREEN}[OK] Resumed macOS Finder device agents (AMPDevicesAgent / AMPDeviceDiscoveryAgent / MobileDeviceUpdater).${C_RESET}"
  exit 0
fi

for req in "$TETHERED_SH" "$FLASH_SH" "$BUILD_SH" "$IRECOVERY" "$IDEVICERESTORE"; do
  if [[ ! -x "$req" ]]; then
    echo "Error: missing or non-executable tool/script: $req" >&2
    exit 1
  fi
done

if [[ "$DRY_RUN" -eq 1 ]]; then
  echo "=== flash_m68.sh Dry-Run Check (iPhone 2G / iPhone1,1 / M68AP) ==="
  for artifact in \
    "$WTF_PWNED" \
    "${OUT_DIR}/iBSS.m68ap.pwned.dfu" \
    "${OUT_DIR}/iBEC.m68ap.4.1.dfu" \
    "${OUT_DIR}/DeviceTree.m68ap.4.1.img3" \
    "${OUT_DIR}/ramdisk_4.1_restore.img3" \
    "${OUT_DIR}/kernelcache.m68ap.4.1.img3" \
    "${CUSTOM_IPSW}/Restore.plist" \
    "${CUSTOM_IPSW}/BuildManifest.plist"; do
    if [[ ! -f "$artifact" ]]; then
      echo "Missing required artifact: $artifact" >&2
      exit 1
    fi
  done
  "$TETHERED_SH" --pwn --dry-run >/dev/null
  "$TETHERED_SH" --ramdisk --dry-run >/dev/null
  "$TETHERED_SH" --dry-run >/dev/null
  "$FLASH_SH" --ecid 0x00000123456789ab --dry-run >/dev/null
  echo "[OK] Interactive kit scripts, Pwnage 2.0 WTF, custom IPSW, and dry-run subcommands verified."
  echo "(Dry-run did not pause Finder or touch USB.)"
  exit 0
fi

# Pause Finder device agents IMMEDIATELY on launch and always resume on exit/interrupt
cleanup_on_exit() {
  echo ""
  if [[ "$NO_FINDER_RESUME" -eq 1 ]]; then
    echo "${C_YELLOW}[INFO] --no-finder was set; Finder device agents remain paused.${C_RESET}"
    echo "       Run './flash_m68.sh --resume-finder' later to restore them."
  elif [[ "$FINDER_SHIELD_ACTIVE" -eq 1 ]]; then
    resume_finder_shield
    echo "${C_GREEN}[OK] Resumed macOS Finder device agents.${C_RESET}"
  fi
}
trap cleanup_on_exit EXIT
trap 'exit 130' INT TERM HUP

export KEEP_FINDER_PAUSED=1
pause_finder_shield

press_enter() {
  echo ""
  read -r -p "${C_DIM}Press Enter to continue...${C_RESET}" _ || true
}

STATUS_SUMMARY="No iPhone 2G detected"
STATUS_MODE="NONE"
OTHER_IOS_WARN=""

refresh_device_status() {
  pause_finder_shield
  STATUS_SUMMARY="No iPhone 2G detected"
  STATUS_MODE="NONE"
  OTHER_IOS_WARN=""

  local m q srtg cpid model bdid ecid ioreg_out
  m="$("$IRECOVERY" -m 2>/dev/null || true)"
  if [[ -n "$m" ]]; then
    q="$("$IRECOVERY" -q 2>/dev/null || true)"
    srtg="$(printf '%s\n' "$q" | awk '/^SRTG:/ {print $2; exit}')"
    cpid="$(printf '%s\n' "$q" | awk '/^CPID:/ {print $2; exit}')"
    model="$(printf '%s\n' "$q" | awk '/^MODEL:/ {print $2; exit}')"
    bdid="$(printf '%s\n' "$q" | awk '/^BDID:/ {print $2; exit}')"
    ecid="$(printf '%s\n' "$q" | awk '/^ECID:/ {print $2; exit}')"

    if [[ "$m" == *"WTF"* ]]; then
      STATUS_MODE="WTF"
      STATUS_SUMMARY="${C_YELLOW}WTF Mode (0x1222) — Ready for Pwnage 2.0${C_RESET}"
    elif [[ "$m" == *"DFU"* ]]; then
      if [[ "$cpid" == "0x8900" && ( "$model" == "m68ap" || "$bdid" == "0x00" || "$bdid" == "0x0" ) ]]; then
        [[ -n "$ecid" ]] && SAVED_ECID="$ecid"
        if [[ "$srtg" == "iBoot-636.66.3x" ]]; then
          STATUS_MODE="PWNED_DFU"
          STATUS_SUMMARY="${C_GREEN}iPhone 2G (m68ap) Pwned DFU (Pwnage 2.0, SRTG=${srtg})${C_RESET}"
        else
          STATUS_MODE="NORMAL_DFU"
          STATUS_SUMMARY="${C_YELLOW}iPhone 2G (m68ap) Normal DFU (SRTG=${srtg:-unknown}; re-enter WTF)${C_RESET}"
        fi
      else
        STATUS_MODE="OTHER_DFU"
        STATUS_SUMMARY="${C_RED}Other DFU device (CPID=${cpid:-?} MODEL=${model:-?} BDID=${bdid:-?})${C_RESET}"
      fi
    elif [[ "$m" == *"Recovery"* ]]; then
      if [[ "$cpid" == "0x8900" && ( "$model" == "m68ap" || "$bdid" == "0x00" || "$bdid" == "0x0" ) ]]; then
        [[ -n "$ecid" ]] && SAVED_ECID="$ecid"
        STATUS_MODE="RECOVERY"
        STATUS_SUMMARY="${C_CYAN}iPhone 2G (m68ap) Recovery Mode (0x1281)${C_RESET}"
      else
        STATUS_MODE="OTHER_RECOVERY"
        STATUS_SUMMARY="${C_RED}Other Recovery device (CPID=${cpid:-?} MODEL=${model:-?})${C_RESET}"
      fi
    fi
  fi

  ioreg_out="$(/usr/sbin/ioreg -p IOUSB -l -w 0 2>/dev/null || true)"
  if [[ "$STATUS_MODE" == "NONE" ]] && printf '%s\n' "$ioreg_out" | grep -q '"idProduct" = 4752'; then
    STATUS_MODE="M68_RESTORE_OR_NORMAL"
    STATUS_SUMMARY="${C_GREEN}iPhone 2G Restore/Normal Mode (VID=0x05ac PID=0x1290)${C_RESET}"
  fi
  if printf '%s\n' "$ioreg_out" | grep -qE '"idProduct" = (4753|4754|4755|4756|4757|4758|4759|4760|4761|4762|4763|4764|4765|4766|4767|4768|4769|4770|4771|4772|4773|4774|4775|4776)'; then
    OTHER_IOS_WARN="${C_YELLOW}[Note] Another iPhone/iPad/iPod is attached; unplugging other iOS devices during flashing is recommended.${C_RESET}"
  fi
}

firmware_badge() {
  local label="$1" path="$2"
  if [[ -f "$path" ]]; then
    printf "%s %s[OK]%s" "$label" "$C_GREEN" "$C_RESET"
  else
    printf "%s %s[Not Built]%s" "$label" "$C_DIM" "$C_RESET"
  fi
}

print_banner() {
  refresh_device_status
  echo ""
  echo "${C_BOLD}${C_CYAN}======================================================================${C_RESET}"
  echo "${C_BOLD}    iPhone 2G (iPhone1,1 / M68AP / S5L8900) — iOS 4.1 (8B117) Kit${C_RESET}"
  echo "${C_BOLD}${C_CYAN}======================================================================${C_RESET}"
  echo "  Finder Shield : ${C_GREEN}ACTIVE${C_RESET} (Finder device agents paused until exit)"
  echo "  Device Status : ${STATUS_SUMMARY}"
  echo "  Captured ECID : ${SAVED_ECID:-${C_DIM}(auto-captured in Pwned DFU)${C_RESET}}"
  echo "  Built Firmware: $(firmware_badge "Custom 4.1 IPSW" "${CUSTOM_IPSW}/BuildManifest.plist") | $(firmware_badge "Pwnage 2.0 WTF" "${WTF_PWNED}")"
  if [[ -n "$OTHER_IOS_WARN" ]]; then
    echo "  ${OTHER_IOS_WARN}"
  fi
  echo "${C_CYAN}----------------------------------------------------------------------${C_RESET}"
}

download_ipsw() {
  local name="$1" url="$2" expected_sha256="$3" dest="${IPSW_DIR}/${1}"
  mkdir -p "$IPSW_DIR"
  if [[ -f "$dest" ]]; then
    echo "${C_GREEN}[OK] Found ${name}${C_RESET}"
    return 0
  fi
  echo "${C_CYAN}Downloading ${name} from Apple CDN...${C_RESET}"
  local tmp="${dest}.part"
  rm -f "$tmp"
  if ! curl -fL --retry 3 --retry-delay 2 --progress-bar -o "$tmp" "$url"; then
    rm -f "$tmp"
    echo "${C_RED}[FAIL] Failed to download ${name}.${C_RESET}"
    return 1
  fi
  local got_sha256
  got_sha256="$(shasum -a 256 "$tmp" | awk '{print $1}')"
  if [[ "$got_sha256" != "$expected_sha256" ]]; then
    rm -f "$tmp"
    echo "${C_RED}[FAIL] SHA-256 mismatch for ${name}: got ${got_sha256}, expected ${expected_sha256}.${C_RESET}"
    return 1
  fi
  mv "$tmp" "$dest"
  echo "${C_GREEN}[OK] Verified and saved ${dest}${C_RESET}"
}

prompt_local_ipsw() {
  local name="$1" dest="$2" expected_sha256="$3"
  while [[ ! -f "$dest" ]]; do
    echo ""
    echo "${C_YELLOW}[Action Required] Missing ${name}:${C_RESET}"
    echo "  Expected path: ${dest}"
    echo "  Copy '${name}' into ${IPSW_DIR}/, OR drag-and-drop the file here:"
    read -r -p "Drag IPSW path here (or press Enter after copying, or 'q' to cancel): " user_path || true
    if [[ "$user_path" == "q" || "$user_path" == "Q" ]]; then
      return 1
    fi
    if [[ -n "$user_path" ]]; then
      user_path="${user_path#"${user_path%%[![:space:]]*}"}"
      user_path="${user_path%"${user_path##*[![:space:]]}"}"
      user_path="${user_path#\'}" ; user_path="${user_path%\'}"
      user_path="${user_path#\"}" ; user_path="${user_path%\"}"
      user_path="${user_path//\\ / }"
      if [[ -f "$user_path" ]]; then
        cp "$user_path" "$dest"
      else
        echo "${C_RED}[WARN] File not found: ${user_path}${C_RESET}"
        continue
      fi
    fi
    if [[ -f "$dest" ]]; then
      local got_sha256
      got_sha256="$(shasum -a 256 "$dest" | awk '{print $1}')"
      if [[ "$got_sha256" != "$expected_sha256" ]]; then
        echo "${C_RED}[FAIL] SHA-256 mismatch (${got_sha256} != ${expected_sha256}); removing invalid file.${C_RESET}"
        rm -f "$dest"
      else
        echo "${C_GREEN}[OK] Verified ${name}${C_RESET}"
      fi
    fi
  done
  echo "${C_GREEN}[OK] Found ${name}${C_RESET}"
  return 0
}

ensure_stock_ipsws() {
  mkdir -p "$IPSW_DIR"
  echo ""
  echo "${C_BOLD}--- Stock IPSW Check (${IPSW_DIR}) ---${C_RESET}"

  if [[ ! -f "$STOCK_41_N82_IPSW" ]]; then
    echo "Missing Apple iOS 4.1 IPSW: iPhone1,2_4.1_8B117_Restore.ipsw (auto-downloadable from Apple CDN)"
    read -r -p "Auto-download iPhone1,2_4.1_8B117_Restore.ipsw from Apple CDN now? [Y/n]: " dl_ans || true
    if [[ ! "$dl_ans" =~ ^[Nn]$ ]]; then
      download_ipsw "iPhone1,2_4.1_8B117_Restore.ipsw" "$URL_41_N82" "$SHA256_41_N82" || return 1
    else
      echo "${C_YELLOW}Please place iPhone1,2_4.1_8B117_Restore.ipsw into ${IPSW_DIR}/ and retry.${C_RESET}"
      return 1
    fi
  else
    echo "${C_GREEN}[OK] Found iPhone1,2_4.1_8B117_Restore.ipsw${C_RESET}"
  fi

  prompt_local_ipsw "iPhone1,1_3.1.3_7E18_Restore.ipsw" "$STOCK_313_IPSW" "$SHA256_313_M68" || return 1
  return 0
}

wizard_build_firmware() {
  echo ""
  echo "${C_BOLD}${C_CYAN}=== [1] Build Custom iOS 4.1 (8B117) Firmware for iPhone 2G ===${C_RESET}"
  if ! ensure_stock_ipsws; then
    echo "${C_YELLOW}Build canceled (missing required stock IPSWs).${C_RESET}"
    press_enter
    return 0
  fi

  echo ""
  local build_args=()
  read -r -p "Enable Home Screen Wallpaper in M68AP.plist (off by default like stock ARMv6 4.1)? [y/N]: " wp_ans || true
  if [[ "$wp_ans" =~ ^[Yy]$ ]]; then
    build_args+=(--homescreen-wallpaper)
  fi
  read -r -p "Enable Multitasking in M68AP.plist (off by default like stock ARMv6 4.1)? [y/N]: " mt_ans || true
  if [[ "$mt_ans" =~ ^[Yy]$ ]]; then
    build_args+=(--multitasking)
  fi
  read -r -p "Enable Battery Percentage toggle (gas-gauge-battery) in M68AP.plist? [y/N]: " bp_ans || true
  if [[ "$bp_ans" =~ ^[Yy]$ ]]; then
    build_args+=(--battery-percentage)
  fi
  read -r -p "Also build optional Jailbreak + Cydia + OpenSSH IPSW? [y/N]: " jb_ans || true
  if [[ "$jb_ans" =~ ^[Yy]$ ]]; then
    build_args+=(--jailbreak)
    read -r -p "Exclude OpenSSH (keep Cydia/APT/Substrate only)? [y/N]: " nossh_ans || true
    if [[ "$nossh_ans" =~ ^[Yy]$ ]]; then
      build_args+=(--no-openssh)
    fi
  fi
  read -r -p "Also build Untethered NOR candidates (out/untethered_m68ap/, never auto-flashed)? [y/N]: " ut_ans || true
  if [[ "$ut_ans" =~ ^[Yy]$ ]]; then
    build_args+=(--untethered)
  fi
  if [[ "$NO_VERBOSE_BOOT" -eq 1 ]]; then
    build_args+=(--no-verbose-boot)
  else
    read -r -p "Enable Verbose Boot (scrolling kernel logs instead of stock Apple logo)? [Y/n]: " vb_ans || true
    if [[ "$vb_ans" =~ ^[Nn]$ ]]; then
      build_args+=(--no-verbose-boot)
      NO_VERBOSE_BOOT=1
    fi
  fi

  echo "${C_GREEN}-> Building iOS 4.1 (${build_args[*]:-standard})...${C_RESET}"
  echo ""

  set +e
  "$BUILD_SH" ${build_args[@]+"${build_args[@]}"}
  local rc=$?
  set -e
  pause_finder_shield

  if [[ "$rc" -eq 0 ]]; then
    echo ""
    echo "${C_GREEN}${C_BOLD}[OK] Firmware build & offline verification complete!${C_RESET}"
    echo "     Select [2] from the main menu to flash your iPhone 2G."
  else
    echo ""
    echo "${C_RED}[FAIL] Build failed with exit code ${rc}. Check logs/output above.${C_RESET}"
  fi
  press_enter
}

prompt_ecid() {
  if [[ -n "$SAVED_ECID" ]]; then
    echo "Auto-captured ECID: ${C_GREEN}${SAVED_ECID}${C_RESET}"
    read -r -p "Press Enter to use this ECID, type another ECID, or enter 'none' to omit -i: " input_ecid || true
    if [[ -z "$input_ecid" ]]; then
      return 0
    elif [[ "$input_ecid" == "none" ]]; then
      SAVED_ECID=""
      return 0
    else
      SAVED_ECID="$input_ecid"
      return 0
    fi
  else
    read -r -p "Enter iPhone 2G ECID (e.g. 0x00000123456789ab, or press Enter for --no-ecid): " input_ecid || true
    SAVED_ECID="$input_ecid"
  fi
}

run_pwn_step() {
  pause_finder_shield
  set +e
  "$TETHERED_SH" --pwn
  local rc=$?
  set -e
  pause_finder_shield
  refresh_device_status
  return "$rc"
}

run_ramdisk_step() {
  local extra_args=("--ramdisk")
  if [[ "$#" -gt 0 ]]; then
    extra_args=("$@" "--ramdisk")
  fi

  pause_finder_shield
  set +e
  "$TETHERED_SH" ${extra_args[@]+"${extra_args[@]}"}
  local rc=$?
  set -e
  pause_finder_shield
  if [[ "$rc" -ne 0 ]]; then
    return "$rc"
  fi

  while true; do
    local ioreg_out
    ioreg_out="$(/usr/sbin/ioreg -p IOUSB -l -w 0 2>/dev/null || true)"
    if printf '%s\n' "$ioreg_out" | grep -q '"idProduct" = 4752'; then
      echo "${C_GREEN}[OK] Confirmed iPhone 2G Restore Mode (VID=0x05ac PID=0x1290)!${C_RESET}"
      return 0
    fi
    echo ""
    echo "${C_YELLOW}[Hint] PID=0x1290 not detected yet. Keep the Ramdisk running and unplug/re-plug the 30-pin cable ONCE.${C_RESET}"
    read -r -p "Press Enter to re-check USB, or 'q' to abort: " ans || true
    if [[ "$ans" == "q" || "$ans" == "Q" ]]; then
      return 1
    fi
    "$TETHERED_SH" --usb-check || true
  done
}

select_jb_variant_if_needed() {
  local need_kind="${1:-both}" # ipsw | kc | both
  if [[ "$USE_JB" -eq 1 ]]; then
    return 0
  fi
  local has_jb=0
  if [[ "$need_kind" == "ipsw" && -f "${JB_CUSTOM_IPSW}/BuildManifest.plist" ]]; then
    has_jb=1
  elif [[ "$need_kind" == "kc" && -f "${JB_KC}" ]]; then
    has_jb=1
  elif [[ "$need_kind" == "both" && -f "${JB_CUSTOM_IPSW}/BuildManifest.plist" && -f "${JB_KC}" ]]; then
    has_jb=1
  fi
  if [[ "$has_jb" -eq 1 ]]; then
    echo ""
    echo "${C_BOLD}Select firmware variant:${C_RESET}"
    echo "  [1] Standard iOS 4.1 M68AP (non-jailbroken)"
    echo "  [2] Jailbroken iOS 4.1 M68AP (Cydia + APT + MobileSubstrate + OpenSSH)"
    read -r -p "Choose [1-2, default 1]: " vch || true
    if [[ "$vch" == "2" ]]; then
      USE_JB=1
      echo "${C_CYAN}[Selected] Jailbreak + Cydia + OpenSSH variant.${C_RESET}"
    else
      echo "${C_CYAN}[Selected] Standard non-jailbroken variant.${C_RESET}"
    fi
  fi
}

run_nand_boot_step() {
  refresh_device_status
  if [[ "$STATUS_MODE" != "PWNED_DFU" && "$STATUS_MODE" != "RECOVERY" && "$STATUS_MODE" != "WTF" ]]; then
    echo "${C_YELLOW}Please put your iPhone 2G into WTF/DFU Mode (hold Power + Home for 10s, release Power, keep holding Home for 10s).${C_RESET}"
    read -r -p "Press Enter once in WTF/DFU Mode (or 'q' to cancel): " ans || true
    if [[ "$ans" == "q" || "$ans" == "Q" ]]; then
      return 1
    fi
    refresh_device_status
  fi

  if [[ "$STATUS_MODE" == "WTF" ]]; then
    echo "${C_CYAN}[Auto] Detected WTF Mode (0x1222); running Pwnage 2.0 first...${C_RESET}"
    if ! run_pwn_step; then
      echo "${C_RED}[FAIL] Pwnage 2.0 failed; please re-enter WTF/DFU and try again.${C_RESET}"
      return 1
    fi
  fi

  local bargs=()
  if [[ "$USE_JB" -eq 1 ]]; then
    if [[ ! -f "$JB_KC" ]]; then
      echo "${C_RED}[FAIL] Missing jailbroken kernelcache: $JB_KC (build with ./build_all.sh --jailbreak first).${C_RESET}"
      return 1
    fi
    bargs+=(--jailbreak)
  fi
  if [[ "$NO_VERBOSE_BOOT" -eq 1 ]]; then
    bargs+=(--no-verbose-boot)
  fi

  pause_finder_shield
  set +e
  "$TETHERED_SH" ${bargs[@]+"${bargs[@]}"}
  local rc=$?
  set -e
  pause_finder_shield
  return "$rc"
}

run_flash_with_usb_retry() {
  local want_untether="${1:-0}"
  prompt_ecid
  while true; do
    pause_finder_shield
    echo ""
    echo "${C_BOLD}Select USB transport mode for idevicerestore:${C_RESET}"
    echo "  [1] System /var/run/usbmuxd (recommended)"
    echo "  [2] idevicerestore --exclusive-usb (may prompt for sudo)"
    echo "  [3] Temporarily stop system usbmuxd/deviceinterfaced & use bundled private usbmuxd (sudo; auto-restored)"
    echo "  [0] Cancel"
    read -r -p "Choose [1-3/0, default 1]: " usb_choice || true
    usb_choice="${usb_choice:-1}"

    local fargs=()
    if [[ "$want_untether" -eq 1 ]]; then
      fargs+=(--write-nor-untethered --confirm-nor-write)
    fi
    if [[ "$USE_JB" -eq 1 ]]; then
      if [[ ! -f "${JB_CUSTOM_IPSW}/BuildManifest.plist" ]]; then
        echo "${C_RED}[FAIL] Missing jailbroken IPSW: ${JB_CUSTOM_IPSW} (build with ./build_all.sh --jailbreak first).${C_RESET}"
        return 1
      fi
      fargs+=(--jailbreak)
    fi
    if [[ -n "$SAVED_ECID" ]]; then
      fargs+=(--ecid "$SAVED_ECID")
    else
      fargs+=(--no-ecid)
    fi

    case "$usb_choice" in
      1) ;;
      2) fargs+=(--exclusive-usb) ;;
      3) fargs+=(--stop-system-usbmuxd) ;;
      0) return 1 ;;
      *) echo "Invalid option."; continue ;;
    esac

    set +e
    "$FLASH_SH" ${fargs[@]+"${fargs[@]}"}
    local rc=$?
    set -e
    pause_finder_shield

    if [[ "$rc" -eq 0 ]]; then
      return 0
    fi

    echo ""
    echo "${C_RED}[WARN] idevicerestore exited with code ${rc}.${C_RESET}"
    read -r -p "Retry with another USB transport mode? [Y/n]: " retry_ans || true
    if [[ "$retry_ans" =~ ^[Nn]$ ]]; then
      return "$rc"
    fi
  done
}

wizard_flash_ios41() {
  echo ""
  echo "${C_BOLD}${C_CYAN}=== [2] Flash Custom iOS 4.1 (8B117) to iPhone 2G ===${C_RESET}"

  if [[ ! -f "${CUSTOM_IPSW}/BuildManifest.plist" && ! -f "${JB_CUSTOM_IPSW}/BuildManifest.plist" ]]; then
    echo "${C_YELLOW}[WARN] No built custom iOS 4.1 firmware found under ${CUSTOM_IPSW}.${C_RESET}"
    echo "       Run option [1] Build Custom iOS 4.1 Firmware first."
    press_enter
    return 0
  fi

  local saved_use_jb="$USE_JB"
  select_jb_variant_if_needed both

  local want_untether="$USE_UNTETHER"
  if [[ "$want_untether" -eq 0 ]]; then
    echo ""
    read -r -p "Install Untethered Cold Boot (writes verified LLB + GPT iBoot + DeviceTree to NOR; baseband untouched)? [y/N]: " ut_ch || true
    if [[ "$ut_ch" =~ ^[Yy]$ ]]; then
      want_untether=1
    fi
  fi

  local target_nor_dir="$NOR_IPSW_STD"
  [[ "$USE_JB" -eq 1 ]] && target_nor_dir="$NOR_IPSW_JB"

  echo ""
  if [[ "$want_untether" -eq 1 ]]; then
    if [[ ! -f "${target_nor_dir}/BuildManifest.plist" ]]; then
      echo "${C_YELLOW}[INFO] Untethered NOR staging IPSW not built yet; generating it now...${C_RESET}"
      local ut_py_args=()
      [[ "$NO_VERBOSE_BOOT" -eq 1 ]] && ut_py_args+=(--no-verbose-boot)
      python3 "${SCRIPT_DIR}/build_m68_untethered.py" ${ut_py_args[@]+"${ut_py_args[@]}"} || { USE_JB="$saved_use_jb"; press_enter; return 1; }
    fi
    echo "${C_YELLOW}${C_BOLD}[Untethered NOR Notice]${C_RESET}"
    echo "  * Writes verified 3.1.3 LLB + GPT-patched iBoot + hybrid DeviceTree to NOR (649,944 B, -4,364 B vs stock, ~300 KiB free before NVRAM)."
    echo "  * Baseband is NEVER touched (zero .bbfw)."
    echo "  * S5L8900 BootROM is immutable — holding Power + Home for 10s always enters DFU Mode to restore stock 3.1.3 or tethered boot."
    read -r -p "Press Enter to begin Untethered install (or Ctrl+C to cancel)... " _ || { USE_JB="$saved_use_jb"; return 0; }
  else
    echo "${C_CYAN}[Tethered Mode — Safe]${C_RESET}"
    echo "  * NOR and Baseband are NEVER modified (-x, zero .bbfw)."
    echo "  * Existing NAND data on iPhone 2G will be erased and replaced with custom iOS 4.1 (8B117)."
    echo "  * Requirement: device must currently be running activated iOS 3.1.3 before flashing."
    read -r -p "Press Enter to begin installation (or Ctrl+C to cancel)... " _ || { USE_JB="$saved_use_jb"; return 0; }
  fi

  refresh_device_status
  if [[ "$STATUS_MODE" != "M68_RESTORE_OR_NORMAL" ]]; then
    if [[ "$STATUS_MODE" != "PWNED_DFU" ]]; then
      echo ""
      echo "${C_BOLD}>>> [Step 1/4] Enter Pwned DFU (Pwnage 2.0) <<<${C_RESET}"
      echo "Put your iPhone 2G into WTF/DFU Mode:"
      echo "  Hold Power + Home for 10s (screen goes black) -> release Power, keep holding Home for 10s."
      read -r -p "Press Enter when device is in WTF/DFU Mode... " _ || { USE_JB="$saved_use_jb"; return 0; }
      if ! run_pwn_step; then
        echo "${C_RED}[FAIL] Pwnage 2.0 failed; re-enter WTF/DFU and try again.${C_RESET}"
        USE_JB="$saved_use_jb"
        press_enter
        return 1
      fi
    else
      echo "${C_GREEN}[OK] Device already in Pwned DFU (Pwnage 2.0).${C_RESET}"
    fi

    echo ""
    echo "${C_BOLD}>>> [Step 2/4] Boot 4.1 Restore Ramdisk (PID=0x1290) <<<${C_RESET}"
    local rd_flags=()
    if [[ "$want_untether" -eq 1 ]]; then
      if [[ -f "$NOR_KC" ]]; then
        rd_flags=(--kc "$NOR_KC")
      elif [[ -f "$JB_KC" ]]; then
        rd_flags=(--jb)
      fi
    elif [[ "$USE_JB" -eq 1 && -f "$JB_KC" ]]; then
      rd_flags=(--jb)
    fi
    if ! run_ramdisk_step ${rd_flags[@]+"${rd_flags[@]}"}; then
      echo "${C_RED}[FAIL] Restore Ramdisk failed to enumerate PID=0x1290.${C_RESET}"
      USE_JB="$saved_use_jb"
      press_enter
      return 1
    fi
  else
    echo "${C_YELLOW}[Note] Detected PID=0x1290 (Restore or Normal Mode).${C_RESET}"
    read -r -p "Is the device ALREADY booted into our 4.1 Restore Ramdisk? [y/N]: " rd_ok || true
    if [[ ! "$rd_ok" =~ ^[Yy]$ ]]; then
      echo "Please enter WTF/DFU Mode (Power + Home 10s -> Home 10s) and re-select [2]."
      USE_JB="$saved_use_jb"
      press_enter
      return 0
    fi
  fi

  echo ""
  if [[ "$want_untether" -eq 1 ]]; then
    echo "${C_BOLD}>>> [Step 3/3] Flash Untethered NOR + iOS 4.1 RootFS (baseband untouched) <<<${C_RESET}"
  else
    echo "${C_BOLD}>>> [Step 3/4] Flash iOS 4.1 RootFS to NAND (-x, NOR & Baseband untouched) <<<${C_RESET}"
  fi
  if ! run_flash_with_usb_retry "$want_untether"; then
    echo "${C_RED}[FAIL] Flash did not complete.${C_RESET}"
    USE_JB="$saved_use_jb"
    press_enter
    return 1
  fi

  if [[ "$want_untether" -eq 1 ]]; then
    echo ""
    echo "${C_GREEN}${C_BOLD}[SUCCESS] Untethered NOR + iOS 4.1 RootFS flash complete!${C_RESET}"
    echo "The iPhone 2G should reboot directly into iOS 4.1 without tethered USB boot."
  else
    echo ""
    echo "${C_BOLD}>>> [Step 4/4] Tethered Boot iOS 4.1 <<<${C_RESET}"
    echo "RootFS restore finished! Enter WTF/DFU Mode (Power + Home 10s -> Home 10s) to boot iOS 4.1."
    read -r -p "Press Enter when device is in WTF/DFU Mode... " _ || { USE_JB="$saved_use_jb"; return 0; }
    if run_nand_boot_step; then
      echo "${C_GREEN}${C_BOLD}[SUCCESS] Tethered boot launched! Watch your iPhone 2G screen.${C_RESET}"
    else
      echo "${C_RED}[WARN] Tethered boot failed; you can retry anytime from Advanced -> [1].${C_RESET}"
    fi
  fi
  USE_JB="$saved_use_jb"
  press_enter
}

menu_diagnostics() {
  while true; do
    pause_finder_shield
    echo ""
    echo "${C_BOLD}--- Diagnostics & USB Tools ---${C_RESET}"
    echo "  [1] Run patched iBSS preflight check (tethered_boot.sh --check)"
    echo "  [2] Inspect current USB enumeration (tethered_boot.sh --usb-check)"
    echo "  [3] Probe private usbmuxd logs (flash_4.1_rootfs.sh --probe-only)"
    echo "  [4] Query Normal Mode device info (ideviceinfo)"
    echo "  [5] Stream live device syslog (idevicesyslog; Ctrl+C to stop)"
    echo "  [0] Back"
    read -r -p "Select [0-5]: " dch || true
    case "$dch" in
      1) set +e; "$TETHERED_SH" --check; set -e; press_enter ;;
      2) set +e; "$TETHERED_SH" --usb-check; set -e; press_enter ;;
      3) set +e; "$FLASH_SH" --probe-only; set -e; press_enter ;;
      4)
        if [[ -x "$IDEVICEINFO" ]]; then
          set +e; "$IDEVICEINFO"; set -e
        else
          echo "ideviceinfo not found."
        fi
        press_enter
        ;;
      5)
        if [[ -x "$IDEVICESYSLOG" ]]; then
          echo "Streaming syslog (press Ctrl+C to stop)..."
          set +e; "$IDEVICESYSLOG"; set -e
        else
          echo "idevicesyslog not found."
        fi
        press_enter
        ;;
      0) return 0 ;;
      *) echo "Invalid option." ;;
    esac
  done
}

restore_stock_313() {
  echo ""
  echo "${C_BOLD}--- Restore Stock Apple iOS 3.1.3 (Recovery / Unbrick) ---${C_RESET}"
  if [[ ! -f "$STOCK_313_IPSW" ]]; then
    echo "${C_RED}Missing stock 3.1.3 IPSW: $STOCK_313_IPSW${C_RESET}"
    press_enter
    return 0
  fi
  echo "IPSW: $STOCK_313_IPSW"
  echo "Put your iPhone 2G into DFU or Recovery Mode (hold Power + Home 10s)."
  read -r -p "Confirm erase & restore to stock iOS 3.1.3? [y/N]: " ans || true
  if [[ ! "$ans" =~ ^[Yy]$ ]]; then
    echo "Canceled."
    press_enter
    return 0
  fi
  pause_finder_shield
  set +e
  "$IDEVICERESTORE" -e "$STOCK_313_IPSW"
  local rc=$?
  set -e
  pause_finder_shield
  if [[ "$rc" -eq 0 ]]; then
    echo "${C_GREEN}[OK] Stock iOS 3.1.3 restore complete!${C_RESET}"
  else
    echo "${C_RED}[FAIL] idevicerestore exited with code $rc.${C_RESET}"
  fi
  press_enter
}

menu_advanced() {
  while true; do
    pause_finder_shield
    echo ""
    echo "${C_BOLD}--- [3] Advanced Options ---${C_RESET}"
    echo "  [1] Tethered Boot iOS 4.1 (Auto WTF Pwn + NAND Boot)"
    echo "  [2] Enter Pwned DFU Only (WTF 0x1222 -> Pwnage 2.0) & Capture ECID"
    echo "  [3] Boot 4.1 Restore Ramdisk Only & Verify USB (PID=0x1290)"
    echo "  [4] Flash Custom 4.1 RootFS Only (Requires Ramdisk PID=0x1290, -x no NOR/BB)"
    echo "  [5] Diagnostics / USB Probe / Live Syslog Capture"
    echo "  [6] Test Untethered iBoot in RAM via fsboot (zero NOR write)"
    echo "  [7] Restore Stock Apple iOS 3.1.3 (Recovery / Unbrick)"
    echo "  [0] Back to Main Menu"
    read -r -p "Select [0-7]: " ach || true
    case "$ach" in
      1)
        saved_adv_jb="$USE_JB"
        select_jb_variant_if_needed kc
        set +e; run_nand_boot_step; set -e
        USE_JB="$saved_adv_jb"
        press_enter
        ;;
      2) set +e; run_pwn_step; set -e; press_enter ;;
      3)
        read -r -p "Enable --usb-debug? [y/N]: " dbg || true
        set +e
        if [[ "$dbg" =~ ^[Yy]$ ]]; then
          run_ramdisk_step --usb-debug
        else
          run_ramdisk_step
        fi
        set -e
        press_enter
        ;;
      4)
        saved_adv_jb="$USE_JB"
        select_jb_variant_if_needed ipsw
        set +e; run_flash_with_usb_retry; set -e
        USE_JB="$saved_adv_jb"
        press_enter
        ;;
      5) menu_diagnostics ;;
      6)
        pause_finder_shield
        set +e; "$UNTETHER_RAM_SH"; set -e
        pause_finder_shield
        press_enter
        ;;
      7) restore_stock_313 ;;
      0) return 0 ;;
      *) echo "Invalid option." ;;
    esac
  done
}

while true; do
  print_banner
  echo "  ${C_BOLD}[1]${C_RESET} Build Custom iOS 4.1 Firmware (Standard / Jailbreak / Untethered / Verbose)"
  echo "  ${C_BOLD}[2]${C_RESET} Flash iOS 4.1 to iPhone 2G (Pwnage 2.0 -> Ramdisk -> RootFS -> Boot)"
  echo "  ${C_BOLD}[3]${C_RESET} Advanced Options (Tethered Boot / Standalone Steps / Diagnostics / Stock 3.1.3)"
  echo "  ${C_BOLD}[r]${C_RESET} Refresh Device Status"
  echo "  ${C_BOLD}[0]${C_RESET} Exit (Auto-Resume Finder Agents)"
  echo ""
  read -r -p "Select an option [1-3/r/0]: " choice || break

  case "$choice" in
    1) wizard_build_firmware ;;
    2) wizard_flash_ios41 ;;
    3) menu_advanced ;;
    r|R|"") ;;
    0|q|Q) break ;;
    *) echo "Invalid option: $choice"; sleep 1 ;;
  esac
done
