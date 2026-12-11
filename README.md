# `ebook-vn-studio` — Bộ Công Cụ Ebook Tiếng Việt & Tối Ưu Máy Đọc Sách Onyx Boox

Kho công cụ mã nguồn mở **2 trong 1** dành cho người đọc sách tiếng Việt và tiếng Anh, chạy cục bộ qua USB/CLI và đi kèm sẵn các **AI Agent Skills (`SKILL.md`)**. Bạn có thể sử dụng **độc lập hoàn toàn** một trong hai nhánh dưới đây:

<p align="center">
  <img src="docs/images/cover.png" alt="ebook-vn-studio — Calibre Design 101 & Onyx Boox Go 6 Studio Showcase" width="840">
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-202020?style=flat-square&labelColor=202020&color=444444" alt="MIT License"></a>
  <img src="https://img.shields.io/badge/Calibre_Plugin-Design_101_v2.1-202020?style=flat-square&labelColor=202020&color=444444" alt="Calibre Design 101">
  <img src="https://img.shields.io/badge/Onyx_Boox-Go_6_%C2%B7_KOReader_88MB-202020?style=flat-square&labelColor=202020&color=444444" alt="Onyx Boox Go 6">
  <img src="https://img.shields.io/badge/QA_Engine-9_Hard_Gates_%C2%B7_100%25_Offline-202020?style=flat-square&labelColor=202020&color=444444" alt="9 Hard Gates Offline">
  <img src="https://img.shields.io/badge/Antigravity_%C2%B7_Claude_Code_%C2%B7_Codex_%C2%B7_Cursor-skill-202020?style=flat-square&labelColor=202020&color=444444" alt="Compatible agents">
</p>

```
                         ebook-vn-studio
                                │
        ┌───────────────────────┴───────────────────────┐
        ▼                                               ▼
🚪 LỐI VÀO 1: TỐI ƯU BOOX GO 6                 🚪 LỐI VÀO 2: CHẾ BẢN EBOOK CALIBRE
   (Không cần cài Calibre)                        (Dịch & Dàn trang EPUB v2.0)
• Giảm RAM đọc sách: 505MB -> 88MB             • Vá Ebook Translator (DP Alignment)
• KOReader + Từ điển Anh-Việt 235k             • Dàn trang Design 101 (Fiction/Non-fiction)
• Dịch đoạn văn 100% Offline (0đ)              • Đối chiếu 1-1 Sách gốc <-> Sách dịch
• Đồng bộ tiến độ về Thư viện Boox             • Xuất lại từ Cache (0đ) & 9 cổng QA
• Rút Highlight ra Markdown (.md)              • Chống mã độc & ảnh bị cắt lát
```

---

## 🚪 Lối vào 1: Tối ưu Máy đọc sách Onyx Boox Go 6 / Boox OS 4.x *(Không cần Calibre)*

Dành cho người dùng **Boox Go 6 (2GB RAM)** hoặc các dòng Boox OS 3.5–4.x bị chậm, lag, hoặc muốn đọc sách tiếng Anh có từ điển + dịch đoạn văn miễn phí kể cả khi tắt Wi-Fi.

### Giải quyết triệt để 4 vấn đề thực tế
1. **Nhẹ máy vượt trội:** Đóng băng an toàn 18 dịch vụ thừa, chặn chạy ngầm trình duyệt/CH Play, dừng trình đọc NeoReader nặng (~505 MB RAM) mà vẫn giữ nguyên `Thư viện` chính kèm ảnh bìa, nâng RAM khả dụng lên **~769 MB**.
2. **Đọc & dịch Tiếng Anh 0đ, 0 giới hạn 500 từ/ngày:** Cài sẵn **KOReader** (chỉ ~88 MB RAM, font `Noto Serif` sắc nét, chạm giữa trang chỉnh cỡ chữ không bị `BOOX EinkWise` che), tích hợp **Từ điển Anh–Việt 235.561 từ offline** và plugin **`offlinetranslate.koplugin`** tự động dịch cả đoạn văn qua Google Dịch Offline khi tắt Wi-Fi.
3. **Đồng bộ mượt với `Thư viện` chính:** Tích hợp **`Onyx Progress Sync`** đẩy `% tiến độ đọc` từ KOReader ra thẳng `Thư viện` của Boox để sắp xếp sách đang đọc lên đầu.
4. **Rút Highlight siêu gọn:** 1 lệnh kéo toàn bộ tô sáng & ghi chú từ Bộ nhớ trong + Thẻ nhớ xuất ra file Markdown (`.md`) sạch đẹp cho Obsidian / Notion / NotebookLM.

### Chạy ngay với 1 lệnh (macOS & Linux/WSL)
> Yêu cầu: Bật **Chế độ gỡ lỗi USB** trên Boox (`Ứng dụng → ≡ → Quản lý ứng dụng → Chế độ gỡ lỗi USB`), cắm cáp USB-C truyền dữ liệu và bấm **Cho phép**.

```bash
git clone https://github.com/QuangLaam/ebook-vn-studio.git
cd ebook-vn-studio

# Cài đặt trọn gói A -> Z (tự tải KOReader, Từ điển 235k & Onyx Sync chính chủ)
./skills/boox-ereader-optimizer/scripts/boox-optimize.sh apply

# Rút toàn bộ Highlight & Ghi chú ra file Markdown (.md)
./skills/boox-ereader-optimizer/scripts/boox-optimize.sh highlights

# Hoàn tác 100% về nguyên trạng ban đầu nếu cần
./skills/boox-ereader-optimizer/scripts/boox-optimize.sh restore
```

👉 Xem hướng dẫn chi tiết từng bước trên màn hình Boox tại: **[docs/boox-ereader-workflow.md](docs/boox-ereader-workflow.md)**

---

## 🚪 Lối vào 2: Dịch & Chế bản EPUB Tiếng Việt chuẩn Design 101 trên Calibre (`v2.1`)

Dành cho người muốn tự dịch sách tiếng Anh bằng **Calibre + Ebook Translator** và hậu kỳ ra file `.epub` chất lượng sách xuất bản cho **Apple Books (iPad)** và **Máy đọc sách E-Ink**.

### Thành phần chính trong `kit/` *(100% chạy offline qua `calibre-debug`)*
* `security.py` — Chống Zip-Slip, chống XXE, quét bỏ `<script>` / `<iframe>` / `on*=` / tracker.
* `doctor_and_patch.py` — Kiểm tra và tự vá lại `Ebook Translator.zip` + cài đặt gốc Calibre (giữ nguyên `api_keys` và `[BOOK CONTEXT]`).
* `book_profile.py` — **Cổng tiền dịch Book Voice & Pronoun Card:** quét toàn sách offline (thể loại, ngôi xưng, hội thoại) và sinh thẻ `[BOOK CONTEXT]` 4 dòng khóa giọng văn & xưng hô toàn cục cho các chunk song song.
* `extract_glossary.py` & `assets/domain_glossary_vi.txt` — **Cổng tiền dịch Glossary-First bắt buộc:** tự động khớp thuật ngữ chuyên ngành Anh–Việt gọn sạch (không lặp ngoặc đơn, xếp dài trước–ngắn sau an toàn `str.replace()`) và xuất ra `glossary.txt` của Calibre trước khi dịch.
* `audit_exceptions.py` — **Exception-Only Bilingual Audit:** rà soát offline theo rủi ro (`P0_CRITICAL` / `P1_HIGH` / `P2_POLISH`) khoanh đúng chương nghi tóm tắt, rớt số liệu, lặp ngoặc tiếng Anh, ổ *translationese* và trôi biến thể thuật ngữ.
* `rebuild_from_cache.py` — Xuất bản Chỉ Tiếng Việt hoặc Song ngữ từ SQLite cache (0đ API).
* `heal_images.py` — Phát hiện nét mực & ghép ảnh minh họa bị cắt lát + CSS chống tràn.
* `polish_typography.py` — Dàn trang **Design 101** (`fiction` / `nonfiction`), tỷ lệ chữ `1.25`, Gestalt Proximity, chuẩn Unicode NFC, gắn `\u00A0`, xóa màu cứng đen/trắng cho Dark/Sepia Mode.
* `fix_toc.py` — Kiểm tra và sửa Mục Lục (`toc.ncx` + EPUB3 nav + link nội bộ).
* `compare_books.py` — Đối chiếu 1-1 Sách gốc (`.epub`/`.pdf`) ↔ Sách dịch theo 4 chiều (Mục lục, Mạch văn, Đánh số/Số liệu, Dấu câu/Hộp thoại).
* `epub_gate.py` & `pipeline.py` — Chạy toàn trình và chấm điểm **9 cổng chất lượng**.

👉 Xem các lệnh thực thi chi tiết tại: **[docs/ebook-workflow.md](docs/ebook-workflow.md)**

---

## 🤖 Cài đặt làm AI Agent Skills (Antigravity / Claude Code / Cursor / Gemini CLI)

Kho chứa sẵn 2 Skill chuẩn tại `skills/`:
* `skills/boox-ereader-optimizer/` — Tối ưu máy đọc sách Boox & rút Highlight qua ADB.
* `skills/ebook-vn-studio/` — Chế bản, sửa lỗi, đối chiếu và kiểm định EPUB tiếng Việt.

Ví dụ cài nhanh cho Antigravity trên macOS/Linux:
```bash
mkdir -p ~/.gemini/config/skills
ln -sfn "$(pwd)/skills/boox-ereader-optimizer" ~/.gemini/config/skills/boox-ereader-optimizer
ln -sfn "$(pwd)/skills/ebook-vn-studio" ~/.gemini/config/skills/ebook-vn-studio
```

---

## 🛡️ Bảo mật & Ghi công nguồn mở (Credits)

* **An toàn kho mã nguồn:** `.gitignore` và `.githooks/pre-commit` tự động chặn tuyệt đối việc commit file sách (`.epub`, `.pdf`, `.mobi`), database (`.sqlite3`), gói `.apk`/`.zip`/`.dz` và khóa API.
* **Ghi công dự án nguồn mở:** Repo này không phân phối lại tệp nhị phân bên thứ ba; script `boox-optimize.sh` tải trực tiếp từ các trang phát hành chính chủ:
  * [KOReader](https://github.com/koreader/koreader) (AGPL-3.0) — Trình đọc sách E-Ink siêu nhẹ.
  * [redphx/tudien](https://github.com/redphx/tudien) — Từ điển Anh–Việt StarDict tổng hợp 235.561 mục từ.
  * [Tukks/onyxbooxsync.koplugin](https://github.com/Tukks/onyxbooxsync.koplugin) — Plugin đồng bộ tiến độ đọc KOReader sang Onyx Boox Library.
* **Giấy phép:** Mã nguồn script, plugin `offlinetranslate.koplugin` và bộ `kit/` trong repo phát hành theo giấy phép [MIT License](LICENSE).
