# Quy trình Dịch & Chế bản Ebook Tiếng Việt (`ebook-vn-studio v2.0`)

## Kiến trúc An toàn 2 Lớp
1. **Lớp Dịch (Calibre + DeepSeek API):** Calibre gửi cụm văn bản 3.000 ký tự qua DeepSeek (`deepseek-chat`, `temperature=0.4`, khóa đếm đoạn 1-1). Plugin đã được vá sẵn (`DP Alignment`, khóa `page_id`, tách đúng từng thẻ `<li>` trong `<ul>/<ol>`, giữ link Mục Lục `<a href>` & mỏ neo `id`, không rò màu xám `#888888`, không cắt mã `{{id_00000}}`).
2. **Lớp Chế bản Design 101 & Đối Chiếu Offline (`kit/`):** Chạy hoàn toàn cục bộ qua Python tích hợp của Calibre (`/Applications/calibre.app/Contents/MacOS/calibre-debug`), không gọi mạng, tự quét bỏ mã độc `<script>`/`<iframe>`/tracker, khôi phục danh sách `<ul>/<ol>` bị gộp khi truyền `--source`, dàn trang theo 5 nguyên tắc Design 101 (`fiction` / `nonfiction`), và đối chiếu 1-1 sách gốc ↔ sách dịch qua 9 cổng kiểm định.

## Các lệnh thường dùng (`v2.0`)

```bash
CALIBRE_PY="/Applications/calibre.app/Contents/MacOS/calibre-debug"
KIT="/Users/quanglaam/ebook-vn-studio/kit"

# 1. Kiểm tra & vá lại Calibre / Plugin (sau khi update plugin)
"$CALIBRE_PY" -e "$KIT/doctor_and_patch.py" -- --check --json
"$CALIBRE_PY" -e "$KIT/doctor_and_patch.py" -- --apply --json

# 2. Chạy toàn bộ pipeline hậu kỳ Design 101 + Đối chiếu Sách gốc (9 cổng)
"$CALIBRE_PY" -e "$KIT/pipeline.py" -- "/duong/dan/sach-dich.epub" \
  --mode only --profile auto --source "/duong/dan/sach-goc.epub" --json

# 3. So sánh độc lập Sách gốc (.epub/.pdf) <-> Sách dịch (.epub)
"$CALIBRE_PY" -e "$KIT/compare_books.py" -- \
  --source "/duong/dan/sach-goc.pdf" \
  --translated "/duong/dan/sach-dich.epub" \
  --mode only --strict --json

# 4. Xuất lại bản Chỉ Tiếng Việt hoặc Song Ngữ từ Cache (0đ API)
"$CALIBRE_PY" -e "$KIT/rebuild_from_cache.py" -- \
  --input "/duong/dan/sach-goc.epub" \
  --output "/Users/quanglaam/Downloads/sach-tieng-viet.epub" \
  --mode only --json

# 5. Kiểm định chất lượng 9 cổng
"$CALIBRE_PY" -e "$KIT/epub_gate.py" -- "/duong/dan/sach-dich.epub" \
  --mode only --source "/duong/dan/sach-goc.epub" --strict --json
```
