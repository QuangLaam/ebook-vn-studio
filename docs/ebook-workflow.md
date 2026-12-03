# Quy trình Dịch & Chế bản Ebook Tiếng Việt (`ebook-vn-studio`)

## Kiến trúc An toàn 2 Lớp
1. **Lớp Dịch (Calibre + DeepSeek API):** Calibre gửi cụm văn bản 3.000 ký tự qua DeepSeek (`deepseek-chat`, `temperature=0.4`, khóa đếm đoạn 1-1). Plugin đã được vá sẵn (`DP Alignment`, khóa `page_id`, giữ link Mục Lục `<a href>` & mỏ neo `id`, không rò màu xám `#888888`, không cắt mã `{{id_00000}}`).
2. **Lớp Chế bản & Kiểm định Offline (`kit/`):** Chạy hoàn toàn cục bộ qua Python tích hợp của Calibre (`/Applications/calibre.app/Contents/MacOS/calibre-debug`), không gọi mạng, tự quét bỏ mã độc `<script>`/`<iframe>`/tracker, chống Zip-Slip và XXE.

## Các lệnh thường dùng

```bash
CALIBRE_PY="/Applications/calibre.app/Contents/MacOS/calibre-debug"
KIT="/Users/quanglaam/ebook-vn-studio/kit"

# 1. Kiểm tra & vá lại Calibre / Plugin (sau khi update plugin)
"$CALIBRE_PY" -e "$KIT/doctor_and_patch.py" -- --check --json
"$CALIBRE_PY" -e "$KIT/doctor_and_patch.py" -- --apply --json

# 2. Chạy toàn bộ pipeline hậu kỳ (ghép ảnh + dàn trang + sửa Mục Lục + 7-gate)
"$CALIBRE_PY" -e "$KIT/pipeline.py" -- "/duong/dan/sach.epub" --mode only --json

# 3. Xuất lại bản Chỉ Tiếng Việt hoặc Song Ngữ từ Cache (0đ API)
"$CALIBRE_PY" -e "$KIT/rebuild_from_cache.py" -- \
  --input "/duong/dan/sach-goc.epub" \
  --output "/Users/quanglaam/Downloads/sach-tieng-viet.epub" \
  --mode only --json

# 4. Kiểm định chất lượng 7 cổng
"$CALIBRE_PY" -e "$KIT/epub_gate.py" -- "/duong/dan/sach.epub" --mode only --strict --json
```
