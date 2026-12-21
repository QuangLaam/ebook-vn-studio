#!/usr/bin/env bash
# boox-optimize.sh — Cross-Platform (macOS & Linux/WSL) ADB Optimizer, KOReader & Anh-Viet Dictionary Installer for Onyx Boox E-Readers
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SCRIPT_NAME="$(basename "${BASH_SOURCE[0]}")"
SKILL_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
REPO_ROOT="$(cd "${SKILL_DIR}/../.." && pwd)"

TEMPLATE_LUA="${SKILL_DIR}/templates/settings.reader.lua"
TEMPLATE_DEFAULTS_LUA="${SKILL_DIR}/templates/defaults.custom.lua"
TEMPLATE_UX_PRESET="${SKILL_DIR}/templates/boox-ux.preset.json"
TEMPLATE_HL_PATCH="${SKILL_DIR}/templates/patches/2-boox-fix-highlight-draw.lua"
TEMPLATE_OFFLINE_PLUGIN="${SKILL_DIR}/templates/offlinetranslate.koplugin"

CACHE_DIR="${REPO_ROOT}/workspace/boox-cache"
CACHE_ONYXSYNC_PLUGIN="${CACHE_DIR}/onyxbooxsync.koplugin"
BACKUP_ROOT="${REPO_ROOT}/workspace/boox-backups"

FREEZE_PKGS=(
  com.onyx.aiassistant
  com.onyx.floatingbutton
  com.onyx.igetshop
  com.android.bips
  com.android.printservice.recommendation
  com.android.bluetoothmidiservice
  com.android.dreams.phototable
  com.android.dreams.basic
  com.android.emergency
  com.qualcomm.qti.devicestatisticsservice
  com.qualcomm.embms
  com.qualcomm.qti.uimGbaApp
  com.qualcomm.qti.dynamicddsservice
  com.google.android.safetycore
  com.google.android.contactkeys
  com.google.android.gms.location.history
  com.google.android.syncadapters.calendar
  com.google.android.syncadapters.contacts
)

# CRITICAL SAFETY INVARIANTS (Boox OS 4.x):
# - NEVER freeze com.onyx.android.ksync (Boox Library tab depends on KSyncRecordContentProvider to list books).
# - NEVER freeze or block background metadata scan on com.onyx.kreader (Boox Library needs kreader's metadata service to index new EPUBs and covers); instead set KOReader as Default Reader and only force-stop kreader UI.

RESTRICT_BG_PKGS=(
  com.android.vending
  com.google.android.verifier
  com.google.android.tts
  com.onyx.appmarket
  com.coccoc.trinhduyet
  org.chromium.chrome
  com.amazon.kindle
)

usage() {
  cat <<EOF
Usage: ${SCRIPT_NAME} <command> [options]

Commands:
  audit          Chụp X-quang RAM/ZRAM/CPU chỉ đọc & sao lưu cấu hình gốc vào workspace/boox-backups/
  apply          Tối ưu RAM, dừng NeoReader, cài KOReader + Từ điển Anh-Việt 235k + Dịch Offline + Đồng bộ Thư viện
  apply-ux       Sao lưu & áp dụng nhanh cấu hình vuốt chạm + độ nhạy tô sáng + nút Quay lại từ boox-ux.preset.json
  undo-ux        Khôi phục tức thì cấu hình vuốt chạm & tô sáng trước lần apply-ux gần nhất (không đụng sách/.sdr)
  verify-ux      Chạy bộ kiểm tra 7 tình huống thật trên Boox (tự dọn vết thử & kiểm chứng MD5 metadata gốc)
  highlights     Trích xuất toàn bộ Highlight & Ghi chú từ các sách trên KOReader ra file Markdown (.md)
  push-book      Chép file sách (.epub/.pdf) lên Boox (chống trùng MD5, dọn cr3cache cũ, tự quét lại Thư viện Boox)
  sync-books     Chép hàng loạt nhiều file sách lên Boox (lọc trùng MD5) và tự động quét lại Thư viện Boox 1 lần
  rescan-library Kích hoạt tự động "Quét lại thư viện" + "Quét bìa sách" trên Boox OS 4.x để sách adb push hiện ngay
  restore        Khôi phục 100% các gói đã đóng băng và quyền chạy nền về mặc định

Options for 'apply':
  --disable-gms            Đóng băng thêm Google Play Services & CH Play (chỉ dùng khi thuần đọc sách offline)
  --reset-koreader-config  Ghi đè lại file settings.reader.lua & defaults.custom.lua chuẩn Tiếng Việt / Noto Serif
  --refresh-cache          Tải bản KOReader, Từ điển Anh-Việt & Onyx Progress Sync mới nhất từ GitHub

Options for 'apply-ux':
  --preset <path>          Dùng file JSON preset khác (mặc định: templates/boox-ux.preset.json)
  --zones <path>           Dùng file vùng chạm Lua khác (mặc định: templates/defaults.custom.lua)
  --warm-translate         Mở khóa ACTIVE + biên dịch tăng tốc (-m speed) lại Google Dịch (sau khi app tự cập nhật)
  --no-relaunch            Không tự mở lại KOReader sau khi áp dụng
EOF
}

ensure_adb() {
  if ! command -v adb >/dev/null 2>&1; then
    local os_name
    os_name="$(uname -s)"
    if [[ "$os_name" == "Darwin" ]] && command -v brew >/dev/null 2>&1; then
      echo "Chưa thấy adb, đang cài android-platform-tools qua Homebrew..."
      HOMEBREW_NO_AUTO_UPDATE=1 brew install --cask android-platform-tools
    elif command -v apt-get >/dev/null 2>&1; then
      echo "LỖI: Chưa cài đặt adb. Vui lòng chạy lệnh sau rồi thử lại:"
      echo "  sudo apt-get update && sudo apt-get install -y adb"
      exit 1
    else
      echo "LỖI: Chưa tìm thấy công cụ adb trên hệ thống."
      echo "Vui lòng tải Android Platform-Tools chính chủ tại:"
      echo "  https://developer.android.com/tools/releases/platform-tools"
      exit 1
    fi
  fi

  local state
  state="$(adb get-state 2>/dev/null || true)"
  if [[ "$state" != "device" ]]; then
    echo "LỖI: Chưa nhận được kết nối ADB từ máy Boox (trạng thái: ${state:-disconnected})."
    echo "Hãy bật trên Boox: Ứng dụng -> Menu 3 gạch (góc trên phải) -> Quản lý ứng dụng -> bật Chế độ gỡ lỗi USB, cắm cáp USB-C truyền dữ liệu và bấm Cho phép."
    exit 1
  fi
}

run_audit() {
  ensure_adb
  local serial model ts bdir
  serial="$(adb get-serialno | tr -d '\r')"
  model="$(adb shell getprop ro.product.model | tr -d '\r')"
  ts="$(date +%Y%m%d-%H%M%S)"
  bdir="${BACKUP_ROOT}/${serial}-${ts}"
  mkdir -p "$bdir"

  echo "=== Đang sao lưu trạng thái máy ${model} (${serial}) vào ${bdir} ==="
  adb shell pm list packages -f > "${bdir}/packages_all.txt"
  adb shell pm list packages -e > "${bdir}/packages_enabled.txt"
  adb shell pm list packages -d > "${bdir}/packages_disabled.txt"
  adb shell pm list packages -3 > "${bdir}/packages_3rdparty.txt"
  adb shell settings list global > "${bdir}/settings_global.txt"
  adb shell dumpsys meminfo > "${bdir}/meminfo.txt"
  adb shell dumpsys cpuinfo > "${bdir}/cpuinfo.txt"

  echo ""
  echo "=== TỔNG QUAN BỘ NHỚ RAM & ZRAM ==="
  grep -E "Total RAM:|Free RAM:|Used RAM:|Lost RAM:|ZRAM:" "${bdir}/meminfo.txt" || true
  echo ""
  echo "=== TOP 15 TIẾN TRÌNH NGỐN RAM THỰC (PSS) ==="
  awk '/Total PSS by process:/,/Total PSS by OOM adjustment:/' "${bdir}/meminfo.txt" | head -n 17 || true
  echo ""
  echo "=== TẢI CPU HIỆN TẠI ==="
  head -n 8 "${bdir}/cpuinfo.txt" || true
}

prepare_cache() {
  local refresh="${1:-0}"
  mkdir -p "${CACHE_DIR}/dict_extracted" "${CACHE_ONYXSYNC_PLUGIN}"

  if [[ "$refresh" == "1" || ! -s "${CACHE_DIR}/koreader.apk" ]]; then
    echo "=== Đang tải KOReader ARM64 bản mới nhất từ GitHub ==="
    local ko_url
    ko_url="$(curl -sL https://api.github.com/repos/koreader/koreader/releases/latest | grep -Eo 'https://[^"]+koreader-android-arm64-[^"]+\.apk' | head -n 1)"
    curl -fL "$ko_url" -o "${CACHE_DIR}/koreader.apk"
  fi

  if [[ "$refresh" == "1" || -z "$(ls -A "${CACHE_DIR}/dict_extracted" 2>/dev/null || true)" ]]; then
    echo "=== Đang tải Từ điển Anh-Việt StarDict (redphx/tudien) mới nhất ==="
    local dict_url
    dict_url="$(curl -sL https://api.github.com/repos/redphx/tudien/releases/latest | grep -Eo 'https://[^"]+tudien-stardict-en-vi-[^"]+\.zip' | head -n 1)"
    curl -fL "$dict_url" -o "${CACHE_DIR}/tudien-stardict-en-vi.zip"
    rm -rf "${CACHE_DIR}/dict_extracted"
    mkdir -p "${CACHE_DIR}/dict_extracted"
    unzip -q -o "${CACHE_DIR}/tudien-stardict-en-vi.zip" -d "${CACHE_DIR}/dict_extracted"
  fi

  if [[ "$refresh" == "1" || ! -s "${CACHE_DIR}/onyx-sync.apk" || ! -s "${CACHE_ONYXSYNC_PLUGIN}/main.lua" || ! -s "${CACHE_ONYXSYNC_PLUGIN}/_meta.lua" ]]; then
    echo "=== Đang tải Onyx Progress Sync (Tukks/onyxbooxsync.koplugin) mới nhất ==="
    local release_json sync_apk_url sync_main_url sync_meta_url
    release_json="$(curl -sL https://api.github.com/repos/Tukks/onyxbooxsync.koplugin/releases/latest)"
    sync_apk_url="$(printf '%s\n' "$release_json" | grep -Eo 'https://[^"]+onyx-sync\.apk' | head -n 1)"
    sync_main_url="$(printf '%s\n' "$release_json" | grep -Eo 'https://[^"]+/main\.lua' | head -n 1)"
    sync_meta_url="$(printf '%s\n' "$release_json" | grep -Eo 'https://[^"]+/_meta\.lua' | head -n 1)"
    curl -fL "$sync_apk_url" -o "${CACHE_DIR}/onyx-sync.apk"
    curl -fL "$sync_main_url" -o "${CACHE_ONYXSYNC_PLUGIN}/main.lua"
    curl -fL "$sync_meta_url" -o "${CACHE_ONYXSYNC_PLUGIN}/_meta.lua"
  fi
}

run_apply() {
  local disable_gms=0
  local reset_ko=0
  local refresh_cache=0

  while [[ $# -gt 0 ]]; do
    case "$1" in
      --disable-gms) disable_gms=1 ;;
      --reset-koreader-config) reset_ko=1 ;;
      --refresh-cache) refresh_cache=1 ;;
      *) echo "Tùy chọn không hợp lệ: $1"; usage; exit 1 ;;
    esac
    shift
  done

  run_audit
  prepare_cache "$refresh_cache"

  echo ""
  echo "=== [1/5] Tắt Animation hệ thống & đảm bảo gói lõi Thư viện (ksync) luôn bật ==="
  adb shell "settings put global window_animation_scale 0.0; settings put global transition_animation_scale 0.0; settings put global animator_duration_scale 0.0; pm enable com.onyx.android.ksync >/dev/null 2>&1 || true"

  echo "=== [2/5] Đóng băng 18 dịch vụ ngầm dư thừa & mở khóa Google Dịch ==="
  local pkg
  for pkg in "${FREEZE_PKGS[@]}"; do
    adb shell "pm disable-user --user 0 $pkg >/dev/null 2>&1 || true"
  done
  adb shell "pm enable com.google.android.apps.translate >/dev/null 2>&1 || true; appops set com.google.android.apps.translate RUN_IN_BACKGROUND allow 2>/dev/null || true; appops set com.google.android.apps.translate RUN_ANY_IN_BACKGROUND allow 2>/dev/null || true; am set-standby-bucket com.google.android.apps.translate active 2>/dev/null || true"

  if [[ "$disable_gms" == "1" ]]; then
    echo "  -> Đang đóng băng thêm Google Play Services & CH Play (--disable-gms)..."
    adb shell "pm disable-user --user 0 com.google.android.gms >/dev/null 2>&1 || true; pm disable-user --user 0 com.android.vending >/dev/null 2>&1 || true"
  fi

  echo "=== [3/5] Khóa chạy ngầm trình duyệt, CH Play và dừng UI NeoReader (0 MB RAM) ==="
  for pkg in "${RESTRICT_BG_PKGS[@]}"; do
    adb shell "appops set $pkg RUN_IN_BACKGROUND ignore 2>/dev/null || true; appops set $pkg RUN_ANY_IN_BACKGROUND ignore 2>/dev/null || true; am set-standby-bucket $pkg restricted 2>/dev/null || true; am force-stop $pkg 2>/dev/null || true"
  done
  adb shell "am force-stop com.onyx.kreader 2>/dev/null || true; am force-stop com.onyx.easytransfer 2>/dev/null || true"

  echo "=== [4/5] Cài đặt KOReader + Từ điển Anh-Việt 235k + Dịch Offline + Đồng bộ Thư viện ==="
  echo "  -> Cài đặt & đánh thức Onyx Sync companion apk..."
  adb install -r "${CACHE_DIR}/onyx-sync.apk" >/dev/null
  adb shell "pm enable org.koreader.backgroundonyxsynckoreader >/dev/null 2>&1 || true; appops set org.koreader.backgroundonyxsynckoreader MANAGE_EXTERNAL_STORAGE allow 2>/dev/null || true; pm grant org.koreader.backgroundonyxsynckoreader android.permission.READ_EXTERNAL_STORAGE 2>/dev/null || true; pm grant org.koreader.backgroundonyxsynckoreader android.permission.WRITE_EXTERNAL_STORAGE 2>/dev/null || true"
  adb shell "am start --user 0 -n org.koreader.backgroundonyxsynckoreader/org.koreader.backgroundonyxsynckoreader.activity.MainActivity >/dev/null 2>&1 || true"
  sleep 2

  adb install -r "${CACHE_DIR}/koreader.apk"
  adb shell "pm enable org.koreader.launcher >/dev/null 2>&1 || true; appops set org.koreader.launcher MANAGE_EXTERNAL_STORAGE allow; pm grant org.koreader.launcher android.permission.READ_EXTERNAL_STORAGE 2>/dev/null || true; pm grant org.koreader.launcher android.permission.WRITE_EXTERNAL_STORAGE 2>/dev/null || true"

  if ! adb shell "[ -d /sdcard/koreader/settings ]" 2>/dev/null; then
    adb shell "am start --user 0 -n org.koreader.launcher/org.koreader.launcher.MainActivity >/dev/null 2>&1 || true"
    sleep 5
    adb shell "am force-stop org.koreader.launcher"
  fi

  adb shell "mkdir -p /sdcard/koreader/data/dict/tudien-en-vi /sdcard/dicts/TuDien-Anh-Viet /sdcard/koreader/plugins/offlinetranslate.koplugin /sdcard/koreader/plugins/onyxbooxsync.koplugin /sdcard/koreader/patches"
  local f
  for f in "${CACHE_DIR}/dict_extracted/"*; do
    adb push "$f" /sdcard/koreader/data/dict/tudien-en-vi/ >/dev/null
    adb push "$f" /sdcard/dicts/TuDien-Anh-Viet/ >/dev/null
  done
  adb push "${TEMPLATE_OFFLINE_PLUGIN}/_meta.lua" /sdcard/koreader/plugins/offlinetranslate.koplugin/ >/dev/null
  adb push "${TEMPLATE_OFFLINE_PLUGIN}/main.lua" /sdcard/koreader/plugins/offlinetranslate.koplugin/ >/dev/null
  adb push "${CACHE_ONYXSYNC_PLUGIN}/_meta.lua" /sdcard/koreader/plugins/onyxbooxsync.koplugin/ >/dev/null
  adb push "${CACHE_ONYXSYNC_PLUGIN}/main.lua" /sdcard/koreader/plugins/onyxbooxsync.koplugin/ >/dev/null
  [[ -f "${TEMPLATE_HL_PATCH}" ]] && adb push "${TEMPLATE_HL_PATCH}" /sdcard/koreader/patches/ >/dev/null

  if [[ "$reset_ko" == "1" ]] || ! adb shell "[ -f /sdcard/koreader/settings.reader.lua ]" 2>/dev/null; then
    echo "  -> Đang áp dụng cấu hình chuẩn Tiếng Việt / Noto Serif / Chạm giữa mở cỡ chữ / Dịch 1 chạm cho KOReader..."
    adb shell "am force-stop org.koreader.launcher"
    adb push "$TEMPLATE_LUA" /sdcard/koreader/settings.reader.lua >/dev/null
    adb push "$TEMPLATE_DEFAULTS_LUA" /sdcard/koreader/defaults.custom.lua >/dev/null
  fi

  echo "=== [5/5] Biên dịch 100% mã máy (ART speed) cho các ứng dụng cốt lõi ==="
  for pkg in org.koreader.launcher com.onyx com.onyx.dict com.google.android.apps.translate com.google.android.inputmethod.latin com.amazon.kindle; do
    if adb shell "pm path $pkg" >/dev/null 2>&1; then
      echo "  -> Biên dịch $pkg..."
      adb shell "cmd package compile -m speed -f $pkg" || true
    fi
  done

  echo ""
  echo "=== HOÀN TẤT TỐI ƯU BOOX E-READER! ==="
  adb shell "dumpsys meminfo | grep -E 'Total RAM:|Free RAM:|Used RAM:|ZRAM:'" || true
  echo ""
  echo "=== CHECKLIST 4 CHẠM NHANH TRÊN MÀN HÌNH BOOX (CHỈ LÀM 1 LẦN) ==="
  echo "1. Tab Ứng dụng: Nhấn giữ biểu tượng KOReader, Dịch (Google Translate), và Onyx Sync -> chọn Unfreeze."
  echo "2. Mở app Dịch -> tải gói Tiếng Việt ngoại tuyến (~45MB) và chọn cố định Anh -> Việt trên thẻ nổi."
  echo "3. Tab Thư viện: Nhấn giữ 1 cuốn EPUB -> Mở bằng -> chọn KOReader + tích Đặt làm mặc định."
  echo "4. Tab Thư viện: Bấm menu ≡ -> Quét -> Quét lại thư viện (để nạp sách mới) rồi Quét bìa sách; chuyển Chế độ Danh sách và sắp xếp theo Thời gian đọc."
}

run_highlights() {
  ensure_adb
  local out_dir="${1:-${REPO_ROOT}/workspace/boox-highlights}"
  local tmp_sdr="${REPO_ROOT}/workspace/boox-cache/tmp_sdr_pull"
  rm -rf "$tmp_sdr"
  mkdir -p "$tmp_sdr" "$out_dir"

  echo "=== Đang quét dữ liệu Highlight & Ghi chú (.sdr) từ Bộ nhớ trong & Thẻ nhớ Boox ==="
  local sdr_list
  sdr_list="$(adb shell "find /sdcard/Books /storage/*-*/Books -maxdepth 3 -name 'metadata.*.lua' 2>/dev/null" 2>/dev/null | tr -d '\r' || true)"
  if [[ -z "$sdr_list" ]]; then
    echo "Chưa có dữ liệu đọc sách (.sdr) nào trong /sdcard/Books."
    return 0
  fi

  local i=0
  local sdr_base=""
  local remote_meta
  while IFS= read -r remote_meta; do
    [[ -z "$remote_meta" ]] && continue
    i=$((i + 1))
    sdr_base="$(basename "$(dirname "$remote_meta")")"
    mkdir -p "${tmp_sdr}/${i}_${sdr_base}"
    adb pull "$remote_meta" "${tmp_sdr}/${i}_${sdr_base}/$(basename "$remote_meta")" >/dev/null
  done <<< "$sdr_list"

  # Đồng thời kéo cả các file Markdown/Text đã xuất thủ công trong /sdcard/Books/Highlights (nếu có)
  adb pull /sdcard/Books/Highlights "${out_dir}/exported-on-device" >/dev/null 2>&1 || true

  python3 "${SCRIPT_DIR}/extract_highlights.py" "$tmp_sdr" "$out_dir"
  rm -rf "$tmp_sdr"
}

run_restore() {
  ensure_adb
  echo "=== Đang khôi phục toàn bộ gói đã đóng băng & quyền chạy nền mặc định ==="
  local pkg
  for pkg in "${FREEZE_PKGS[@]}" com.onyx.android.ksync com.google.android.gms com.android.vending; do
    adb shell "pm enable $pkg >/dev/null 2>&1 || true"
  done
  for pkg in "${RESTRICT_BG_PKGS[@]}"; do
    adb shell "appops set $pkg RUN_IN_BACKGROUND allow 2>/dev/null || true; appops set $pkg RUN_ANY_IN_BACKGROUND allow 2>/dev/null || true; am set-standby-bucket $pkg active 2>/dev/null || true"
  done
  echo "Hoàn tất khôi phục trạng thái gốc!"
}

_boox_dump_ui() {
  local tmp_xml
  tmp_xml="$(mktemp /tmp/boox_ui_XXXXXX.xml)"
  adb shell "uiautomator dump /sdcard/.boox_ui_tmp.xml >/dev/null 2>&1 && cat /sdcard/.boox_ui_tmp.xml && rm -f /sdcard/.boox_ui_tmp.xml" > "$tmp_xml" 2>/dev/null || true
  printf '%s' "$tmp_xml"
}

_boox_find_center() {
  local xml_file="$1"
  local mode="$2"
  local pattern="$3"
  python3 - "$xml_file" "$mode" "$pattern" <<'PY'
import re, sys, xml.etree.ElementTree as ET

xml_path, mode, pat = sys.argv[1], sys.argv[2], sys.argv[3]
try:
    root = ET.parse(xml_path).getroot()
except Exception:
    sys.exit(0)

def center(bounds):
    m = re.match(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", bounds or "")
    if not m:
        return None
    x1, y1, x2, y2 = map(int, m.groups())
    return f"{(x1 + x2) // 2} {(y1 + y2) // 2}"

if mode == "tab_index":
    idx = int(pat)
    for node in root.iter("node"):
        if node.attrib.get("resource-id") == "com.onyx:id/rv_library_tab":
            children = list(node)
            if 0 <= idx < len(children):
                c = center(children[idx].attrib.get("bounds"))
                if c:
                    print(c)
            break
elif mode == "res_id":
    for node in root.iter("node"):
        if node.attrib.get("resource-id") == pat:
            c = center(node.attrib.get("bounds"))
            if c:
                print(c)
                break
elif mode == "text_re":
    rx = re.compile(pat, re.I)
    for node in root.iter("node"):
        txt = (node.attrib.get("text") or "").strip()
        if txt and rx.search(txt):
            c = center(node.attrib.get("bounds"))
            if c:
                print(c)
                break
elif mode == "shelf_count":
    for node in root.iter("node"):
        txt = (node.attrib.get("text") or "").strip()
        if "Tổng cộng" in txt or "Total" in txt:
            print(txt)
            break
PY
}

_boox_tap_match() {
  local mode="$1"
  local pattern="$2"
  local xml coords
  xml="$(_boox_dump_ui)"
  coords="$(_boox_find_center "$xml" "$mode" "$pattern")"
  rm -f "$xml"
  if [[ -n "$coords" ]]; then
    adb shell "input tap ${coords}" >/dev/null 2>&1 || true
    return 0
  fi
  return 1
}

run_rescan_library() {
  ensure_adb
  echo "=== Đang kích hoạt tự động Quét lại thư viện & Quét bìa sách trên Boox ==="
  adb shell "pm enable com.onyx >/dev/null 2>&1 || true; pm enable com.onyx.android.ksync >/dev/null 2>&1 || true; input keyevent KEYCODE_WAKEUP; sleep 0.6; input keyevent KEYCODE_HOME" >/dev/null 2>&1
  sleep 1.5

  # Đảm bảo đang ở tab Thư viện (Library) ở thanh đáy
  _boox_tap_match text_re '^(Thư viện|Library)$' || true
  sleep 1.0

  # Đảm bảo đang ở chế độ Kệ sách (Bookshelf / Scan Mode = icon thứ 2 trong rv_library_tab)
  local xml before_summary
  xml="$(_boox_dump_ui)"
  before_summary="$(_boox_find_center "$xml" shelf_count "")"
  rm -f "$xml"
  if [[ "$before_summary" == *"Thư mục"* || "$before_summary" == *"Folder"* ]]; then
    _boox_tap_match tab_index 1 || true
    sleep 1.5
    xml="$(_boox_dump_ui)"
    before_summary="$(_boox_find_center "$xml" shelf_count "")"
    rm -f "$xml"
    # Nếu lần chạm đầu chỉ đánh thức màn hình (OnyxPowerManager idle wakeup), chạm lại lần 2
    if [[ "$before_summary" == *"Thư mục"* || "$before_summary" == *"Folder"* ]]; then
      _boox_tap_match tab_index 1 || true
      sleep 1.5
      xml="$(_boox_dump_ui)"
      before_summary="$(_boox_find_center "$xml" shelf_count "")"
      rm -f "$xml"
    fi
  fi
  echo "  -> Trước khi quét: ${before_summary:-Chưa đọc được số lượng}"

  # Mở menu ≡ -> Quét -> Quét lại thư viện -> OK (đọc logcat để xác nhận sách mới vào DB)
  adb shell "logcat -c" >/dev/null 2>&1 || true
  if ! _boox_tap_match res_id "com.onyx:id/icon_more"; then
    echo "CẢNH BÁO: Không tìm thấy nút menu ≡ trên Thư viện Boox (hãy mở khóa màn hình Boox rồi chạy lại rescan-library)."
    return 1
  fi
  sleep 1.2
  if ! _boox_tap_match text_re '^(Quét|Scan)$'; then
    adb shell "input keyevent KEYCODE_BACK" >/dev/null 2>&1 || true
    echo "CẢNH BÁO: Không thấy mục Quét trong menu (có thể Thư viện đang ở chế độ Thư mục)."
    return 1
  fi
  sleep 1.2
  if ! _boox_tap_match text_re '^(Quét lại thư viện|Scan Books|Rescan Library)$'; then
    adb shell "input keyevent KEYCODE_BACK" >/dev/null 2>&1 || true
    echo "CẢNH BÁO: Không thấy nút Quét lại thư viện."
    return 1
  fi
  sleep 1.2
  _boox_tap_match text_re '^(OK|Xác nhận|Confirm)$' || true
  sleep 6

  local indexed_books
  indexed_books="$(adb shell "logcat -d | grep 'LibraryRebuildAction.*newFilePath'" 2>/dev/null | tr -d '\r' || true)"
  if [[ -n "$indexed_books" ]]; then
    echo "  -> Đã nạp sách mới vào Thư viện Boox:"
    printf '%s\n' "$indexed_books" | sed -E 's/.*newFilePath = /     + /'
  fi

  # Quét bìa sách để bung ảnh bìa cho các sách mới nạp
  if _boox_tap_match res_id "com.onyx:id/icon_more"; then
    sleep 1.0
    if _boox_tap_match text_re '^(Quét|Scan)$'; then
      sleep 1.0
      _boox_tap_match text_re '^(Quét bìa sách|Scan Book Covers)$' || true
      sleep 3
    fi
  fi

  xml="$(_boox_dump_ui)"
  local after_summary
  after_summary="$(_boox_find_center "$xml" shelf_count "")"
  rm -f "$xml"
  echo "  -> Sau khi quét:  ${after_summary:-Hoàn tất}"
}

run_push_book() {
  ensure_adb
  local local_file="${1:-}"
  if [[ -z "$local_file" || ! -f "$local_file" ]]; then
    echo "LỖI: Cần truyền đường dẫn file sách hợp lệ. Ví dụ: ${SCRIPT_NAME} push-book \"/duong/dan/sach.epub\""
    exit 1
  fi
  shift || true
  local dest_name
  dest_name="$(basename "$local_file")"
  local do_rescan=1
  local force_push=0
  while [[ $# -gt 0 ]]; do
    case "$1" in
      --dest-name) dest_name="${2:-$dest_name}"; shift 2 ;;
      --no-rescan) do_rescan=0; shift ;;
      --force)     force_push=1; shift ;;
      *) echo "Cảnh báo: Bỏ qua tham số không xác định $1"; shift ;;
    esac
  done

  # Chuẩn hóa tên đích sang Unicode NFC (tránh tạo file trùng NFD/NFC giữa macOS và Android)
  local nfc_dest_name nfd_dest_name
  nfc_dest_name="$(python3 -c 'import sys, unicodedata; print(unicodedata.normalize("NFC", sys.argv[1]))' "$dest_name")"
  nfd_dest_name="$(python3 -c 'import sys, unicodedata; print(unicodedata.normalize("NFD", sys.argv[1]))' "$dest_name")"
  dest_name="$nfc_dest_name"

  local local_md5
  if command -v md5 >/dev/null 2>&1; then
    local_md5="$(md5 -q "$local_file")"
  else
    local_md5="$(md5sum "$local_file" | awk '{print $1}')"
  fi

  # Chống chép trùng theo MD5 trên toàn bộ /sdcard/Books (trừ khi truyền --force)
  if [[ "$force_push" == "0" ]]; then
    local dup_match
    dup_match="$(adb shell "md5sum /sdcard/Books/*.epub /sdcard/Books/*.pdf 2>/dev/null || true" | tr -d '\r' | awk -v m="$local_md5" '$1 == m { $1=""; sub(/^ +/, ""); print; exit }')"
    if [[ -n "$dup_match" ]]; then
      echo "SKIP (ĐÃ TỒN TẠI, MD5=${local_md5}): ${dup_match}"
      if [[ "$do_rescan" == "1" ]]; then
        run_rescan_library
      fi
      return 0
    fi
  fi

  local ext="${dest_name##*.}"
  local stem="${dest_name%.*}"
  # KOReader cr3cache uses sanitized ASCII prefix + .ext.<hash>.cr3; match first 8 chars (>= 6) to clear stale Vietnamese caches too
  local cr3_prefix
  cr3_prefix="$(python3 -c 'import re, sys, unicodedata; s = unicodedata.normalize("NFC", sys.argv[1]); s = re.sub(r"[^A-Za-z0-9._-]+", "_", s); print(s[:8])' "$stem")"

  echo "=== Đang dừng KOReader & dọn đúng cr3cache cũ (giữ nguyên .sdr tiến độ & highlight) ==="
  adb shell "am force-stop org.koreader.launcher.fdroid 2>/dev/null || true; am force-stop org.koreader.launcher 2>/dev/null || true"
  if [[ "${#cr3_prefix}" -ge 6 ]]; then
    adb shell "find /sdcard/koreader/cache/cr3cache -maxdepth 1 -type f -name '${cr3_prefix}*.${ext}.*.cr3' -delete 2>/dev/null || true"
  fi

  # Dọn bản trùng dạng NFD nếu từng chép từ macOS trước đó
  if [[ "$nfd_dest_name" != "$nfc_dest_name" ]]; then
    adb shell "rm -f \"/sdcard/Books/${nfd_dest_name}\" 2>/dev/null || true"
  fi

  local remote_path="/sdcard/Books/${dest_name}"
  echo "=== Đang chép sách lên Boox: ${remote_path} ==="
  adb push "$local_file" "$remote_path"

  local remote_md5
  remote_md5="$(adb shell "md5sum \"${remote_path}\"" | awk '{print $1}' | tr -d '\r')"

  if [[ -z "$remote_md5" || "$local_md5" != "$remote_md5" ]]; then
    echo "LỖI: MD5 không khớp (local=${local_md5}, boox=${remote_md5})!"
    exit 1
  fi
  echo "OK: Đã chép thành công & xác thực MD5 (${local_md5}) -> ${remote_path}"

  if [[ "$do_rescan" == "1" ]]; then
    run_rescan_library
  fi
}

run_sync_books() {
  ensure_adb
  local force_arg=()
  local books=()
  while [[ $# -gt 0 ]]; do
    case "$1" in
      --force) force_arg=(--force); shift ;;
      *) books+=("$1"); shift ;;
    esac
  done
  if [[ ${#books[@]} -eq 0 ]]; then
    echo "LỖI: Cần truyền ít nhất 1 file sách (.epub/.pdf). Ví dụ: ${SCRIPT_NAME} sync-books [--force] book1.epub book2.epub"
    exit 1
  fi
  local f
  for f in "${books[@]}"; do
    run_push_book "$f" --no-rescan ${force_arg[@]+"${force_arg[@]}"}
  done
  run_rescan_library
}

_boox_backup_ux() {
  local serial ts bdir
  serial="$(adb get-serialno | tr -d '\r')"
  ts="$(date +%Y%m%d-%H%M%S)"
  bdir="${BACKUP_ROOT}/${serial}-ux-${ts}"
  mkdir -p "$bdir"
  adb pull /sdcard/koreader/settings.reader.lua "${bdir}/settings.reader.lua" >/dev/null 2>&1 || true
  adb pull /sdcard/koreader/defaults.custom.lua "${bdir}/defaults.custom.lua" >/dev/null 2>&1 || true
  adb pull /sdcard/koreader/settings/gestures.lua "${bdir}/gestures.lua" >/dev/null 2>&1 || true
  if adb shell "[ -f /sdcard/koreader/patches/2-boox-fix-highlight-draw.lua ]" 2>/dev/null; then
    adb pull /sdcard/koreader/patches/2-boox-fix-highlight-draw.lua "${bdir}/2-boox-fix-highlight-draw.lua" >/dev/null 2>&1 || true
  fi
  printf '%s\n' "$bdir" > "${BACKUP_ROOT}/.latest-ux-${serial}"
  printf '%s' "$bdir"
}

_boox_read_lastfile() {
  local lua_path="$1"
  python3 - "$lua_path" <<'PY'
import re, sys
txt = open(sys.argv[1], "r", encoding="utf-8", errors="replace").read()
m = re.search(r'\["lastfile"\]\s*=\s*"((?:[^"\\]|\\.)*)"', txt)
if m:
    val = m.group(1)
    val = re.sub(r'\\(["\\ntr])', lambda g: {"n": "\n", "t": "\t", "r": "\r"}.get(g.group(1), g.group(1)), val)
    print(val)
PY
}

_boox_file_uri() {
  python3 - "$1" <<'PY'
import sys, urllib.parse
print("file://" + urllib.parse.quote(sys.argv[1], safe="/"))
PY
}

run_apply_ux() {
  ensure_adb
  local preset_path="${TEMPLATE_UX_PRESET}"
  local zones_path="${TEMPLATE_DEFAULTS_LUA}"
  local warm_translate=0
  local relaunch=1

  while [[ $# -gt 0 ]]; do
    case "$1" in
      --preset)         preset_path="${2:-}"; shift 2 ;;
      --zones)          zones_path="${2:-}"; shift 2 ;;
      --warm-translate) warm_translate=1; shift ;;
      --no-relaunch)    relaunch=0; shift ;;
      *) echo "Tùy chọn không hợp lệ cho apply-ux: $1"; usage; exit 1 ;;
    esac
  done

  if [[ ! -f "$preset_path" || ! -f "$zones_path" ]]; then
    echo "LỖI: Không tìm thấy file preset (${preset_path}) hoặc vùng chạm (${zones_path})."
    exit 1
  fi

  local bdir
  bdir="$(_boox_backup_ux)"
  echo "=== [1/4] Đã sao lưu cấu hình UX cũ vào ${bdir} ==="

  echo "=== [2/4] Dừng UI KOReader & NeoReader (không khóa kreader/ksync) ==="
  adb shell "am force-stop org.koreader.launcher; am force-stop com.onyx.kreader" >/dev/null 2>&1 || true
  sleep 0.5

  if [[ ! -s "${bdir}/settings.reader.lua" ]]; then
    echo "LỖI: Không đọc được /sdcard/koreader/settings.reader.lua trên Boox."
    exit 1
  fi

  local merged_lua
  merged_lua="$(mktemp /tmp/boox_settings_merged_XXXXXX.lua)"
  python3 - "$preset_path" "${bdir}/settings.reader.lua" "$merged_lua" <<'PY'
import json, re, sys

preset_file, src_file, dst_file = sys.argv[1], sys.argv[2], sys.argv[3]
preset = json.load(open(preset_file, "r", encoding="utf-8"))
settings = preset.get("koreader_settings") or {}
if not isinstance(settings, dict) or not settings:
    raise SystemExit("Preset thiếu mục koreader_settings hợp lệ")

def to_lua_scalar(v):
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, str):
        esc = v.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
        return f'"{esc}"'
    raise SystemExit(f"Giá trị không hỗ trợ trong preset: {v!r}")

lines = open(src_file, "r", encoding="utf-8").read().splitlines()
key_names = set(settings.keys())
out = []
for line in lines:
    m = re.match(r'^    \["([^"]+)"\]\s*=', line)
    if m and m.group(1) in key_names:
        continue
    out.append(line)

insert_idx = None
for idx, line in enumerate(out):
    if line.strip() == "return {":
        insert_idx = idx + 1
        break
if insert_idx is None:
    raise SystemExit("Không tìm thấy 'return {' trong settings.reader.lua")

new_lines = [f'    ["{k}"] = {to_lua_scalar(settings[k])},' for k in sorted(settings.keys())]
out[insert_idx:insert_idx] = new_lines
result = "\n".join(out) + "\n"
if result.count("{") != result.count("}"):
    raise SystemExit("Lỗi cân bằng dấu ngoặc {} sau khi trộn cấu hình!")
open(dst_file, "w", encoding="utf-8").write(result)
print("  -> Đã trộn các khóa UX:", ", ".join(sorted(settings.keys())))
PY

  echo "=== [3/4] Đẩy preset vuốt chạm & tô sáng lên Boox ==="
  adb push "$merged_lua" /sdcard/koreader/settings.reader.lua >/dev/null
  adb push "$zones_path" /sdcard/koreader/defaults.custom.lua >/dev/null
  rm -f "$merged_lua"

  if [[ -f "${TEMPLATE_HL_PATCH}" ]]; then
    adb shell "mkdir -p /sdcard/koreader/patches" >/dev/null
    adb push "${TEMPLATE_HL_PATCH}" /sdcard/koreader/patches/ >/dev/null
    echo "  -> Đã cài bản vá chống mất highlight (2-boox-fix-highlight-draw.lua)"
  fi

  if [[ -s "${bdir}/gestures.lua" ]]; then
    local merged_ges
    merged_ges="$(mktemp /tmp/boox_gestures_merged_XXXXXX.lua)"
    python3 - "$preset_path" "${bdir}/gestures.lua" "$merged_ges" <<'PY'
import json, re, sys

preset_file, src_file, dst_file = sys.argv[1], sys.argv[2], sys.argv[3]
preset = json.load(open(preset_file, "r", encoding="utf-8"))
drop_keys = set(preset.get("clear_reader_corner_taps") or [])
lines = open(src_file, "r", encoding="utf-8").read().splitlines()
if not drop_keys:
    open(dst_file, "w", encoding="utf-8").write("\n".join(lines) + "\n")
    sys.exit(0)

out = []
in_reader = False
skip_block = False
brace_depth = 0
removed = []
for line in lines:
    if not in_reader and re.match(r'^    \["gesture_reader"\]\s*=\s*\{', line):
        in_reader = True
        brace_depth = 1
        out.append(line)
        continue
    if in_reader:
        if skip_block:
            brace_depth += line.count("{") - line.count("}")
            if line.strip() == "},":
                skip_block = False
            continue
        m = re.match(r'^        \["([^"]+)"\]\s*=\s*\{', line)
        if m and m.group(1) in drop_keys:
            removed.append(m.group(1))
            if line.count("{") > line.count("}"):
                skip_block = True
                brace_depth += line.count("{") - line.count("}")
            continue
        brace_depth += line.count("{") - line.count("}")
        if brace_depth <= 0:
            in_reader = False
    out.append(line)

res = "\n".join(out) + "\n"
if res.count("{") != res.count("}"):
    raise SystemExit("Lỗi cân bằng dấu ngoặc {} trong gestures.lua!")
open(dst_file, "w", encoding="utf-8").write(res)
if removed:
    print("  -> Đã gỡ phím tắt góc gây bấm nhầm:", ", ".join(removed))
PY
    adb push "$merged_ges" /sdcard/koreader/settings/gestures.lua >/dev/null
    rm -f "$merged_ges"
  fi

  if [[ "$warm_translate" == "1" ]]; then
    echo "  -> Đang mở khóa ACTIVE & biên dịch tăng tốc (-m speed) Google Dịch..."
    adb shell "pm enable com.google.android.apps.translate >/dev/null 2>&1 || true; appops set com.google.android.apps.translate RUN_IN_BACKGROUND allow; appops set com.google.android.apps.translate RUN_ANY_IN_BACKGROUND allow; am set-standby-bucket com.google.android.apps.translate active; cmd package compile -m speed -f com.google.android.apps.translate" >/dev/null
  fi

  if [[ "$relaunch" == "1" ]]; then
    local lastfile=""
    lastfile="$(_boox_read_lastfile "${bdir}/settings.reader.lua" || true)"
    echo "=== [4/4] Mở lại KOReader ==="
    if [[ -n "$lastfile" ]]; then
      local file_uri
      file_uri="$(_boox_file_uri "$lastfile")"
      adb shell "am start --user 0 -n org.koreader.launcher/org.koreader.launcher.MainActivity -a android.intent.action.VIEW -t application/epub+zip -d '${file_uri}'" >/dev/null
    else
      adb shell "am start --user 0 -n org.koreader.launcher/org.koreader.launcher.MainActivity" >/dev/null
    fi
  else
    echo "=== [4/4] Hoàn tất (--no-relaunch) ==="
  fi
  echo "OK: Đã áp dụng preset từ ${preset_path}. (Hoàn tác: ./${SCRIPT_NAME} undo-ux)"
}

run_undo_ux() {
  ensure_adb
  local serial bdir
  serial="$(adb get-serialno | tr -d '\r')"
  bdir="${1:-}"
  if [[ -z "$bdir" ]]; then
    local latest_ptr="${BACKUP_ROOT}/.latest-ux-${serial}"
    if [[ ! -f "$latest_ptr" ]]; then
      echo "LỖI: Chưa tìm thấy bản sao lưu UX nào cho máy ${serial}."
      exit 1
    fi
    bdir="$(cat "$latest_ptr")"
  fi
  if [[ ! -d "$bdir" ]]; then
    echo "LỖI: Thư mục sao lưu không tồn tại: ${bdir}"
    exit 1
  fi

  echo "=== Đang hoàn tác cấu hình UX từ ${bdir} (không đụng sách hay highlight .sdr) ==="
  adb shell "am force-stop org.koreader.launcher" >/dev/null 2>&1 || true
  [[ -f "${bdir}/settings.reader.lua" ]] && adb push "${bdir}/settings.reader.lua" /sdcard/koreader/settings.reader.lua >/dev/null
  [[ -f "${bdir}/defaults.custom.lua" ]] && adb push "${bdir}/defaults.custom.lua" /sdcard/koreader/defaults.custom.lua >/dev/null
  [[ -f "${bdir}/gestures.lua" ]] && adb push "${bdir}/gestures.lua" /sdcard/koreader/settings/gestures.lua >/dev/null
  if [[ -f "${bdir}/2-boox-fix-highlight-draw.lua" ]]; then
    adb shell "mkdir -p /sdcard/koreader/patches" >/dev/null
    adb push "${bdir}/2-boox-fix-highlight-draw.lua" /sdcard/koreader/patches/2-boox-fix-highlight-draw.lua >/dev/null
  else
    adb shell "rm -f /sdcard/koreader/patches/2-boox-fix-highlight-draw.lua" >/dev/null 2>&1 || true
  fi
  echo "OK: Đã khôi phục cấu hình vuốt chạm & tô sáng cũ!"
}

run_verify_ux() {
  ensure_adb
  local preset_path="${TEMPLATE_UX_PRESET}"
  local test_book=""
  while [[ $# -gt 0 ]]; do
    case "$1" in
      --preset) preset_path="${2:-}"; shift 2 ;;
      --book)   test_book="${2:-}"; shift 2 ;;
      *) echo "Tùy chọn không hợp lệ cho verify-ux: $1"; usage; exit 1 ;;
    esac
  done

  local ts out_dir
  ts="$(date +%Y%m%d-%H%M%S)"
  out_dir="${BACKUP_ROOT}/ux-verify-${ts}"
  mkdir -p "$out_dir"

  adb pull /sdcard/koreader/settings.reader.lua "${out_dir}/live_settings.lua" >/dev/null
  if [[ -z "$test_book" ]]; then
    test_book="$(_boox_read_lastfile "${out_dir}/live_settings.lua" || true)"
  fi
  if [[ -z "$test_book" ]]; then
    echo "LỖI: Không xác định được sách đang mở (lastfile trống). Truyền --book \"/storage/.../sach.epub\"."
    exit 1
  fi

  local sdr_meta=""
  sdr_meta="${test_book%.*}.sdr/metadata.${test_book##*.}.lua"
  local meta_md5_before=""
  meta_md5_before="$(adb shell "md5sum \"${sdr_meta}\" 2>/dev/null || true" | awk '{print $1}' | tr -d '\r')"

  local dims w h
  dims="$(adb shell "wm size" | tr -d '\r' | awk -F': ' '/Physical size/ {print $2; exit}')"
  w="${dims%x*}"
  h="${dims#*x}"

  local file_uri
  file_uri="$(_boox_file_uri "$test_book")"
  echo "=== Đang chạy kiểm chứng 7 tình huống trên màn hình ${w}x${h} (kết quả lưu tại ${out_dir}) ==="

  _grab_png() {
    local name="$1"
    adb shell "screencap -p /data/local/tmp/_ux_v.png" >/dev/null 2>&1
    adb pull /data/local/tmp/_ux_v.png "${out_dir}/${name}.png" >/dev/null 2>&1
    adb shell "rm -f /data/local/tmp/_ux_v.png" >/dev/null 2>&1
  }

  # Reset sạch về trang hiện tại của sách (chưa có vết thử)
  adb shell "am force-stop org.koreader.launcher; cmd statusbar collapse >/dev/null 2>&1 || true"
  sleep 0.5
  adb shell "am start --user 0 -n org.koreader.launcher/org.koreader.launcher.MainActivity -a android.intent.action.VIEW -t application/epub+zip -d '${file_uri}'" >/dev/null
  sleep 3.5
  _grab_png "00_clean"

  # 1. Vuốt xuống ở vùng giữa trang (tránh hoàn toàn mép thông báo Boox) -> mở Menu KOReader (+ thanh AA dưới)
  adb shell "input swipe $((w * 50 / 100)) $((h * 30 / 100)) $((w * 50 / 100)) $((h * 58 / 100)) 250"
  sleep 1.1
  _grab_png "01_center_menu"
  adb shell "input tap $((w * 50 / 100)) $((h * 78 / 100))"
  sleep 0.7
  adb shell "input tap $((w * 50 / 100)) $((h * 20 / 100))"
  sleep 0.5

  # 2. Vuốt xuống sát mép trên-phải -> mở Menu máy Boox (Wi-Fi...)
  adb shell "input swipe $((w * 80 / 100)) 10 $((w * 80 / 100)) $((h * 32 / 100)) 250"
  sleep 1.1
  local sysui_after_tr=""
  sysui_after_tr="$(adb shell "dumpsys activity service com.android.systemui" 2>/dev/null | grep -m1 "expandedHeight=" | tr -d '\r' || true)"
  _grab_png "02_top_right_boox"
  adb shell "cmd statusbar collapse >/dev/null 2>&1 || true"
  sleep 0.8

  # 3. Vuốt lên ở vùng giữa trang -> mở bảng Cỡ chữ AA (tránh hoàn toàn mép dưới-phải BACK của Boox)
  adb shell "input swipe $((w * 50 / 100)) $((h * 70 / 100)) $((w * 50 / 100)) $((h * 40 / 100)) 250"
  sleep 1.1
  _grab_png "03_center_font"
  adb shell "input tap $((w * 50 / 100)) $((h * 20 / 100))"
  sleep 0.7

  # 3b. Vuốt lên ngay trên góc dưới-phải -> không được bật menu cỡ chữ KOReader (nhường hẳn cho Boox BACK)
  adb shell "input swipe $((w * 78 / 100)) $((h * 88 / 100)) $((w * 78 / 100)) $((h * 64 / 100)) 250"
  sleep 0.9
  _grab_png "03b_bottom_right_free"
  adb shell "input tap $((w * 50 / 100)) $((h * 20 / 100))" >/dev/null 2>&1 || true
  sleep 0.5

  # 4. Chạm góc dưới-trái / dưới-phải -> luôn lật trang, không bật nhầm menu
  adb shell "input tap $((w * 10 / 100)) $((h * 90 / 100))"
  sleep 0.7
  _grab_png "04a_corner_prev"
  adb shell "input tap $((w * 90 / 100)) $((h * 90 / 100))"
  sleep 0.8
  _grab_png "04b_corner_back"

  # Tự tìm 2 dòng chữ chưa tô sáng trên ĐÚNG trang hiện tại (04b_corner_back.png)
  local line_ys y_short y_slow
  line_ys="$(python3 - "${out_dir}/04b_corner_back.png" <<'PY'
import struct, sys, zlib

def read_png_gray(path):
    raw = open(path, "rb").read()
    pos = 8
    idat = bytearray()
    w = h = color_type = 0
    while pos < len(raw):
        ln = struct.unpack(">I", raw[pos:pos+4])[0]
        typ = raw[pos+4:pos+8]
        chunk = raw[pos+8:pos+8+ln]
        pos += 12 + ln
        if typ == b"IHDR":
            w, h, bd, color_type = struct.unpack(">IIBB", chunk[:10])
        elif typ == b"IDAT":
            idat.extend(chunk)
        elif typ == b"IEND":
            break
    bpp = {0: 1, 2: 3, 4: 2, 6: 4}.get(color_type, 4)
    data = zlib.decompress(bytes(idat))
    stride = w * bpp
    rows = []
    prev = bytearray(stride)
    idx = 0
    for _ in range(h):
        flt = data[idx]
        idx += 1
        row = bytearray(data[idx:idx+stride])
        idx += stride
        if flt == 1:
            for i in range(bpp, stride):
                row[i] = (row[i] + row[i-bpp]) & 0xff
        elif flt == 2:
            for i in range(stride):
                row[i] = (row[i] + prev[i]) & 0xff
        elif flt == 3:
            for i in range(stride):
                a = row[i-bpp] if i >= bpp else 0
                row[i] = (row[i] + ((a + prev[i]) >> 1)) & 0xff
        elif flt == 4:
            for i in range(stride):
                a = row[i-bpp] if i >= bpp else 0
                b = prev[i]
                c = prev[i-bpp] if i >= bpp else 0
                p = a + b - c
                pa, pb, pc = abs(p-a), abs(p-b), abs(p-c)
                pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                row[i] = (row[i] + pr) & 0xff
        prev = row
        # Sample grayscale across middle reading region
        step = 4
        xs = list(range(int(w * 0.14), int(w * 0.72), step))
        vals = [row[x*bpp] for x in xs]
        rows.append(vals)
    return w, h, rows

w, h, rows = read_png_gray(sys.argv[1])
bands = []
cur_band = []
for y in range(int(h * 0.12), int(h * 0.78)):
    vals = rows[y]
    dark = sum(1 for v in vals if v < 100)
    gray_bg = sum(1 for v in vals if 150 <= v <= 235)
    if dark >= max(6, len(vals) // 18) and gray_bg <= len(vals) // 6:
        if not cur_band or y - cur_band[-1][0] <= 4:
            cur_band.append((y, dark))
        else:
            bands.append(cur_band)
            cur_band = [(y, dark)]
if cur_band:
    bands.append(cur_band)
candidates = [max(b, key=lambda t: t[1])[0] for b in bands if len(b) >= 12]
if len(candidates) >= 2:
    print(f"{candidates[0]} {candidates[1]}")
elif len(candidates) == 1:
    print(f"{candidates[0]} {candidates[0]}")
else:
    print(f"{int(h*0.38)} {int(h*0.44)}")
PY
)"
  y_short="${line_ys% *}"
  y_slow="${line_ys#* }"

  # 5. Tô sáng ngắn: giữ 0,45s -> kéo qua 2-3 từ -> nhả tay
  adb shell "input motionevent DOWN $((w * 18 / 100)) ${y_short}; sleep 0.45; input motionevent MOVE $((w * 42 / 100)) ${y_short}; sleep 0.25; input motionevent UP $((w * 42 / 100)) ${y_short}"
  sleep 0.8
  _grab_png "05_short_highlight"

  # 6. Tô sáng chậm (~2s): giữ 0,45s -> kéo dài -> dừng nhẹ -> nhả tay
  adb shell "input motionevent DOWN $((w * 16 / 100)) ${y_slow}; sleep 0.45; input motionevent MOVE $((w * 35 / 100)) ${y_slow}; sleep 0.6; input motionevent MOVE $((w * 56 / 100)) ${y_slow}; sleep 0.6; input motionevent UP $((w * 56 / 100)) ${y_slow}"
  sleep 0.8
  _grab_png "06_slow_highlight"

  # Dọn sạch vết tô thử (chỉ ở RAM) trước khi kiểm tra MD5 metadata gốc trên ổ cứng
  adb shell "am force-stop org.koreader.launcher"
  sleep 0.5
  local meta_md5_after=""
  meta_md5_after="$(adb shell "md5sum \"${sdr_meta}\" 2>/dev/null || true" | awk '{print $1}' | tr -d '\r')"

  # 7. Kiểm tra nút Quay lại thoát thẳng khỏi sách về Thư viện Boox
  adb shell "am start --user 0 -n org.koreader.launcher/org.koreader.launcher.MainActivity -a android.intent.action.VIEW -t application/epub+zip -d '${file_uri}'" >/dev/null
  sleep 3.0
  adb shell "input keyevent KEYCODE_BACK"
  sleep 1.2
  local top_after_back=""
  top_after_back="$(adb shell "dumpsys activity activities 2>/dev/null | grep -m1 'mResumedActivity'" | tr -d '\r' || true)"

  python3 - "$preset_path" "$out_dir" "$meta_md5_before" "$meta_md5_after" "$sysui_after_tr" "$top_after_back" <<'PY'
import json, os, re, struct, sys, zlib

preset_path, out_dir, md5_b, md5_a, sysui_tr, top_back = sys.argv[1:7]
preset = json.load(open(preset_path, "r", encoding="utf-8"))
expected = preset["koreader_settings"]
live_lua = open(os.path.join(out_dir, "live_settings.lua"), "r", encoding="utf-8", errors="replace").read()

def get_lua_val(k):
    m = re.search(rf'    \["{re.escape(k)}"\]\s*=\s*([^,\n]+)', live_lua)
    return m.group(1).strip().strip('"') if m else None

def png_gray(path):
    raw = open(path, "rb").read()
    pos = 8
    idat = bytearray()
    w = h = color_type = 0
    while pos < len(raw):
        ln = struct.unpack(">I", raw[pos:pos+4])[0]
        typ = raw[pos+4:pos+8]
        chunk = raw[pos+8:pos+8+ln]
        pos += 12 + ln
        if typ == b"IHDR":
            w, h, bd, color_type = struct.unpack(">IIBB", chunk[:10])
        elif typ == b"IDAT":
            idat.extend(chunk)
        elif typ == b"IEND":
            break
    bpp = {0: 1, 2: 3, 4: 2, 6: 4}.get(color_type, 4)
    data = zlib.decompress(bytes(idat))
    stride = w * bpp
    prev = bytearray(stride)
    rows = []
    idx = 0
    for _ in range(h):
        flt = data[idx]; idx += 1
        row = bytearray(data[idx:idx+stride]); idx += stride
        if flt == 1:
            for i in range(bpp, stride): row[i] = (row[i] + row[i-bpp]) & 0xff
        elif flt == 2:
            for i in range(stride): row[i] = (row[i] + prev[i]) & 0xff
        elif flt == 3:
            for i in range(stride):
                a = row[i-bpp] if i >= bpp else 0
                row[i] = (row[i] + ((a + prev[i]) >> 1)) & 0xff
        elif flt == 4:
            for i in range(stride):
                a = row[i-bpp] if i >= bpp else 0
                b = prev[i]; c = prev[i-bpp] if i >= bpp else 0
                p = a + b - c
                pa, pb, pc = abs(p-a), abs(p-b), abs(p-c)
                pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                row[i] = (row[i] + pr) & 0xff
        prev = row
        rows.append(row[::bpp])
    return w, h, rows

def diff_pct(p1, p2, y0_frac=0.0, y1_frac=1.0):
    w, h, r1 = png_gray(p1)
    _, _, r2 = png_gray(p2)
    y0, y1 = int(h * y0_frac), int(h * y1_frac)
    changed = total = 0
    for y in range(y0, y1, 4):
        a, b = r1[y], r2[y]
        for x in range(0, w, 4):
            total += 1
            if abs(a[x] - b[x]) > 8:
                changed += 1
    return round(100.0 * changed / max(1, total), 2)

def p(name): return os.path.join(out_dir, f"{name}.png")

mismatches = {}
for k, v in expected.items():
    exp_s = ("true" if v else "false") if isinstance(v, bool) else str(v)
    got_s = get_lua_val(k)
    if got_s != exp_s:
        mismatches[k] = {"expected": exp_s, "actual": got_s}

expect_both_menus = bool(expected.get("show_bottom_menu"))
cm_top = diff_pct(p("00_clean"), p("01_center_menu"), 0.0, 0.45)
cm_bot = diff_pct(p("00_clean"), p("01_center_menu"), 0.80, 0.96)
tr_diff = diff_pct(p("00_clean"), p("02_top_right_boox"), 0.0, 0.80)
cf_bot = diff_pct(p("00_clean"), p("03_center_font"), 0.72, 0.98)
cf_top = diff_pct(p("00_clean"), p("03_center_font"), 0.0, 0.40)
br_free_bot = diff_pct(p("00_clean"), p("03b_bottom_right_free"), 0.72, 0.98)
br_free_top = diff_pct(p("00_clean"), p("03b_bottom_right_free"), 0.0, 0.40)
c_prev = diff_pct(p("00_clean"), p("04a_corner_prev"), 0.05, 0.90)
c_back = diff_pct(p("00_clean"), p("04b_corner_back"), 0.05, 0.90)
hl_s = diff_pct(p("04b_corner_back"), p("05_short_highlight"), 0.10, 0.82)
hl_slow_delta = diff_pct(p("05_short_highlight"), p("06_slow_highlight"), 0.10, 0.82)

# Check if giant popup appeared in test 5/6 (popup changes >18% of page area)
tr_expanded = False
m_exp = re.search(r"expandedHeight=([0-9]+)", sysui_tr or "")
if m_exp and int(m_exp.group(1)) > 0:
    tr_expanded = True

cm_ok = (cm_top > 5.0 and cm_bot > 5.0) if expect_both_menus else (cm_top > 5.0 and cm_bot < 2.0)
cm_name = "center_menu_both" if expect_both_menus else "center_menu_only"

results = [
    ("preset_keys", len(mismatches) == 0, f"mismatches={mismatches}"),
    (cm_name, cm_ok, f"top_diff={cm_top}% bot_diff={cm_bot}%"),
    ("top_right_boox_cc", tr_diff > 5.0 and tr_expanded, f"diff={tr_diff}% {sysui_tr}"),
    ("center_font_only", cf_bot > 5.0 and cf_top < 2.0, f"bot_diff={cf_bot}% top_diff={cf_top}%"),
    ("bottom_right_no_font", br_free_bot < 2.0 and br_free_top < 2.0, f"bot_diff={br_free_bot}% top_diff={br_free_top}%"),
    ("corner_taps_turn_page", c_prev > 3.0 and c_back < 1.0, f"prev_diff={c_prev}% return_diff={c_back}%"),
    ("short_highlight_saved", 0.3 < hl_s < 18.0, f"diff={hl_s}%"),
    ("slow_highlight_saved", 0.3 < hl_slow_delta < 18.0, f"delta={hl_slow_delta}%"),
    ("back_exits_to_boox", "com.onyx/" in top_back, top_back),
    ("metadata_untouched", md5_b == md5_a, f"before={md5_b} after={md5_a}"),
]

summary = {"results": [{"check": n, "pass": ok, "detail": d} for n, ok, d in results]}
open(os.path.join(out_dir, "summary.json"), "w", encoding="utf-8").write(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")

all_ok = True
for n, ok, d in results:
    mark = "PASS" if ok else "FAIL"
    print(f"  [{mark}] {n:<24} {d}")
    if not ok:
        all_ok = False
print(f"Artifacts: {out_dir}")
sys.exit(0 if all_ok else 1)
PY
}

cmd="${1:-}"
shift || true
case "$cmd" in
  audit)          run_audit ;;
  apply)          run_apply "$@" ;;
  apply-ux)       run_apply_ux "$@" ;;
  undo-ux)        run_undo_ux "$@" ;;
  verify-ux)      run_verify_ux "$@" ;;
  highlights)     run_highlights "$@" ;;
  push-book)      run_push_book "$@" ;;
  sync-books)     run_sync_books "$@" ;;
  rescan-library) run_rescan_library ;;
  restore)        run_restore ;;
  -h|--help|"")   usage ;;
  *) echo "Lệnh không hợp lệ: $cmd"; usage; exit 1 ;;
esac
