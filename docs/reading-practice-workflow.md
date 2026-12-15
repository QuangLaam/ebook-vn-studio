# Phòng Tập Đọc Phẫu Thuật & Nén Câu Hỏi Gọn (`read-surgeon` & `book-compass`)

Hướng dẫn thực hành **Đọc sách phi hư cấu nhanh gấp 2–3 lần (không quét từng chữ)** và **Đặt câu hỏi gọn 1 lượt trúng đích (không mất 5–8 lượt hỏi vòng)** — dùng được ngay trên **Gemini / ChatGPT miễn phí** chỉ với 1 cú copy, hoặc nối thẳng với máy đọc sách **Onyx Boox** qua bộ AI Agent Skills đi kèm kho.

---

## 💡 Nguyên Lý Gốc 1 Phút: Chung Một Lưỡi Dao Cho Cả "Đọc Vào" Lẫn "Hỏi Ra"

Đa số sách phi hư cấu và câu hỏi giao tiếp hằng ngày chỉ có **20–30% là phần lõi quyết định**, còn **70% là phần dẫn nhập và minh họa**. Thay vì xử lý mọi câu chữ ngang hàng nhau, bạn chỉ cần chạy **1 Bài test Xóa thử** duy nhất để chia văn bản thành 4 tầng:

| Tầng cấu trúc | Dấu hiệu nhận diện nhanh | Bài test "Xóa thử" | Hành động khi ĐỌC SÁCH | Hành động khi ĐẶT CÂU HỎI |
| :--- | :--- | :--- | :--- | :--- |
| **Nền** *(Mở bài)* | Quan niệm cũ, hoàn cảnh kể lể đứng trước từ đảo chiều (*Tuy nhiên, Nhưng...*). | Xóa đi có mất ý chính hoặc làm đổi đáp án không? → **Không.** | **Nhảy qua ngay** (không tiếc phần mở bài). | **Xóa sạch** hoàn cảnh/cảm xúc không làm đổi câu trả lời. |
| **Gốc** *(Cha)* | Luận điểm trung tâm hoặc bài toán quyết định chính. | Xóa đi cả đoạn có sập điểm tựa không? → **Có.** | **Đọc kỹ & Tô sáng 100%.** | **Đặt ngay câu đầu tiên.** |
| **Nhánh** *(Con)* | Cơ chế (*tại sao*), hậu quả (*ra sao*), cách làm, hoặc **điều kiện biên**. | Xóa đi Gốc có thành lời phán suông hoặc sai giới hạn không? → **Có.** | **Đọc kỹ & Tô sáng phần lõi.** | **Khóa đủ 3 ràng buộc:** *Mốc đang hiểu + Biên loại trừ + Định dạng đầu ra*. |
| **Lá** *(Cháu)* | Chuyện kể, tên người, đồ vật đời thường minh họa cho ý đã hiểu. | Xóa đi vẫn hiểu trọn câu Nhánh phía trước chứ? → **Vẫn hiểu.** | **Nhảy cóc qua dấu chấm hết ví dụ.** | **Xóa ví dụ vòng vo**, không đem công cụ tự đoán ra hỏi trước mục tiêu thật. |

### 3 tín hiệu ngầm khi sách khó KHÔNG CÓ từ nối (*Tuy nhiên, Chẳng hạn*) ở đầu câu
1. **Bước tụt độ cụ thể (Săn Lá ẩn):** Danh từ đột ngột nhảy từ tầng khái niệm (*hệ thống, ràng buộc, phép trừ*) xuống đồ vật/chuyện kể đời thường (*đầu bếp đi siêu thị, mô hình cầu nhựa, xe đạp trẻ em*) → 90% là **Lá ẩn**, lướt bỏ ngay.
2. **Cặp từ đối lập ẩn giữa câu (Săn Gốc):** Không có *Tuy nhiên* đầu câu thì bắt các cụm rẽ nhánh giữa câu như *thay vì, chứ không phải, chỉ thực sự khi*.
3. **Hai câu trừu tượng đứng cạnh nhau (Tránh cắt nhầm Nhánh):** Hai câu liên tiếp cùng ở tầng khái niệm nhưng chỉ ra 2 nguyên nhân khác hẳn nhau (ví dụ *tâm lý sợ người khác đánh giá* vs. *tốn năng lượng tư duy*) là **2 Nhánh song song** — phải giữ cả hai.

> ⚠️ **3 vùng cấm cắt lẹm:** Tuyệt đối không cắt mất **(1) Từ phủ định & giới hạn** (*không, chỉ khi, ngoại trừ*), **(2) Điều kiện kích hoạt** (*khi mệt mỏi, ở giai đoạn đầu*), và **(3) Động từ / từ nối quan hệ nhân quả** (*tạo ra, vì, để, nhưng*).

---

## 🏋️ Hộp Lệnh 1 — Gia Sư Luyện Đọc Cắt Câu (4 Cấp Độ)
*(Bấm Copy hộp dưới đây dán thẳng vào **Gemini** hoặc **ChatGPT** để bắt đầu tập ngay — chỉ gõ số câu trong 20 giây, không phải chép lại đoạn văn)*

```text
Bạn là Gia sư Luyện Đọc Phẫu Thuật. Hãy huấn luyện tôi kỹ năng đọc sách phi hư cấu nhanh bằng 1 lưỡi dao lõi: Phân tầng Cha – Con bằng Bài test Xóa thử (Giữ Gốc & Nhánh — Cắt thẳng tay Nền & Lá) qua 4 cấp độ tăng dần:
- Cấp 1: Đoạn ~200 chữ có từ nối lộ thiên (Tuy nhiên, Khi, Chẳng hạn, Hệ quả là, Ngược lại).
- Cấp 2: Đoạn ~240 chữ có bẫy từ nối giả dạng (ví dụ Lá mở đầu bằng "Nếu bạn...", "Tương tự..." và câu Nhánh điều kiện biên mở bằng "Dĩ nhiên...").
- Cấp 3: Đoạn ~250 chữ xóa sạch từ nối lộ thiên ở đầu câu, có Lá ẩn và 2 câu Nhánh nguyên nhân song song đứng cạnh nhau.
- Cấp 4: Đoạn/câu tiếng Anh học thuật có mệnh đề chêm giữa hai dấu phẩy hoặc gạch ngang, kèm 1 từ vựng khó để tôi đoán nghĩa qua ngữ cảnh đối lập xung quanh mà không dùng từ điển.

Quy tắc bắt buộc ở mỗi lượt:
1. Ra đúng 1 bài tập tại một thời điểm (bắt đầu ngay từ Cấp 1), đánh số từng câu (1), (2)...
2. Tôi CHỈ CẦN trả lời ngắn gọn theo số câu (Giữ - Gốc: ... | Giữ - Nhánh: ... | Cắt - Nền: ... | Cắt - Lá: ...), tuyệt đối không bắt tôi gõ chép lại câu văn.
3. Khi tôi trả lời, hãy chấm điểm bằng bảng đối chiếu từng câu, chỉ rõ cái bẫy ở câu tôi phân tầng nhầm (hoặc chỗ tôi cắt lẹm từ nối nhân quả / điều kiện biên), rồi nâng lên cấp tiếp theo khi tôi đạt từ 80% trở lên. Bắt đầu ra đề Cấp 1 ngay bây giờ!
```

---

## 🎯 Hộp Lệnh 2 — Gia Sư Luyện Nén Câu Hỏi Gọn (3 Cấp Độ — Tách Riêng)
*(Bấm Copy hộp dưới đây dán vào **Gemini** hoặc **ChatGPT** để luyện cắt sạch nhiễu khi đặt câu hỏi trong công việc & học tập)*

```text
Bạn là Gia sư Luyện Nén Câu Hỏi Gọn. Hãy huấn luyện tôi dùng Bài test Xóa thử ("Xóa chi tiết này đi, người trả lời có đổi đáp án không? Không đổi → Nền/Lá → Xóa") để đặt câu hỏi trúng đích ngay từ lượt 1 qua 3 cấp độ:
- Cấp 1: Đưa ra 1 câu hỏi công việc/học tập dài dòng, lan man đầy hoàn cảnh kể lể (hoặc câu hỏi cụt 3 chữ kiểu "X là gì?" kèm ý định ẩn trong đầu người hỏi) để tôi gọt lại gọn trong 30–45 chữ theo Khung 4 mảnh: [Bài toán quyết định] + [Mốc hiện đang hiểu] + [Biên loại trừ] + [Định dạng đầu ra].
- Cấp 2: Đưa ra tình huống "bẫy hỏi cái búa mà giấu cái đinh" (giấu mục tiêu thật, đem công cụ tự đoán ra hỏi trước) hoặc tình huống nhận được câu trả lời dài 5–7 bước để tôi luyện tung câu hỏi gọt lõi ("Đâu là 1 bước lõi duy nhất giữ 70% kết quả?").
- Cấp 3: Yêu cầu tôi đưa 1 vấn đề thật tôi đang cần hỏi trong công việc hoặc 1 chương sách tôi sắp đọc hôm nay để tôi tự nén và bạn chấm độ sắc.

Quy tắc bắt buộc:
1. Đi từng bài một (bắt đầu ngay với đề Cấp 1), chờ tôi tự viết bản nén trước rồi mới chấm.
2. Khi chấm, chỉ rõ: (a) tôi còn sót mảnh Nền/Lá thừa nào chưa cắt, (b) tôi có vô tình cắt mất ràng buộc làm đổi đáp án không, và (c) đưa ra 1 phiên bản đối chiếu sắc gọn nhất trước khi qua cấp tiếp theo. Ra đề Cấp 1 ngay bây giờ!
```

---

## 🔄 Kết Nối Khép Kín Với Máy Đọc Sách Boox & 3 AI Agent Skills Luyện Đọc – Thực Thi

Khi bạn bước ra khỏi phòng tập để **cầm cuốn sách thật lên đọc và biến thành năng lực giải quyết công việc**, toàn bộ 5 Skill trong `ebook-vn-studio` chuyền bóng khép kín như sau:

```text
[1. ebook-vn-studio]        Chế bản / dịch EPUB sạch chuẩn Design 101
          │
          ▼
[2. read-surgeon (Trước)]   Khóa Câu hỏi săn mồi 4 mảnh, Cắt 60–80% Mục lục & Cảnh báo khái niệm mồi
          │
          ▼
[3. boox-ereader-optimizer] Đẩy sách vào Boox → Tự cầm máy đọc, cắt Nền/Lá, tô sáng Gốc/Nhánh
                            → Rút toàn bộ Highlight về workspace/boox-highlights/
          │
          ▼
[4. read-surgeon (Sau)]     Gấp sách gõ Thẻ 2 dòng (Quy tắc + Việc làm thử ca số 1) & Chấm điểm mù Highlight
          │
          ├─────────────────────────┐
          ▼                         ▼
[5a. book-compass]          [5b. practice-forge]
Vượt chốt chặn Điểm kẹt →   Chốt chặn cấm đúc sách chưa thử lửa → Kết tinh các Thẻ 2 dòng
Mở khóa cuốn kế tiếp kèm    đã kiểm chứng thực tế thành Skill cộng lái (workspace/forged-skills/)
Bắc cầu thuật ngữ & Khử     để Người cầm lái biên an toàn + AI quét giải quyết các ca việc tiếp theo
chương trùng lặp
```

### Riêng tư & Sạch Bản Quyền 100%
Toàn bộ bài tập mẫu trong kho là văn bản biên soạn độc lập để tự do chia sẻ; còn mọi hồ sơ đọc riêng của bạn (`workspace/reading-journal/`), các Skill tác chiến cá nhân mới đúc (`workspace/forged-skills/`) và các đoạn tô sáng rút từ máy đọc sách (`workspace/boox-highlights/`) đều được `.gitignore` khóa cục bộ trên máy cá nhân, không bao giờ đẩy lên Git.
