# `ebook-vn-studio` — Bộ Công Cụ Ebook Tiếng Việt, Tối Ưu Onyx Boox & Phòng Tập Đọc Phẫu Thuật

Kho công cụ mã nguồn mở **3 trong 1** dành cho người đọc sách tiếng Việt và tiếng Anh, chạy cục bộ qua USB/CLI và đi kèm sẵn các **AI Agent Skills (`SKILL.md`)** cùng **Phòng Tập Đọc & Nén Câu Hỏi dùng ngay với mọi AI**. Bạn có thể sử dụng **độc lập hoàn toàn** bất kỳ lối vào nào dưới đây:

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
        ┌─────────────────────────────────────────┼─────────────────────────────────────────┐
        ▼                                         ▼                                         ▼
🚪 LỐI VÀO 1: TỐI ƯU BOOX GO 6          🚪 LỐI VÀO 2: CHẾ BẢN EBOOK CALIBRE       🚪 LỐI VÀO 3: PHÒNG TẬP ĐỌC & ĐẶT CÂU HỎI
   (Không cần cài Calibre)                 (Dịch & Dàn trang EPUB v2.1)              (Dùng ngay trên Gemini / ChatGPT / Agent)
• Giảm RAM đọc sách: 505MB -> 88MB      • Vá Ebook Translator (DP Alignment)      • Luyện mắt Cắt Nền–Lá, Giữ Gốc–Nhánh (4 cấp)
• KOReader + Từ điển Anh-Việt 235k      • Dàn trang Design 101 (Fiction/Non-fic)  • Luyện Nén Câu Hỏi Gọn 1 lượt trúng đích
• Dịch đoạn văn 100% Offline (0đ)       • Đối chiếu 1-1 Sách gốc <-> Sách dịch    • Khóa nhớ Thẻ 2 dòng & Chấm Highlight Boox
• Rút Highlight ra Markdown (.md)       • Xuất lại từ Cache (0đ) & 9 cổng QA      • La bàn mở rộng sách & Khử chương trùng lặp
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

## 🚪 Lối vào 3: Phòng Tập Đọc Phẫu Thuật & Nén Câu Hỏi Gọn *(Không cần máy Boox, không cần Calibre)*

Dành cho **mọi người đọc sách phi hư cấu** muốn bỏ thói quen quét mù từng chữ từ trang 1 và bỏ thói quen hỏi vòng 5–8 lượt mới trúng ý. Cả hai kỹ năng dùng chung **1 Bài test Xóa thử** duy nhất: **Giữ Gốc (luận điểm/bài toán) & Nhánh (cơ chế, điều kiện biên) — Cắt thẳng tay Nền (mở bài, kể lể thừa) & Lá (ví dụ minh họa)**.

Bạn chỉ cần **bấm Copy 1 trong 2 hộp lệnh dưới đây** dán vào **Gemini** hoặc **ChatGPT** miễn phí để bắt đầu tập và được chấm điểm từng câu ngay lập tức:

### 🏋️ Bài tập 1: Gia sư Luyện Đọc Cắt Câu (4 cấp độ — Chỉ gõ số câu, 20 giây/lượt)
```text
Bạn là Gia sư Luyện Đọc Phẫu Thuật. Hãy huấn luyện tôi đọc sách phi hư cấu nhanh bằng Bài test Xóa thử (Giữ Gốc & Nhánh — Cắt thẳng tay Nền & Lá) qua 4 cấp độ:
- Cấp 1: Đoạn ~200 chữ có từ nối lộ thiên (Tuy nhiên, Khi, Chẳng hạn, Hệ quả là, Ngược lại).
- Cấp 2: Đoạn ~240 chữ có bẫy từ nối giả dạng (ví dụ Lá mở bằng "Nếu bạn...", "Tương tự..." và câu Nhánh giới hạn mở bằng "Dĩ nhiên...").
- Cấp 3: Đoạn ~250 chữ xóa sạch từ nối đầu câu, có Lá ẩn và 2 câu Nhánh nguyên nhân song song đứng cạnh nhau.
- Cấp 4: Câu/đoạn tiếng Anh học thuật có mệnh đề chêm giữa dấu phẩy/gạch ngang kèm 1 từ khó để đoán nghĩa qua ngữ cảnh đối lập.
Quy tắc: Ra từng bài một từ Cấp 1, đánh số câu (1), (2)... Tôi CHỈ gõ số câu Giữ/Cắt (cấm bắt chép lại câu văn). Hãy chấm bảng đối chiếu từng câu, chỉ rõ cái bẫy tôi vừa vấp và nâng cấp khi đạt >=80%. Ra đề Cấp 1 ngay!
```

### 🎯 Bài tập 2: Gia sư Luyện Nén Câu Hỏi Gọn (3 cấp độ — Tách riêng)
```text
Bạn là Gia sư Luyện Nén Câu Hỏi Gọn. Hãy huấn luyện tôi dùng Bài test Xóa thử ("Xóa chi tiết này đi đáp án có đổi không? Không đổi → Nền/Lá → Xóa") để đặt câu hỏi trúng đích ngay lượt 1 qua 3 cấp độ:
- Cấp 1: Đưa 1 câu hỏi công việc/học tập dài dòng kể lể (hoặc câu cụt "X là gì?" kèm ý định ẩn) để tôi gọt gọn 30–45 chữ theo Khung 4 mảnh: [Bài toán quyết định] + [Mốc đang hiểu] + [Biên loại trừ] + [Định dạng đầu ra].
- Cấp 2: Đưa tình huống "giấu mục tiêu thật, đem công cụ tự đoán ra hỏi trước" và luyện câu hỏi gọt lõi ("Đâu là 1 bước lõi giữ 70% kết quả?").
- Cấp 3: Yêu cầu tôi đưa 1 câu hỏi công việc thật hoặc chương sách sắp đọc hôm nay để tự nén và chấm độ sắc.
Quy tắc: Đi từng bài từ Cấp 1, chờ tôi tự nén trước rồi mới chấm điểm nhiễu thừa / ràng buộc bị rớt và đưa bản đối chiếu gọn nhất. Ra đề Cấp 1 ngay!
```

👉 Xem đầy đủ bảng dấu hiệu bắt *Lá ẩn* khi sách không có từ nối và quy trình nối với Highlight máy đọc sách tại: **[docs/reading-practice-workflow.md](docs/reading-practice-workflow.md)**

---

## 🤖 Cài đặt làm AI Agent Skills (Antigravity / Claude Code / Cursor / Gemini CLI)

Kho chứa sẵn 5 Skill chuẩn tại `skills/` (2 Skill Thiết bị/Chế bản + 3 Skill Huấn luyện Đọc – Mở rộng sách – Đúc kỹ năng thực thi cho mọi chủ đề):
* `skills/boox-ereader-optimizer/` — Tối ưu máy đọc sách Boox & rút Highlight qua ADB.
* `skills/ebook-vn-studio/` — Chế bản, sửa lỗi, đối chiếu và kiểm định EPUB tiếng Việt.
* `skills/read-surgeon/` — **Đọc Phẫu Thuật:** Khóa câu hỏi săn mồi, cắt mục lục, chấm điểm mù Highlight (cắt Nền & Lá, giữ Gốc & Nhánh) và khóa trí nhớ 2 dòng + thực hành ngay.
* `skills/book-compass/` — **La Bàn Mở Rộng Sách:** Gợi ý sách kế tiếp có chốt chặn điểm kẹt thực hành (Mũi khoan sâu & Đối trọng phản biện) kèm bắc cầu thuật ngữ & bản đồ khử chương trùng lặp.
* `skills/practice-forge/` — **Lò Đúc Kỹ Năng Thực Chiến:** Kết tinh các quy tắc và điều kiện biên *đã tự đọc & thử lửa ngoài đời* trong nhật ký đọc thành Skill cộng lái (Người cầm lái biên an toàn + AI quét thực thi hàng loạt).

👉 Xem quy trình kết nối luyện đọc hằng ngày tại: **[docs/reading-practice-workflow.md](docs/reading-practice-workflow.md)**

Ví dụ cài nhanh cho Antigravity trên macOS/Linux:
```bash
mkdir -p ~/.gemini/config/skills
ln -sfn "$(pwd)/skills/boox-ereader-optimizer" ~/.gemini/config/skills/boox-ereader-optimizer
ln -sfn "$(pwd)/skills/ebook-vn-studio" ~/.gemini/config/skills/ebook-vn-studio
ln -sfn "$(pwd)/skills/read-surgeon" ~/.gemini/config/skills/read-surgeon
ln -sfn "$(pwd)/skills/book-compass" ~/.gemini/config/skills/book-compass
ln -sfn "$(pwd)/skills/practice-forge" ~/.gemini/config/skills/practice-forge
```

---

## 🛡️ Bảo mật & Ghi công nguồn mở (Credits)

* **An toàn kho mã nguồn:** `.gitignore` và `.githooks/pre-commit` tự động chặn tuyệt đối việc commit file sách (`.epub`, `.pdf`, `.mobi`), database (`.sqlite3`), gói `.apk`/`.zip`/`.dz` và khóa API.
* **Ghi công dự án nguồn mở:** Repo này không phân phối lại tệp nhị phân bên thứ ba; script `boox-optimize.sh` tải trực tiếp từ các trang phát hành chính chủ:
  * [KOReader](https://github.com/koreader/koreader) (AGPL-3.0) — Trình đọc sách E-Ink siêu nhẹ.
  * [redphx/tudien](https://github.com/redphx/tudien) — Từ điển Anh–Việt StarDict tổng hợp 235.561 mục từ.
  * [Tukks/onyxbooxsync.koplugin](https://github.com/Tukks/onyxbooxsync.koplugin) — Plugin đồng bộ tiến độ đọc KOReader sang Onyx Boox Library.
* **Giấy phép:** Mã nguồn script, plugin `offlinetranslate.koplugin` và bộ `kit/` trong repo phát hành theo giấy phép [MIT License](LICENSE).
