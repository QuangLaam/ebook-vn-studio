# Tối ưu Máy đọc sách Onyx Boox Go 6 (KOReader, Từ điển Anh–Việt 235k & Dịch đoạn văn Offline)

Hướng dẫn hoàn chỉnh cho người dùng **Onyx Boox Go 6** (và các máy Boox dòng Poke / Page / Leaf / Palma / Go Color 7 chạy Boox OS 3.5–4.x) giải quyết triệt để 4 vấn đề phổ biến:
1. Máy 2GB RAM bị lag/đơ do tiến trình chạy ngầm và trình đọc mặc định nặng.
2. Đọc sách tiếng Anh khó khăn hoặc bị giới hạn **500 từ/ngày** (hoặc tốn phí Dịch AI) của Boox.
3. Cài KOReader xong nhưng không đồng bộ `% tiến độ` về `Thư viện` chính và khó chỉnh cỡ chữ do vướng cử chỉ vuốt đáy `BOOX EinkWise`.
4. Khó rút Highlight & Ghi chú ra file sạch để ôn tập.

---

## 📊 Hiệu quả đo thực tế trên Boox Go 6 (`1.8 GB` RAM khả dụng)

| Hạng mục | Trước tối ưu (Mặc định) | Sau tối ưu (`boox-optimize.sh`) |
| :--- | :---: | :---: |
| **RAM trình đọc khi mở EPUB** | **`~505 MB`** *(NeoReader `389 MB` + `KTranslate 116 MB`)* | **`~88 MB`** *(KOReader)* |
| **CH Play + Trình duyệt chạy ngầm** | **`~167 MB`** | **`0 MB`** *(tự thu hồi khi đóng)* |
| **Google Play Services + Rác hệ thống** | **`~215 MB`** | **`~59 MB`** *(đóng băng 18 gói thừa)* |
| **RAM trống khả dụng khi đọc sách** | `~152 MB` *(thường xuyên nghẽn ZRAM)* | **`~769 MB`** *(lật trang < 0.05s)* |
| **Dịch từ & dịch đoạn Tiếng Anh** | Giới hạn 500 từ/ngày / tốn phí AI | **235.561 từ Offline + Dịch đoạn 0 giới hạn (cả khi tắt Wi-Fi)** |

---

## 🚀 Cài đặt nhanh (Không cần cài Calibre)

### Bước 1: Bật Gỡ lỗi USB trên Boox Go 6 (1 lần)
1. Ở thanh menu dưới cùng màn hình Boox, chạm tab **Ứng dụng** (biểu tượng khối hộp thứ 4).
2. Chạm biểu tượng **3 gạch ngang (`≡`)** góc trên phải → **Quản lý ứng dụng** → gạt bật **Chế độ gỡ lỗi USB**.
   *(Nếu Firmware ẩn nút này: vào **Thông tin ứng dụng** → bấm dấu `⋮` góc trên phải chọn **Hiển thị hệ thống** → tìm app **Cài đặt** → **Mở** → **Giới thiệu về thiết bị** → chạm **7 lần** vào **Số bản dựng** → quay lại **Hệ thống → Tùy chọn nhà phát triển** → bật **Gỡ lỗi USB**).*
3. Cắm cáp USB-C (loại có truyền dữ liệu) nối Boox với máy Mac hoặc Linux/WSL → trên màn hình Boox tích **Luôn cho phép từ máy tính này** → bấm **Cho phép**.

### Bước 2: Chạy cài đặt (Chọn 1 trong 2 cách)

#### Cách A — Chạy 1 dòng lệnh trong Terminal (macOS / Linux / WSL)
```bash
git clone https://github.com/QuangLaam/ebook-vn-studio.git
cd ebook-vn-studio
./skills/boox-ereader-optimizer/scripts/boox-optimize.sh apply
```
*(Nếu dùng Linux/WSL, cài `adb` trước bằng `sudo apt-get update && sudo apt-get install -y adb`; trên macOS có Homebrew script sẽ tự cài `android-platform-tools` giúp bạn).*

#### Cách B — Dùng với AI Agent (Antigravity / Claude Code / Cursor / Gemini CLI)
Sau khi `git clone`, gắn skill vào thư mục cấu hình AI (ví dụ với Antigravity):
```bash
ln -sfn "$(pwd)/skills/boox-ereader-optimizer" ~/.gemini/config/skills/boox-ereader-optimizer
```
Rồi chỉ cần cắm cáp và nhắn cho Agent: *"Tối ưu máy đọc sách Boox và cài KOReader + từ điển dịch giúp tôi"*.

---

## 📱 4 chạm hoàn tất trên màn hình Boox (Chỉ làm 1 lần sau khi chạy script)

1. **Mở khóa chạy cho 3 app mới (`Unfreeze`):**
   * Vào tab **Ứng dụng**, nhấn giữ lần lượt biểu tượng **KOReader**, **Dịch (Google Translate)** và **Onyx Sync** → chọn **Unfreeze** (để Boox OS không tự đóng băng app mới cài).
2. **Nạp gói Dịch Tiếng Việt không cần mạng:**
   * Mở ứng dụng **Dịch** lên 1 lần → tải gói **Tiếng Việt ngoại tuyến (~45 MB)** và chọn sẵn cặp ngôn ngữ **`Anh` → `Việt`** trên thẻ dịch nổi *(không để "Phát hiện ngôn ngữ" khi tắt Wi-Fi)*.
3. **Đặt KOReader làm trình đọc mặc định từ `Thư viện` chính:**
   * Về tab **Thư viện**, nhấn giữ vào bìa 1 cuốn sách `.epub` bất kỳ → chọn **Mở bằng** → chọn **KOReader** và tích **Đặt làm mặc định**.
4. **Làm đẹp `Thư viện` chính & xếp sách Đang đọc lên đầu:**
   * Bấm menu **`≡`** góc trên phải tab **Thư viện**:
     * Chọn **Cài đặt thư viện** → **Tiêu đề sách** → chọn hiển thị theo **Tiêu đề sách** (thay vì *Tên tệp tin* bị cắt cụt).
     * Chọn **Quét** → **Quét bìa sách** để bung ảnh bìa thật cho toàn bộ kệ.
     * Bấm biểu tượng **Lưới/Danh sách** ở góc dưới phải để chuyển sang **Chế độ Danh sách** (hiện đủ tên sách dài + tác giả + dung lượng + `% tiến độ`).
     * Vào `≡` → **Lọc và Phân loại** → sắp xếp theo **Thời gian đọc** (giảm dần) để sách đang đọc luôn nổi lên Trang 1.

---

## 📖 Mẹo đọc, dịch & rút Highlight hằng ngày

* **Chỉnh cỡ chữ không bị `BOOX EinkWise` che:** Chạm nhẹ 1 cái **ngay giữa trang sách** để mở bảng **`AA` Cỡ chữ**, hoặc **chụm/banh 2 ngón tay** trực tiếp trên trang chữ.
* **Tra 1 từ đơn (100% Offline):** Chạm giữ 1 từ → hiện ngay nghĩa **Từ điển Anh–Việt 235.561 từ** kèm phiên âm và ví dụ.
* **Dịch cả câu / đoạn văn (Không giới hạn 500 từ):** Kéo bôi đen từ **2 từ trở lên rồi thả tay** → có Wi-Fi thì hiện hộp dịch nội bộ KOReader; tắt Wi-Fi thì plugin `offlinetranslate.koplugin` tự bật thẻ nổi **Google Dịch Offline** ngay trên trang sách!
* **Tô sáng (Highlight) kèm bản dịch:** Kéo bôi đen đoạn văn rồi giữ yên ngón tay ở từ cuối ~1 giây để hiện menu **Tô sáng / Thêm ghi chú**; hoặc bấm **Lưu bản dịch chính vào ghi chú** ngay dưới hộp dịch.
* **Rút toàn bộ Highlight ra file Markdown (`.md`) trên máy tính:**
  ```bash
  ./skills/boox-ereader-optimizer/scripts/boox-optimize.sh highlights
  ```
  *(Xuất từng file `.md` theo tên sách và file tổng hợp `ALL-HIGHLIGHTS.md` vào thư mục `workspace/boox-highlights/`).*
* **Khôi phục về nguyên trạng ban đầu (100% an toàn):**
  ```bash
  ./skills/boox-ereader-optimizer/scripts/boox-optimize.sh restore
  ```
