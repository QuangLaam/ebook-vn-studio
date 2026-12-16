#!/usr/bin/env bash
# boox-optimize.sh — Cross-Platform (macOS & Linux/WSL) ADB Optimizer, KOReader & Anh-Viet Dictionary Installer for Onyx Boox E-Readers
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SCRIPT_NAME="$(basename "${BASH_SOURCE[0]}")"
SKILL_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
REPO_ROOT="$(cd "${SKILL_DIR}/../.." && pwd)"

TEMPLATE_LUA="${SKILL_DIR}/templates/settings.reader.lua"
TEMPLATE_DEFAULTS_LUA="${SKILL_DIR}/templates/defaults.custom.lua"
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
  highlights     Trích xuất toàn bộ Highlight & Ghi chú từ các sách trên KOReader ra file Markdown (.md)
  push-book      Chép file sách (.epub/.pdf) lên Boox (chống trùng MD5, dọn cr3cache cũ, tự quét lại Thư viện Boox)
  sync-books     Chép hàng loạt nhiều file sách lên Boox (lọc trùng MD5) và tự động quét lại Thư viện Boox 1 lần
  rescan-library Kích hoạt tự động "Quét lại thư viện" + "Quét bìa sách" trên Boox OS 4.x để sách adb push hiện ngay
  restore        Khôi phục 100% các gói đã đóng băng và quyền chạy nền về mặc định

Options for 'apply':
  --disable-gms            Đóng băng thêm Google Play Services & CH Play (chỉ dùng khi thuần đọc sách offline)
  --reset-koreader-config  Ghi đè lại file settings.reader.lua & defaults.custom.lua chuẩn Tiếng Việt / Noto Serif
  --refresh-cache          Tải bản KOReader, Từ điển Anh-Việt & Onyx Progress Sync mới nhất từ GitHub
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

  adb shell "mkdir -p /sdcard/koreader/data/dict/tudien-en-vi /sdcard/dicts/TuDien-Anh-Viet /sdcard/koreader/plugins/offlinetranslate.koplugin /sdcard/koreader/plugins/onyxbooxsync.koplugin"
  local f
  for f in "${CACHE_DIR}/dict_extracted/"*; do
    adb push "$f" /sdcard/koreader/data/dict/tudien-en-vi/ >/dev/null
    adb push "$f" /sdcard/dicts/TuDien-Anh-Viet/ >/dev/null
  done
  adb push "${TEMPLATE_OFFLINE_PLUGIN}/_meta.lua" /sdcard/koreader/plugins/offlinetranslate.koplugin/ >/dev/null
  adb push "${TEMPLATE_OFFLINE_PLUGIN}/main.lua" /sdcard/koreader/plugins/offlinetranslate.koplugin/ >/dev/null
  adb push "${CACHE_ONYXSYNC_PLUGIN}/_meta.lua" /sdcard/koreader/plugins/onyxbooxsync.koplugin/ >/dev/null
  adb push "${CACHE_ONYXSYNC_PLUGIN}/main.lua" /sdcard/koreader/plugins/onyxbooxsync.koplugin/ >/dev/null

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
  # KOReader cr3cache uses sanitized first chars + .ext.<hash>.cr3; require >= 6 chars to avoid broad globs
  local cr3_prefix
  cr3_prefix="$(printf '%s' "$stem" | sed -E 's/[^A-Za-z0-9._-]+/_/g' | cut -c1-12)"

  echo "=== Đang dừng KOReader & dọn đúng cr3cache cũ (giữ nguyên .sdr tiến độ & highlight) ==="
  adb shell "am force-stop org.koreader.launcher.fdroid 2>/dev/null || true; am force-stop org.koreader.launcher 2>/dev/null || true"
  if [[ "${#cr3_prefix}" -ge 6 ]]; then
    adb shell "find /sdcard/koreader/cache/cr3cache -maxdepth 1 -type f -name '${cr3_prefix}*.${ext}.*.cr3' -delete 2>/dev/null || true"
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
  if [[ $# -eq 0 ]]; then
    echo "LỖI: Cần truyền ít nhất 1 file sách (.epub/.pdf). Ví dụ: ${SCRIPT_NAME} sync-books book1.epub book2.epub"
    exit 1
  fi
  local f
  for f in "$@"; do
    run_push_book "$f" --no-rescan
  done
  run_rescan_library
}

cmd="${1:-}"
shift || true
case "$cmd" in
  audit)          run_audit ;;
  apply)          run_apply "$@" ;;
  highlights)     run_highlights "$@" ;;
  push-book)      run_push_book "$@" ;;
  sync-books)     run_sync_books "$@" ;;
  rescan-library) run_rescan_library ;;
  restore)        run_restore ;;
  -h|--help|"")   usage ;;
  *) echo "Lệnh không hợp lệ: $cmd"; usage; exit 1 ;;
esac
