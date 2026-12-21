---
name: boox-ereader-optimizer
description: >-
  Tối ưu tốc độ máy đọc sách Onyx Boox (Go 6, Poke, Page, Leaf, Palma...) qua ADB từ macOS hoặc Linux/WSL,
  chẩn đoán nghẽn RAM/ZRAM, khóa tiến trình chạy ngầm an toàn cho Boox OS 4.x, cài đặt & cấu hình
  trình đọc sách siêu nhẹ KOReader (giao diện Tiếng Việt, font Noto Serif nét sâu trên E-Ink),
  tích hợp Từ điển Anh-Việt StarDict 235.561 từ offline, dịch đoạn văn tự động 1 chạm không giới hạn,
  đồng bộ tiến độ đọc về Thư viện Boox và trích xuất Highlight ra Markdown.
  Kích hoạt khi người dùng muốn tối ưu máy đọc sách Boox bị chậm, cài KOReader, cài từ điển dịch
  cho máy Boox, rút highlight, hoặc khôi phục cài đặt ADB trên máy Boox.
---

# Boox E-Reader Optimizer & KOReader Vietnamese Kit (`boox-ereader-optimizer`)

Quy trình chuẩn hóa đa nền tảng (macOS & Linux/WSL) để tối ưu máy đọc sách Onyx Boox RAM thấp (như Boox Go 6 2GB RAM) qua cáp USB-C mà không cần root và có thể hoàn tác 100%.

## Quy tắc an toàn bắt buộc trên Boox OS 4.x (Lessons Learned)

1. **Tuyệt đối KHÔNG đóng băng `com.onyx.android.ksync`**: Trên Firmware 4.x, tab `Thư viện` (`com.onyx`) truy vấn `KSyncRecordContentProvider` của `ksync` để tải danh sách sách. Tắt gói này sẽ làm kệ sách báo *"Không có sách"* dù file sách trong `/sdcard/Books` vẫn còn nguyên.
2. **Tuyệt đối KHÔNG `pm disable-user` và KHÔNG khóa `RUN_ANY_IN_BACKGROUND ignore` đối với `com.onyx.kreader` (NeoReader)**: Thư viện chính của Boox gọi dịch vụ quét metadata chạy nền của `kreader` để tự động thêm sách mới và trích xuất ảnh bìa lên kệ `Thư viện`. Chỉ cần đặt **KOReader** làm trình đọc mặc định (`Mở bằng → KOReader → Đặt làm mặc định`) và `am force-stop com.onyx.kreader` là giao diện đọc ~389 MB của NeoReader sẽ không bao giờ mở, nhưng kệ sách chính của Boox vẫn tự nhận sách mới mượt mà.
3. **Luôn dùng `--user 0` khi gọi `am start` trên Boox OS 4.x**: Ví dụ `adb shell am start --user 0 -n org.koreader.launcher/org.koreader.launcher.MainActivity`.
4. **Cách bật Gỡ lỗi USB trên Boox OS 4.x tiếng Việt**: Vào tab **Ứng dụng** (biểu tượng thứ 4 dưới đáy) → chạm menu **3 gạch ngang (`≡`)** góc trên phải → **Quản lý ứng dụng** → bật **Chế độ gỡ lỗi USB** (hoặc mở *Thông tin ứng dụng → Hiển thị hệ thống → Cài đặt → Mở → Giới thiệu về máy tính bảng → chạm 7 lần Số bản dựng*).
5. **Highlight 1 chạm không nhầm lẫn & Dịch đoạn văn 100% Offline (`offlinetranslate.koplugin`)**:
   - Preset chuẩn đặt `default_highlight_action = "highlight"`, `highlight_dialog_position = "gesture"` (hộp thoại tự né lên/xuống khỏi đoạn bôi đen), `highlight_long_hold_threshold_s = 1.5`, và `boox_single_word_show_menu = true`: kéo bôi đen 2+ từ là **Highlight ngay 1 chạm**; chạm vào đoạn đã highlight (hoặc chạm giữ 1 từ đơn) để mở **menu chọn gọn (Đánh dấu / Ghi chú / Dịch / Từ điển)** tránh nhảy nhầm từ điển Anh–Việt khi đọc sách Tiếng Việt.
   - Plugin [offlinetranslate.koplugin](./templates/offlinetranslate.koplugin/main.lua) tự động kiểm tra trạng thái mạng: khi bật Wi-Fi thì dùng hộp dịch nội bộ KOReader; khi tắt Wi-Fi thì **đóng sạch hộp thoại & vùng chọn KOReader (`ui.highlight:onClose()`)** trước khi chuyển đoạn bôi đen sang thẻ nổi **Google Dịch (`ACTION_PROCESS_TEXT`)** dùng gói Tiếng Việt Offline đã tải sẵn (không bị chồng đè popup hay kẹt vùng chọn).
   - Lưu ý mở ứng dụng **Dịch** 1 lần để tải gói **Tiếng Việt ngoại tuyến**, chọn cố định ngôn ngữ nguồn **`Anh` → `Việt`** trên thẻ dịch nổi (không để *Phát hiện ngôn ngữ* khi tắt mạng), và nhấn giữ biểu tượng **Dịch** / **KOReader** / **Onyx Sync** trong tab `Ứng dụng` chọn **Unfreeze** để Boox không tự đóng băng lại. Không khóa chạy nền `com.google.android.apps.translate` để tránh lag khởi động nguội mỗi lần dịch offline.
6. **Đồng bộ tiến độ đọc về Thư viện Boox & Hiển thị kệ sách (`onyxbooxsync`)**:
   - Script `apply` tự tải và cài đặt `onyx-sync.apk` + plugin `onyxbooxsync.koplugin` (từ `Tukks/onyxbooxsync.koplugin`), cấp quyền `MANAGE_EXTERNAL_STORAGE` và đánh thức app một lần để đồng bộ `% tiến độ` và `lastAccess` từ KOReader sang `Thư viện` chính của Boox.
   - Trên tab `Thư viện`, hướng dẫn người dùng: bấm menu `≡` → `Quét` → **`Quét lại thư viện`** (nạp sách mới) rồi **`Quét bìa sách`** (bung ảnh bìa); vào `Cài đặt thư viện` đổi `Tiêu đề sách` thành hiển thị theo **Tiêu đề sách**; chuyển kệ sang **Chế độ Danh sách**; và trong `Lọc và Phân loại` chọn sắp xếp theo **Thời gian đọc** (giảm dần) để sách đang đọc luôn hiện đầu tiên.
7. **Bắt buộc chạy `rescan-library` sau mọi lần chép sách qua `adb push` (Root Cause Boox OS 4.x):**
   - `adb push` và broadcast `MEDIA_SCANNER_SCAN_FILE` chỉ cập nhật Android `MediaProvider`, **KHÔNG** kích hoạt `LibraryRebuildAction` của Boox `com.onyx` nên sách mới chép sẽ ẩn khỏi tab `Thư viện` chính (chỉ thấy trong chế độ Thư mục). Ngoài ra `Quét bìa sách` chỉ quét ảnh bìa cho sách đã có sẵn trong DB.
   - Luôn chép sách qua `./scripts/boox-optimize.sh push-book` (hoặc `sync-books` khi chép nhiều cuốn), script đã tích hợp sẵn lọc trùng MD5 và tự động chạy `rescan-library` (`Quét lại thư viện` + `Quét bìa sách`) để sách mới hiện ngay lên kệ `Thư viện`.
8. **Ranh giới cử chỉ Boox OS vs KOReader & Gói preset vuốt chạm/tô sáng (`boox-ux.preset.json`):**
   - Mọi thông số hay chỉnh (vùng vuốt `defaults.custom.lua`, độ trễ giữ bắt chữ đầu `ges_hold_interval_ms = 300`, ngưỡng giữ bật menu `highlight_long_hold_threshold_s = 4`, `activate_menu = "swipe"`, `show_bottom_menu = true`, `config_panel_index = 4`, `back_in_reader = "default"`, `back_to_exit = "always"`, gỡ phím tắt góc gây bấm nhầm `clear_reader_corner_taps`) nằm gọn tại [boox-ux.preset.json](./templates/boox-ux.preset.json) và [defaults.custom.lua](./templates/defaults.custom.lua).
   - **Bản vá chống ẩn highlight, giữ dấu câu & chọn nguyên câu ([2-boox-fix-highlight-draw.lua](./templates/patches/2-boox-fix-highlight-draw.lua)):** (1) Bỏ `break` sớm trong `ReaderView:drawXPointerSavedHighlight` để highlight mới không bao giờ ẩn; (2) Chạm nhẹ nút 3 (`▒☓◁`) / 4 (`▒▒▷`) tự dừng giữ dấu câu (`boox_highlight_keep_punctuation = true`); (3) **Nhấn giữ nút 1 (`◁▒▒`) / 4 (`▒▒▷`)** tự mở rộng tới **đầu câu / cuối câu** hiện tại (giữ lần 2 lấn sang câu kề bên, `boox_highlight_hold_sentence = true`). `apply`/`apply-ux` tự cài, `undo-ux` tự hoàn tác.
   - **Ranh giới nền tảng:** Mép sát đỉnh trên-trái (`~83px` / `~1cm` trên Boox Go 6) thuộc bảng Thông báo của Boox OS; mép trên-phải giữ nguyên cho Menu máy Boox (Wi-Fi, đèn nền, E-Ink). Toàn bộ mép đáy (`~78px` khi vuốt lên; riêng `gestures_bottom_right` tại `x=715..1044, y=1370..1448` là **nút Quay lại hệ thống của Boox OS**) phải để trống. Do đó **cả Menu KOReader lẫn thanh Cỡ chữ (`AA`)** đều đặt gọn ở **vùng giữa trang** (`DTAP_ZONE_CONFIG`: `x: 0.2..0.64, y: 0.2..0.75`, tránh hoàn toàn `x >= 0.667` của Boox BACK): vuốt xuống mở cả menu trên + thanh `AA` dưới, vuốt lên mở nhanh riêng thanh `AA`, góc dưới-phải bỏ trống hẳn để không bao giờ thoát nhầm ra thư viện.
   - **Sau khi Google Dịch tự cập nhật từ CH Play:** Chạy `apply-ux --warm-translate` để mở lại mức `ACTIVE` và biên dịch tăng tốc (`-m speed`).

## Các lệnh thực thi chuẩn

Sử dụng script đa nền tảng tại [boox-optimize.sh](./scripts/boox-optimize.sh) (tự động tải & lưu cache KOReader, Từ điển Anh–Việt và Onyx Progress Sync vào `<repo_root>/workspace/boox-cache/`):

1. **Chẩn đoán chỉ đọc & sao lưu trước khi can thiệp:**
   ```bash
   ./scripts/boox-optimize.sh audit
   ```
2. **Tối ưu trọn gói (Giữ CH Play + Dừng NeoReader + Cài KOReader + Từ điển 235k từ + Dịch Offline + Đồng bộ Thư viện):**
   ```bash
   ./scripts/boox-optimize.sh apply
   ```
   *Tùy chọn mở rộng:*
   - `--reset-koreader-config`: Ghi đè lại cấu hình chuẩn [settings.reader.lua](./templates/settings.reader.lua) và [defaults.custom.lua](./templates/defaults.custom.lua).
   - `--refresh-cache`: Tự tải bản KOReader ARM64, từ điển `redphx/tudien` và `Tukks/onyxbooxsync.koplugin` mới nhất từ GitHub.
   - `--disable-gms`: Đóng băng thêm Google Play Services & CH Play cho máy chỉ đọc thuần offline.
3. **Đổi nhanh / Hoàn tác / Kiểm chứng thao tác vuốt chạm & tô sáng:**
   ```bash
   ./scripts/boox-optimize.sh apply-ux --warm-translate   # Tự sao lưu & áp dụng preset (không mất setting cá nhân)
   ./scripts/boox-optimize.sh verify-ux                   # Chạy 7 tình huống thật, tự dọn vết thử & check MD5 gốc
   ./scripts/boox-optimize.sh undo-ux                     # Hoàn tác tức thì về bản trước lần apply-ux gần nhất
   ```
4. **Chép sách chống trùng & tự động cập nhật Thư viện Boox (không bao giờ bị ẩn sách mới):**
   ```bash
   ./scripts/boox-optimize.sh push-book "/duong/dan/sach.epub"
   # Hoặc chép hàng loạt nhiều cuốn rồi quét lại Thư viện 1 lần:
   ./scripts/boox-optimize.sh sync-books "/duong/dan/sach1.epub" "/duong/dan/sach2.epub"
   # Hoặc chỉ kích hoạt quét lại Thư viện Boox:
   ./scripts/boox-optimize.sh rescan-library
   ```
4. **Trích xuất toàn bộ Highlight & Ghi chú ra file Markdown:**
   ```bash
   ./scripts/boox-optimize.sh highlights
   ```
   *(Kết quả từng cuốn sách và file tổng hợp `ALL-HIGHLIGHTS.md` được xuất ra `<repo_root>/workspace/boox-highlights/`).*
4. **Hoàn tác 100% về nguyên trạng xuất xưởng:**
   ```bash
   ./scripts/boox-optimize.sh restore
   ```

## Kiểm chứng sau khi chạy (`Verification Gate`)

- Kiểm tra `dumpsys meminfo`: xác nhận `com.onyx.kreader` và `com.android.vending` không còn chiếm RAM nền, `org.koreader.launcher` hoạt động ổn định (~80–90 MB PSS).
- Mở thử sách từ `Thư viện` chính bằng KOReader để xác nhận: chạm giữa màn hình mở thanh cỡ chữ không bị `BOOX EinkWise` che, chạm giữ 1 từ hiện nghĩa `TuDien-Anh-Viet` offline, kéo bôi đen cả câu tự động dịch sang Tiếng Việt cả khi bật và tắt Wi-Fi.
