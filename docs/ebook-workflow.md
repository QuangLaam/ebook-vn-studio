# Quy trình Dịch & Chế bản Ebook Tiếng Việt (`ebook-vn-studio v2.1`)

## Kiến trúc An toàn 4 Bước (Distilled từ Book Translation 101)
0. **Cổng Tiền Dịch — Glossary Gọn + Book Voice/Pronoun Card (`extract_glossary.py` + `book_profile.py`):** **Bắt buộc chạy trước khi dịch bất kỳ sách mới nào trong Calibre.**
   - `extract_glossary.py --domains auto` lọc các thuật ngữ lõi thực sự xuất hiện trong cuốn sách từ `kit/assets/domain_glossary_vi.txt` kết hợp 14 gói chuyên ngành trong `kit/assets/domain_packs_vi.json` (đồng bộ từ `design-os-vietnamese` qua `kit/sync_from_design_os_vi.py`; tiếng Việt sạch, không lặp ngoặc `(English)` hay dấu `/` cơ học), xếp **cụm dài trước — ngắn sau** và chặn chuỗi ngắn `< 6` ký tự an toàn với `str.replace()`.
   - `book_profile.py --apply-calibre` quét cấu trúc toàn sách offline (thể loại, mật độ hội thoại, tỷ lệ ngôi xưng `I/you/he`, chỉ báo sách thực hành, gói chuyên ngành phát hiện — tự nhận diện hồ sơ **`thinking_philosophy`** cho sách tư duy/logic/triết học) để sinh thẻ **`[BOOK CONTEXT]`** khóa giọng văn, xưng hô và **4 quy tắc chuyển hóa ngữ nghĩa ẩn văn hóa** toàn cục cho các chunk 3.000 ký tự chạy song song, sau đó tiêm vào prompt DeepSeek mà vẫn giữ nguyên `api_keys`.
   - **4 quy tắc chuyển hóa ngữ nghĩa ẩn cho sách Tư duy, Triết học & Kinh doanh/CX (`cultural_allusions`):** (1) gắn nhãn giải thích 3–5 chữ ở lần xuất hiện đầu cho báo chí/định chế bản địa lạ (*Daily Mail*, *BBC*, *Monty Python*, *DMV — Sở Đăng ký Xe cơ giới Mỹ*, *IRS — Sở Thuế vụ Mỹ*); (2) lột cả hai tầng nghĩa với chơi chữ/châm biếm (như *Argument Clinic* — *tranh luận* lẫn *cãi cùn*, *dollars and sense* — *tiền bạc và sự tỉnh táo*); (3) đưa bản chất tiếng Việt rõ ràng đi kèm hình ảnh gốc trong ngoặc khi cần (như *chiêu đánh lạc hướng (tích “cá trích đỏ”)*, *ngụy biện xin ngoại lệ riêng*, *tư duy duy ý chí*, *elephant in the room*, *blinded by delight* khác với *hài lòng*), đồng thời **bảo toàn tuyệt đối thuật ngữ chuyên ngành chủ đích giữ tiếng Anh (`keep_en_technical`)** như *CES, NPS, CSAT, Low Effort, Touchpoint, Pillar*; (4) dịch tự nhiên các đoạn bẫy ngôn ngữ nhưng giữ cụm từ kích hoạt tiếng Anh ngắn trong ngoặc để người đọc vẫn hiểu mẹo logic; cả công cụ kiểm định lẫn hiệu đính đều **quét sâu vào ô bảng (`<td>`/`<th>` lá)** để bắt sót tiêu đề bảng, lỗi quét ảnh và thành ngữ nằm trong bảng bài tập.
   - `doctor_and_patch.py --check` xác nhận `glossary_enabled: true`, `glossary_entries > 0`, `has_book_context: true`, Prompt Rule 1 (tự do tách/gộp câu trong cùng đoạn `<p>`, chống văn mẫu "mùi AI" tiếng Việt & đại từ dịch sượng `anh ta/cô ta` trong phi hư cấu), Rule 6 (mở ngoặc tiếng Anh ở lần đầu / chơi chữ / ảnh), và Rule 7 (chuẩn dấu ngang & kiểu bỏ dấu truyền thống `hòa, hóa, khỏe, thủy, tùy, ngụy`).
   - `polish_typography.py --clean-source` chạy **trước khi bấm dịch trong Calibre** sẽ tự động chuẩn hóa danh sách ngay từ sách gốc (`<ul>` chứa `(1)…(N)` → `<ol>`, gỡ số/ký hiệu gõ tay chồng lớp `1. 1)`, `■`, `▪`, gom các đoạn `▪` thành `<ul><li>`, đổi `1) … 2)` thành `1. … 2.`, và xóa thụt lề âm / `list-style-type: none` trên class `.list*` ngoài mục lục) để DeepSeek nhận đầu vào sạch và không làm lệch dòng.
1. **Lớp Dịch (Calibre + DeepSeek API):** Calibre gửi cụm văn bản 3.000 ký tự qua DeepSeek (`deepseek-chat`, `temperature=0.4`, khóa đếm đoạn 1-1 `\n\n`, bám `[BOOK CONTEXT]` + Glossary sạch). Plugin đã được vá sẵn (`DP Alignment`, khóa `page_id`, tách đúng từng thẻ `<li>` trong `<ul>/<ol>`, giữ link Mục Lục `<a href>` & mỏ neo `id`, không rò màu xám `#888888`, không cắt mã `{{id_00000}}`, đồng nhất dấu thanh kiểu truyền thống & dọn dấu câu ngay khi ghi đoạn dịch).
2. **Lớp Chế bản Design 101 & Đối Chiếu Offline (`kit/`):** **Bắt buộc chạy trước khi chép sách lên Boox / iPad.** Chạy hoàn toàn cục bộ qua Python tích hợp của Calibre (`/Applications/calibre.app/Contents/MacOS/calibre-debug`), không gọi mạng, tự quét bỏ mã độc `<script>`/`<iframe>`/tracker, khôi phục danh sách `<ul>/<ol>` bị gộp khi truyền `--source`, dàn trang theo 5 nguyên tắc Design 101 (`fiction` / `nonfiction`), đồng nhất dấu thanh (`--tone-style old|new|keep`), kiểm Mojibake & 134 ký tự Tiếng Việt trong font `.ttf`/`.otf` nhúng, và đối chiếu 1-1 sách gốc ↔ sách dịch qua 9 cổng kiểm định.
3. **Rà Soát Ngoại Lệ Có Chọn Lọc (`audit_exceptions.py`):** Thay vì chạy LLM thứ hai hiệu đính mù 100% sách (dễ over-editing và tốn gấp đôi API), công cụ offline khoanh vùng đúng chương/đoạn có cờ đỏ (`P0_CRITICAL`: nghi tóm tắt/cắt đoạn, rò tiếng Anh; `P1_HIGH`: rớt số liệu/năm/%, lặp ngoặc đơn tiếng Anh; `P2_POLISH`: ổ dịch sượng *translationese*, ổ "mùi AI" tiếng Việt `ai_slop_hotspot`, bẫy dịch máy chuyên ngành từ `domain_packs_vi.json`, trôi biến thể thuật ngữ) và tự xuất sẵn **Bản đồ điểm nóng toàn cuốn** (`summary.style_health`: tổng đại từ dịch sượng `anh ta/cô ta`, dịch cứng, "mùi AI" & top 5 chương nóng nhất).

## Chuyển đổi PDF sang EPUB chuẩn hóa không lỗi (1 lệnh duy nhất)

Dùng `kit/pdf_to_epub_auto.py` để tự động phân luồng đúng động cơ theo chất lượng PDF gốc, áp dụng bố cục Design 101, tự động sửa lỗi OCR & tối ưu ảnh E-Ink, kiểm định 10 cổng + cổng chống gộp đoạn / xé lẻ chương, và tùy chọn đẩy thẳng lên Boox:

- **Tự sửa lỗi OCR tiếng Việt thường gặp:** sửa lặp chữ đầu (`đĐặt`, `QQuyển`), ký tự ngoại lai giống chữ Latin trong mã giấy phép, dấu phẩy thấp lạc (`‚`), dấu nháy rớt dấu (`l' i` → *lợi*, `l'a chọn` → *lựa chọn*, `l' một` → *lời một*, `s' ưu tiên` → *sự ưu tiên*, `d' a` → *dựa*), chữ hoa đầu đoạn bị tách khoảng trắng (`B ạn`, `K hi`, `A pprendre`), tiêu đề bị gãy đôi sang dòng kế tiếp, và chuẩn hóa các danh sách đánh số/gạch đầu dòng lộn xộn thành mục **1 → N** đồng bộ kèm danh sách con gọn gàng.
- **Tối ưu ảnh sẵn cho màn E-Ink:** thu gọn ảnh quá lớn về cạnh dài tối đa `1600px` (chống giật/không mở được trên máy RAM 2 GB) và tự chuyển các sơ đồ tròn/biểu đồ phẳng nền màu trung tính dễ bị xám đặc sang nền giấy sáng chữ đen rõ nét (giữ nguyên bìa sách, logo nhỏ và ảnh chân dung).
- **Chốt chặn kiểm định tự động:** báo lỗi ngay nếu còn lặp chữ đầu (`ocr_stutter_words > 0`) hoặc còn ảnh quá khổ cho E-Ink (`oversized_eink_images > 0`), đồng thời xuất thêm thống kê `images_eink` và `ocr_and_layout_repairs` trong kết quả.

```bash
CALIBRE_PY="/Applications/calibre.app/Contents/MacOS/calibre-debug"

# Chuyển đổi PDF -> EPUB sạch (tự chọn Calibre cho PDF chữ gốc, Docling + Apple Vision vi-VT OCR cho PDF scan/sơ đồ)
"$CALIBRE_PY" -e ./kit/pdf_to_epub_auto.py -- \
  "/duong/dan/sach.pdf" \
  --output "/duong/dan/sach-sach.epub" \
  --lang auto --profile nonfiction --json

# Thêm --push-boox để tự động dọn cache cũ, chép lên Boox Go 6 và quét lại Thư viện & ảnh bìa ngay sau khi đạt 10/10 cổng
"$CALIBRE_PY" -e ./kit/pdf_to_epub_auto.py -- \
  "/duong/dan/sach.pdf" \
  --lang auto --profile nonfiction --push-boox --json
```

## Các lệnh thường dùng (`v2.2`)

```bash
CALIBRE_PY="/Applications/calibre.app/Contents/MacOS/calibre-debug"
KIT="./kit"

# 0a. BẮT BUỘC TRƯỚC KHI DỊCH: Tạo glossary sạch (tự nạp gói chuyên ngành nếu phù hợp) cho cuốn sách
"$CALIBRE_PY" -e "$KIT/extract_glossary.py" -- "/duong/dan/sach-goc.epub" \
  --domains auto --out "$HOME/Library/Preferences/calibre/plugins/ebook-translator/glossary.txt" --json

# (Tùy chọn) Đồng bộ lại 14 gói thuật ngữ & bẫy dịch máy khi plugin design-os-vietnamese cập nhật
"$CALIBRE_PY" -e "$KIT/sync_from_design_os_vi.py" -- --json

# 0b. BẮT BUỘC TRƯỚC KHI DỊCH: Tạo thẻ [BOOK CONTEXT] (giọng văn + xưng hô toàn sách) & tiêm vào Calibre
"$CALIBRE_PY" -e "$KIT/book_profile.py" -- "/duong/dan/sach-goc.epub" --apply-calibre --json

# 1. Kiểm tra & vá lại Calibre / Plugin (xác nhận glossary_enabled=true, has_book_context=true, Rule 1 & 6)
"$CALIBRE_PY" -e "$KIT/doctor_and_patch.py" -- --check --json
"$CALIBRE_PY" -e "$KIT/doctor_and_patch.py" -- --apply --json

# 2. Chạy toàn bộ pipeline hậu kỳ Design 101 + Đối chiếu Sách gốc (9 cổng)
"$CALIBRE_PY" -e "$KIT/pipeline.py" -- "/duong/dan/sach-dich.epub" \
  --mode only --profile auto --source "/duong/dan/sach-goc.epub" --json

# 3. Rà soát ngoại lệ có chọn lọc (Exception-Only Audit: khoanh đúng chương/đoạn cần soát)
"$CALIBRE_PY" -e "$KIT/audit_exceptions.py" -- "/duong/dan/sach-dich.epub" \
  --source "/duong/dan/sach-goc.epub" --mode only --json

# 4. So sánh độc lập Sách gốc (.epub/.pdf) <-> Sách dịch (.epub)
"$CALIBRE_PY" -e "$KIT/compare_books.py" -- \
  --source "/duong/dan/sach-goc.pdf" \
  --translated "/duong/dan/sach-dich.epub" \
  --mode only --strict --json

# 5. Xuất lại bản Chỉ Tiếng Việt hoặc Song Ngữ từ Cache (0đ API)
"$CALIBRE_PY" -e "$KIT/rebuild_from_cache.py" -- \
  --input "/duong/dan/sach-goc.epub" \
  --output "~/Downloads/sach-tieng-viet.epub" \
  --mode only --json

# 6. Kiểm định chất lượng 11 cổng (gồm list_consistency chống dấu chồng lớp / lẫn lộn / lề âm)
"$CALIBRE_PY" -e "$KIT/epub_gate.py" -- "/duong/dan/sach-dich.epub" \
  --mode only --source "/duong/dan/sach-goc.epub" --strict --json

# 7. Hiệu đính chọn lọc 2 tầng sau DeepSeek (Không dịch lại từ Calibre)
# Bước 0: Duyệt nhanh concept_candidates (20 khái niệm lõi từ extract_glossary.py --json) ~2 phút
# Tầng 1 (1 chạm): Đồng bộ thuật ngữ toàn sách + chuẩn hóa viết hoa tiêu đề & 3 lớp Mục lục
"$CALIBRE_PY" -e "$KIT/patch_epub.py" -- apply \
  --translated "/duong/dan/sach-dich.epub" --source "/duong/dan/sach-goc.epub" \
  --term-rules "./workspace/patch-jobs/<slug>/term_rules.json" \
  --normalize-heading-case --normalize-typography --dedup-parentheticals \
  --require-source --tone-style old --json

# Tầng 2 (Song song có chọn lọc): Chỉ trích các đoạn bị cấn từ tối nghĩa / danh từ hóa nặng / câu quá dài
"$CALIBRE_PY" -e "$KIT/patch_epub.py" -- extract \
  --translated "/duong/dan/sach-dich.epub" --source "/duong/dan/sach-goc.epub" \
  --focused-readability --out "./workspace/patch-jobs/<slug>/ticket.json" --json

# Tách lô biên tập song song (tháo vỏ danh từ + đọc phản biện độc lập không nhìn bản gốc) & gộp kiểm định
"$CALIBRE_PY" -e "$KIT/patch_epub.py" -- split \
  --ticket "./workspace/patch-jobs/<slug>/ticket.json" --batches 5 \
  --out-dir "./workspace/patch-jobs/<slug>/batches" --json
"$CALIBRE_PY" -e "$KIT/patch_epub.py" -- merge \
  --base "./workspace/patch-jobs/<slug>/ticket.json" \
  --inputs "./workspace/patch-jobs/<slug>/batches/part1_edited.json,./workspace/patch-jobs/<slug>/batches/part2_edited.json" \
  --out "./workspace/patch-jobs/<slug>/ticket_edited.json" --min-overlap 0.25 --json

# Áp bản vá có sao lưu tự động, bảo toàn chú thích/ảnh, chuẩn hóa ngoặc cong & kiểm tra 10 cổng
"$CALIBRE_PY" -e "$KIT/patch_epub.py" -- apply \
  --translated "/duong/dan/sach-dich.epub" \
  --ticket "./workspace/patch-jobs/<slug>/ticket_edited.json" \
  --source "/duong/dan/sach-goc.epub" \
  --normalize-heading-case --normalize-typography --stitch-splits --dedup-parentheticals \
  --require-source --tone-style old --json

# Bảng đối chiếu chỉ số trước & sau hiệu đính (+ nạp từ mới đã chuẩn hóa vào kit/assets/domain_glossary_vi.txt)
"$CALIBRE_PY" -e "$KIT/patch_epub.py" -- diff-report \
  --before "./workspace/backups/<ten-ban-sao-luu>.epub" \
  --after "/duong/dan/sach-dich.epub" --source "/duong/dan/sach-goc.epub" --json

# 8. Chuốt sách tiếng Việt tải mạng / không có file gốc tiếng Anh (bị dịch cứng học thuật, câu dài, lỗi OCR)
"$CALIBRE_PY" -e "$KIT/patch_epub.py" -- extract \
  --translated "/duong/dan/sach-tai-mang.epub" --readability --include-toc \
  --out "./workspace/patch-jobs/<slug>/ticket.json" --json
# Sau khi biên tập lô & gộp (merge): áp bản vá tự chuẩn hóa dấu thanh + đồng bộ cả 3 lớp mục lục (NCX, nav.xhtml, trang Mục lục trong sách)
"$CALIBRE_PY" -e "$KIT/patch_epub.py" -- apply \
  --translated "/duong/dan/sach-tai-mang.epub" \
  --ticket "./workspace/patch-jobs/<slug>/ticket_edited.json" \
  --normalize-typography --stitch-splits --dedup-parentheticals --tone-style old --json
```
