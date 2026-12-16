# Chuẩn Design 101 & Đối Chiếu Sách Gốc (`ebook-vn-studio v2.0`)

Tài liệu tham chiếu quy tắc chế bản sách điện tử tiếng Việt cho **Apple Books (iPad)** và **Máy đọc sách E-ink**, kết hợp kiểm định đối xứng giữa bản gốc và bản dịch.

---

## 1. Năm Nguyên Tắc Design 101 Cho Ebook Tiếng Việt

| Nguyên tắc | Thông số / Luật áp dụng | Mục tiêu trải nghiệm đọc |
| :--- | :--- | :--- |
| **1. Hierarchy** *(Phân cấp thị giác — Tỷ lệ `1.25`)* | `h1` `1.55em` (`text-wrap: balance`), `h1.heading_s4a` `0.88em` (nhãn chương), `h2` `1.28em`, `h3`/`p.subheading` `1.12em`, `h4..h6` `1.02em`, `blockquote` `0.95em`, `figcaption` `0.86em`. | Mắt lướt nhận ra ngay Chương → Phần → Tiểu mục → Chính văn → Chú thích bất kể file gốc đặt tên class gì. |
| **2. Proximity** *(Luật Gần Gũi Gestalt)* | Lề trên tiêu đề gấp `>= 2.5x` lề dưới (`h1` `1.6em / 0.65em`, `h2` `1.5em / 0.55em`, `h3` `1.35em / 0.45em`) + `break-after: avoid`. `figure` có `break-inside: avoid`. Danh sách `ul, ol` tách nhóm rõ ràng. | Tiêu đề luôn bám chặt đoạn văn thuộc về nó; ảnh minh họa và chú thích không bị xé sang 2 trang khác nhau. |
| **3. Rhythm** *(Nhịp điệu theo Thể loại)* | • `nonfiction`: `margin-bottom: 0.82em`, `text-indent: 0`.<br>• `fiction`: `margin-bottom: 0.16em`, `text-indent: 1.4em` (riêng đoạn sau tiêu đề / `* * *` / trích dẫn đặt `text-indent: 0`). | Non-fiction dễ quét ý nhanh; Tiểu thuyết giữ nhịp đọc liền mạch như sách giấy. |
| **4. Micro-Typography Tiếng Việt** | • Sàn `line-height: 1.65`, độ rộng dòng `max-width: 38em`, `widows: 2; orphans: 2`.<br>• Chuẩn hóa Unicode **NFC** toàn bộ đoạn `lang="vi"`.<br>• Xóa khoảng trắng thừa trước `, ; ? !`.<br>• Gắn khoảng trắng không ngắt dòng `\u00A0` cho `Chương 1`, `Phần II`, `Hình 2.1`, `100 %`, `50 kg`... | Không bao giờ mất hoặc cắt dấu mũ 2 tầng (`ể, ẫ, ự`), không rớt số hoặc dấu câu đứng trơ trọi đầu/cuối dòng. |
| **5. Contrast & Theme Safety** | Tự động bóc toàn bộ màu chữ gần đen (kể cả `#231f20` của InDesign, `#333`, `rgb` tối) và nền gần trắng (`#fafafa`, `#f5f5f5`, `#fff`) qua bộ phân tích CSS AST + inline (giữ nguyên `#888888` song ngữ và màu nhấn thương hiệu). Chuyển viền sang `currentColor` / `rgba(127,127,127,0.28)` và hiệu chỉnh thêm cho `@media (prefers-color-scheme: dark)`. | Hiển thị chuẩn trên cả nền Sáng, Sepia và Chế độ Ban đêm (Dark Mode). |

### Nền Tảng Đa Thiết Bị Blitz + Readium & Cổng Kiểm Chuẩn Quốc Tế (v2.3)
- **Tôn trọng thanh chỉnh của người đọc (*Blitz + Readium*):** Đặt sàn `line-height: 1.65` ở `body` và cho chính văn kế thừa (`line-height: inherit`), bóc bỏ `font-size` cố định theo `pt/px`, `line-height` bó chặt `< 1.38` hoặc `!important` từ file nhà xuất bản để thanh kéo cỡ chữ / giãn dòng trên Apple Books, Boox NeoReader và KOReader hoạt động tự nhiên; cố định `sup, sub { line-height: 0 }` chống xô lệch khoảng dòng khi có chú thích.
- **Tệp nền độc lập gắn cuối mọi chương (`design101-foundation.css`):** Tự động đăng ký vào danh mục gói sách (`content.opf`) và gắn ở vị trí cuối cùng trong mọi chương — chấm dứt lỗi chương không ăn định dạng khi sách gốc có nhiều tệp CSS hoặc không có CSS.
- **Cổng kiểm định #10 (`epub_conformance`):** Tích hợp **W3C EPUBCheck** chính thức (chạy 100% offline sau khi cài đặt) kết hợp kiểm tra nhanh độ phủ liên kết nền, cú pháp CSS, bẫy màu Dark Mode, khóa thanh trượt cỡ chữ/giãn dòng, ngôn ngữ tài liệu và tiêu đề chương.

### Kỷ Luật Chế Bản Mở Rộng (Chống Rivers, Nhấn Mạnh & Dấu Ngang)
- **Chống "Dòng sông trắng" (*Anti-River*) trên khối hẹp:** Đặt cứng `text-align: left; hyphens: none; -webkit-hyphens: none` cho `blockquote`, `td`, `th`, `p.callout-box` (`0` kế thừa `justify`); cố định `figcaption` ở `font-size: 0.86em; line-height: 1.45` độc lập với `line-height: 1.65` của chính văn.
- **Kỷ luật Nhấn mạnh & Casing:** Chuyển toàn bộ `body p u, body li u, body blockquote u` thành `text-decoration: none; font-style: italic` (chỉ thẻ `<a href>` được phép gạch chân); cấm `text-transform: uppercase` trên `<p>`, `<li>`, `<blockquote>` (chỉ cho phép trên nhãn tiêu đề 1 dòng `h1.heading_s4a`); cấm CSS `skewX` nghiêng giả và `letter-spacing < 0` trên chính văn.
- **Chuẩn Dấu Ngang & Khoảng Trắng Câu:** Thu gọn `2+` khoảng trắng sau `[.?!…]` về đúng `1` khoảng trắng (`([.?!…])[ \t]{2,}` → `\1 `); chuẩn hóa khoảng năm `1800–2099` (`YYYY-YYYY`) thành en-dash không khoảng trắng `YYYY–YYYY` (`\u2013`), và chỉ dùng em-dash `—` (`\u2014`) cho ngắt mệnh đề/lời thoại.
- **Đồng Nhất Dấu Thanh, Mã Hóa & Font Nhúng (`vi_linguistics.py`):** Mặc định đồng nhất vị trí dấu thanh `oa/oe/uy` theo kiểu truyền thống xuất bản (`--tone-style old`: `hòa, hóa, khỏe, thủy, tùy, ngụy`, hỗ trợ đổi `--tone-style new` khi cần) và sửa lỗi đặt dấu bất biến (`qúy → quý`, bỏ qua tên ngoại như `Chloé`, `Zoé`); chặn UTF-8 mojibake (`ENC001`) và kiểm tra bảng `cmap` của file `.ttf`/`.otf` nhúng trong EPUB bảo đảm đủ 134 chữ cái Tiếng Việt (bắt bẫy thiếu nhóm `ỲỳỴỵỶỷỸỹ`).

---

## 2. Bốn Chiều Đối Chiếu Sách Gốc ↔ Sách Dịch (`compare_books.py`)

Chạy 100% offline qua `kit/compare_books.py` (tự chuyển đổi tạm `.pdf` sang `.epub` bằng `ebook-convert` cục bộ nếu sách gốc là PDF):

1. **`toc_parity` (Mục lục):** Đối chiếu tổng số mục `toc.ncx` / EPUB3 `<nav>` (`>= 80%` mục gốc) và phát hiện tiêu đề tiếng Anh dài bị bỏ sót chưa dịch (`<= 25%`).
2. **`flow_completeness` (Mạch văn & Độ đầy đủ):** Đo tỷ lệ ký tự `len_vi / len_en` toàn sách (`0.65 – 1.85`) và căn gióng từng chương/phân đoạn để bắt chương bị cắt cụt (`ratio < 0.48`) hoặc rớt toàn bộ ảnh minh họa.
3. **`numbering_and_data_parity` (Đánh số & Số liệu):** Kiểm tra độ phủ các mốc năm (`18xx–20xx`) & phần trăm (`%`) giữa gốc và dịch (`>= 75%`), đồng thời phát hiện danh sách đánh số nhảy cóc (`1. → 3.` thiếu `2.`).
4. **`punctuation_and_dialogue_parity` (Dấu câu & Hộp thoại):** Phát hiện đoạn văn dịch bị đứt lửng lơ thiếu dấu kết thúc câu (`.?!…:”`), kiểm tra tỷ lệ giữ lại dấu hỏi `?` (`>= 60%`) và độ lệch ngoặc kép `“...”` trong từng chương.
