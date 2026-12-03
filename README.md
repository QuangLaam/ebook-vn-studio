# `ebook-vn-studio` (`v2.0`)

Bộ công cụ và Antigravity Skill cục bộ, ưu tiên bảo mật, chuyên hỗ trợ dịch, dàn trang theo chuẩn **Design 101**, đối chiếu **Sách gốc ↔ Sách dịch**, và chế bản EPUB tiếng Việt từ Calibre cho **Apple Books (iPad)** và **Máy đọc sách E-ink**.

## Thành phần chính
* **`kit/`**: 9 module Python chạy 100% offline qua `/Applications/calibre.app/Contents/MacOS/calibre-debug`:
  * `security.py` — Chống Zip-Slip, chống XXE, quét bỏ `<script>` / `<iframe>` / `on*=` / tracker.
  * `doctor_and_patch.py` — Kiểm tra và tự vá lại `Ebook Translator.zip` + cài đặt gốc Calibre.
  * `rebuild_from_cache.py` — Xuất bản Chỉ Tiếng Việt / Song ngữ từ SQLite cache (0đ API).
  * `heal_images.py` — Phát hiện nét mực & ghép ảnh minh họa bị cắt lát + CSS chống tràn.
  * `polish_typography.py` — Dàn trang **Design 101** (`fiction` / `nonfiction`), tỷ lệ chữ `1.25`, Gestalt Proximity, chuẩn Unicode NFC, gắn `\u00A0`, xóa màu cứng đen/trắng cho Dark/Sepia Mode.
  * `fix_toc.py` — Kiểm tra và sửa Mục Lục (`toc.ncx` + link nội bộ).
  * `extract_glossary.py` — Gợi ý danh sách thuật ngữ / tên riêng trước khi dịch.
  * `compare_books.py` — Đối chiếu 1-1 Sách gốc (`.epub`/`.pdf`) ↔ Sách dịch theo 4 chiều (Mục lục, Mạch văn, Đánh số/Số liệu, Dấu câu/Hộp thoại).
  * `epub_gate.py` & `pipeline.py` — Chạy toàn trình và chấm điểm **9 cổng chất lượng**.
* **`skills/ebook-vn-studio/`**: Skill Antigravity + tài liệu chuẩn `references/design-101-ebook-vi.md` (symlink tới `~/.gemini/config/skills/ebook-vn-studio`).
* **`.githooks/pre-commit`**: Hook tự động chặn commit file sách (`.epub`/`.pdf`/`.db`), API key và thư viện mạng.

Xem hướng dẫn chi tiết tại [docs/ebook-workflow.md](docs/ebook-workflow.md).
