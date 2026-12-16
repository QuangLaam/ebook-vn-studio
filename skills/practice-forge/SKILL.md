---
name: practice-forge
description: >-
  Lò Đúc Kỹ Năng Thực Chiến (Practice Forge) kết tinh các quy tắc và điều kiện biên
  mà người đọc ĐÃ TỰ ĐỌC VÀ ĐÃ THỬ LỬA NGOÀI ĐỜI trong nhật ký đọc phẫu thuật thành
  một AI Agent Skill cộng lái (Người cầm tay lái phán đoán biên an toàn + AI quét và
  thực thi hàng loạt) để giải quyết các vấn đề thực tế lặp lại. Có Chốt chặn Cấm Đúc Mù
  (từ chối đúc thẳng từ sách thô chưa đọc hoặc chương chưa có kết quả làm thử thật như
  book2skill) và hỗ trợ nâng cấp tích lũy v1 -> v2 qua nhiều cuốn sách. Kích hoạt khi
  người dùng nhắc "lò đúc kỹ năng", "practice-forge", "đúc thành skill thực thi",
  "biến nhật ký đọc thành skill", hoặc muốn đóng gói quy tắc đã áp dụng từ sách thành
  skill để cùng AI giải quyết vấn đề công việc.
---

# Practice Forge — Lò Đúc Kỹ Năng Thực Chiến (`practice-forge`)

Chặng kết tinh cuối cùng của dây chuyền **`read-surgeon` (Đọc & Làm thử ca số 1) → `book-compass` (Mở rộng qua điểm kẹt) → `practice-forge` (Đúc thành Skill để Người + AI cùng giải quyết công việc)**.

Khác 180 độ với các công cụ `book2skill` đúc mù từ sách thô chưa đọc: `practice-forge` **chỉ đúc những quy tắc chính tay người đọc đã hiểu, đã va chạm thực tế và đã lộ rõ điều kiện biên**.

## 3 Luật Bất Biến (Tuyệt đối không vi phạm)

1. **Chốt chặn Cấm Đúc Mù (Anti-Blackbox Gate):** Tuyệt đối từ chối đúc Skill trực tiếp từ một cuốn sách/chương sách chưa đọc, hoặc từ một ghi chú lý thuyết chưa có **Kết quả va chạm thực tế** (người dùng chưa tự tay áp thử ít nhất 1 lần ngoài đời). Chưa tự cầm dao mổ 1 ca thì không được giao dao cho AI chạy tự động.
2. **Kiến trúc "Người Cầm Lái — AI Quét Thực Thi" (Cấm Autopilot Cực Đoan):** Mọi Skill được đúc ra bắt buộc phải tách bạch 2 vùng:
   - **Vùng AI Quét & Chẩn đoán hàng loạt:** Quét triệu chứng, đối chiếu quy tắc, chỉ điểm lỗi và gợi phương án sửa trên nhiều màn hình/tài liệu/tình huống để người dùng không bao giờ quên bài.
   - **Vùng Phanh Điều Kiện Biên (Trả quyền quyết định về tay Người):** Tại các ranh giới đánh đổi nhạy cảm (nơi sách gốc dặn *"phải cân bằng A và B"* hoặc nơi ca thử nghiệm thật từng gặp phản ứng phụ), Skill bắt buộc phải **phanh lại**, trình bày rõ 2 mặt đánh đổi và chờ người dùng chốt, tuyệt đối không tự phán cực đoan một chiều.
3. **Lưu trữ Ngăn Riêng & Chỉ Kích Hoạt Khi Duyệt:** Xác định `<studio_root>` là thư mục gốc của repo chứa file `SKILL.md` thật (`../../` tính từ thư mục thật của skill này). Mọi Skill đúc ra luôn lưu bản nháp vào `<studio_root>/workspace/forged-skills/<skill-slug>/SKILL.md` (luôn xác nhận `git -C <studio_root> check-ignore` bảo vệ trước khi ghi). **Không tự ý gắn symlink toàn cục** vào `~/.gemini/config/skills/` khi chưa có xác nhận rõ ràng của người dùng.

---

## Quy Trình 4 Bước Đúc & Thử Lửa Kỹ Năng Cộng Lái

### Bước 1 — Kiểm Định Nguyên Liệu Đầu Vào (Hard Gate)

1. Đọc hồ sơ trong `<studio_root>/workspace/reading-journal/<book-slug>.md` (hoặc nhiều hồ sơ sách cùng chủ đề nối qua `_compass-map.md`, hoặc nhật ký thực hành người dùng cung cấp trực tiếp).
2. Kiểm tra từng Thẻ chương xem đã có đủ **3 thành phần bắt buộc** chưa:
   - **Quy tắc lõi & Điều kiện biên** (viết bằng lời người đọc).
   - **Việc làm thử cụ thể** đã đem ra áp ngoài đời.
   - **Kết quả va chạm thực tế** (chỗ nào chạy mượt, chỗ nào vấp phản kháng hoặc tác dụng phụ).

> **Quy tắc chặn cứng:**
> - Những chương còn để trống `[ ]` chưa đọc hoặc chưa có *Kết quả va chạm thực tế* → **Loại thẳng khỏi mẻ đúc** (báo rõ lý do loại để người dùng không ảo tưởng).
> - Nếu toàn bộ cuốn sách chưa có thẻ nào được thử lửa thực tế → **Từ chối đúc ngay**, hướng dẫn người dùng quay lại `read-surgeon` chạy thử ít nhất 1 ca việc thật ngoài đời trước.

---

### Bước 2 — Tách Bạch "Sức Quét Của AI" và "Tay Lái Của Người"

Từ các thẻ đã vượt qua Bước 1 (cộng thêm mục `Sổ Điểm Mù Tô Sáng Cá Nhân` để biết những lỗi cực đoan người đọc hay mắc), chuyển hóa thành bảng phân vai trước khi viết file:

| Thành phần từ Nhật ký thực chiến | Biến thành cơ chế nào trong Skill mới? | Ai nắm quyền? |
| :--- | :--- | :--- |
| **Dấu hiệu nhận biết (`Nếu gặp A...`)** | Bộ radar quét triệu chứng trên bài toán/tài liệu/luồng việc mới mà người dùng đưa vào. | **AI tự động quét** |
| **Động tác giải quyết & Cơ chế (`→ làm B vì C`)** | Quy trình chẩn đoán từng bước và đề xuất phương án tháo gỡ cụ thể. | **AI đề xuất nháp** |
| **Điều kiện biên + Phản ứng phụ lúc làm thử** | **Chốt Phanh Đánh Đổi (Boundary Brake):** Cấm AI đề xuất cực đoan một chiều; buộc AI nêu rõ rủi ro nội bộ/ngoại lệ và hỏi người dùng chọn điểm cân bằng. | **Người dùng cầm lái chốt** |
| **Lỗi cắt lẹm / cực đoan từng vấp trong Sổ điểm mù** | Luật tự kiểm lỗi (Self-Check Guardrail) đặt cuối Skill để AI không bao giờ lặp lại đúng cái bẫy tư duy đó. | **Khóa cứng trong Skill** |

---

### Bước 3 — Đúc Bản Nháp Skill Có Sổ Truy Xuất Nguồn Gốc (`v1`, `v2`...)

1. Khởi tạo (hoặc nâng cấp phiên bản tiếp theo nếu Skill chủ đề đó đã tồn tại) tại:
   `<studio_root>/workspace/forged-skills/<skill-slug>/SKILL.md`
   theo đúng khuôn mẫu [forged-skill-template.md](./templates/forged-skill-template.md).
2. Cuối file Skill bắt buộc có bảng **Sổ Truy Xuất Thực Chứng (Provenance Ledger)** ghi rõ mỗi quy tắc trong Skill được đúc từ *Cuốn nào – Chương nào – Ca thử nghiệm thật ngày nào*. Khi sau này người dùng đọc thêm cuốn Vòng 2 qua `book-compass` và thử lửa xong, `practice-forge` sẽ **gộp bổ sung (nâng lên `v2`)** vào đúng Skill này thay vì đẻ thêm nhiều Skill vụn vặt trùng nhau.

---

### Bước 4 — Chạy Thử Lửa Ngay Trên 1 Ca Vấn Đề Mới (Dry-Run Co-Pilot Test)

Một Skill vừa đúc xong chưa được coi là đạt chuẩn nếu chưa chạy thử trước mặt người dùng:
1. Mời người dùng đưa **1 ca công việc / vấn đề thật đang gặp** (hoặc giả lập ngay 1 ca thực tế sát công việc của họ nếu họ muốn xem thử nghiệm ngay).
2. Chạy đúng quy trình của bản Skill vừa đúc:
   - Cho thấy AI quét nhanh và chỉ điểm các mắt xích lỗi theo quy tắc đã đúc như thế nào.
   - Cho thấy Skill **tự động phanh lại tại đúng Chốt Điều Kiện Biên** để hỏi ý kiến phán đoán của người dùng ra sao.
3. Sau khi người dùng ưng ý với màn phối hợp `Người + AI` đó, mới hỏi họ xem có muốn giữ ở ngăn nháp để đắp thêm chương sau hay kích hoạt chính thức vào bộ Skill hằng ngày trên máy.

---

## Kỷ Luật Giọng Huấn Luyện (Chống Văn Mẫu AI)

- **Chốt xong là dừng:** Trình bày xong bảng phân vai hoặc bài thử lửa thì dừng; không thêm đoạn tóm tắt lặp lại.
- **Chọn rõ một vế:** Tại vùng AI quét, chỉ rõ lỗi và phương án sửa; chỉ dừng hỏi ở đúng *Chốt Phanh Điều Kiện Biên*.
- **Vào thẳng vấn đề:** Bỏ lời khen xã giao và tuyệt đối không đưa văn mẫu AI (*"đóng vai trò then chốt"*, *"không chỉ X mà còn Y"*) vào Skill được đúc ra.
