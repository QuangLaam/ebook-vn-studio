# `ebook-vn-studio`

Bộ công cụ và Antigravity Skill cục bộ, ưu tiên bảo mật, chuyên hỗ trợ dịch và chế bản EPUB tiếng Việt từ Calibre cho **Apple Books (iPad)** và **Máy đọc sách E-ink**.

## Thành phần chính
* **`kit/`**: 8 module Python chạy 100% offline qua `/Applications/calibre.app/Contents/MacOS/calibre-debug`:
  * `security.py` — Chống Zip-Slip, chống XXE, quét bỏ `<script>` / `<iframe>` / `on*=` / tracker.
  * `doctor_and_patch.py` — Kiểm tra và tự vá lại `Ebook Translator.zip` + cài đặt gốc Calibre.
  * `rebuild_from_cache.py` — Xuất bản Chỉ Tiếng Việt / Song ngữ từ SQLite cache (0đ API).
  * `heal_images.py` — Phát hiện nét mực & ghép ảnh minh họa bị cắt lát + CSS chống tràn.
  * `polish_typography.py` — Dàn trang tiếng Việt (lề, giãn dòng, nối câu PDF, danh sách, tiêu đề phụ, callout).
  * `fix_toc.py` — Kiểm tra và sửa Mục Lục (`toc.ncx` + link nội bộ).
  * `extract_glossary.py` — Gợi ý danh sách thuật ngữ / tên riêng trước khi dịch.
  * `epub_gate.py` & `pipeline.py` — Chạy toàn trình và chấm điểm 7 cổng chất lượng.
* **`skills/ebook-vn-studio/`**: Skill Antigravity (symlink tới `~/.gemini/config/skills/ebook-vn-studio`).
* **`.githooks/pre-commit`**: Hook tự động chặn commit file sách (`.epub`/`.pdf`/`.db`), API key và thư viện mạng.

Xem hướng dẫn chi tiết tại [docs/ebook-workflow.md](docs/ebook-workflow.md).
