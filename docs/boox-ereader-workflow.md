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
     * Chọn **Quét** → **Quét lại thư viện** (để nạp toàn bộ sách mới chép qua cáp vào kệ) rồi **Quét bìa sách** để bung ảnh bìa thật cho toàn bộ kệ. *(Hoặc chạy `./skills/boox-ereader-optimizer/scripts/boox-optimize.sh rescan-library` — script sẽ tự động làm cả hai bước.)*
     * Bấm biểu tượng **Lưới/Danh sách** ở góc dưới phải để chuyển sang **Chế độ Danh sách** (hiện đủ tên sách dài + tác giả + dung lượng + `% tiến độ`).
     * Vào `≡` → **Lọc và Phân loại** → sắp xếp theo **Thời gian đọc** (giảm dần) để sách đang đọc luôn nổi lên Trang 1.

---

## 📖 Mẹo đọc, dịch & rút Highlight hằng ngày

* **Vuốt chạm chuẩn Boox Go 6 (gọn 1 nơi tại `boox-ux.preset.json`):**
  * Vuốt xuống **ở phần giữa trang** *(cách xa mép trên để không bao giờ kéo nhầm khung thông báo Boox)*: Mở **Menu KOReader + thanh Cỡ chữ (`AA`)** cùng lúc.
  * Vuốt lên **ở phần giữa trang** *(góc dưới-phải để trống hoàn toàn cho cử chỉ Quay lại của Boox)*: Mở nhanh riêng thanh **Cỡ chữ (`AA`)**.
  * Vuốt xuống **sát mép trên-phải**: Mở **Menu máy Boox** (Wi-Fi, Bluetooth, Đèn nền, Làm tươi E-Ink).
  * Chạm **trái / phải (kể cả góc)**: Luôn lật trang trước / sau (không bật nhầm menu).
  * **Cử chỉ Quay lại (Back):** Thoát thẳng khỏi sách về lại **Thư viện Boox** trong 1 thao tác (tự lưu tiến độ & highlight).
  * Đổi nhanh / kiểm chứng / hoàn tác cấu hình vuốt chạm & tô sáng:
    ```bash
    ./skills/boox-ereader-optimizer/scripts/boox-optimize.sh apply-ux --warm-translate
    ./skills/boox-ereader-optimizer/scripts/boox-optimize.sh verify-ux
    ./skills/boox-ereader-optimizer/scripts/boox-optimize.sh undo-ux
    ```
* **Tô sáng (Highlight) nhanh 1 chạm:** Chạm giữ **~0,3 giây** rồi kéo bôi đen từ **2 từ trở lên** và thả tay (trong vòng 4 giây) → lưu Highlight ngay lập tức (không bật nhầm hộp dịch, không giật lag). Nếu muốn bật menu chọn ngay, giữ yên ở từ cuối > 4 giây hoặc chạm nhẹ vào đoạn đã Highlight.
* **Chỉnh cỡ chữ:** Vuốt lên (hoặc vuốt xuống) **ở giữa trang**, hoặc **chụm/banh 2 ngón tay** trực tiếp trên trang chữ. Không vuốt ở góc dưới-phải để tránh kích hoạt nhầm nút Quay lại của máy Boox.
* **Dịch cả câu / đoạn văn & Ghi chú (Không giới hạn 500 từ):** Chạm nhẹ vào đoạn đã Highlight → hộp thoại tự bật **né lên/xuống khỏi đoạn chữ** (`gesture`) → bấm **Dịch** (hoặc **Ghi chú** / **Xóa**). Có Wi-Fi sẽ hiện hộp dịch nội bộ KOReader (kèm nút **Lưu bản dịch chính vào ghi chú**); tắt Wi-Fi thì plugin `offlinetranslate.koplugin` tự đóng sạch hộp thoại KOReader rồi mở thẻ nổi **Google Dịch Offline** không bị chồng đè.
* **Tra 1 từ đơn (100% Offline, không nhảy nhầm khi đọc sách Tiếng Việt):** Chạm giữ 1 từ rồi thả → hiện menu gọn ngay cạnh từ để chọn **Từ điển** (Anh–Việt 235.561 từ offline) / **Dịch** / **Đánh dấu**.
* **Chép sách mới sang Boox (chống trùng tự động & hiện ngay trong Thư viện):**
  ```bash
  ./skills/boox-ereader-optimizer/scripts/boox-optimize.sh push-book "/duong/dan/sach.epub"
  # Hoặc chép nhiều cuốn cùng lúc:
  ./skills/boox-ereader-optimizer/scripts/boox-optimize.sh sync-books "/duong/dan/sach1.epub" "/duong/dan/sach2.epub"
  ```
  *(Lưu ý kỹ thuật: Chép sách bằng `adb push` thông thường không tự kích hoạt bộ quét nội bộ của Boox Library nên sách mới dễ bị ẩn khỏi kệ; lệnh `push-book` / `sync-books` đã tự động lọc trùng và chạy `rescan-library` sau khi chép xong.)*
* **Rút toàn bộ Highlight ra file Markdown (`.md`) trên máy tính:**
  ```bash
  ./skills/boox-ereader-optimizer/scripts/boox-optimize.sh highlights
  ```
  *(Xuất từng file `.md` theo tên sách và file tổng hợp `ALL-HIGHLIGHTS.md` vào thư mục `workspace/boox-highlights/`).*
* **Khôi phục về nguyên trạng ban đầu (100% an toàn):**
  ```bash
  ./skills/boox-ereader-optimizer/scripts/boox-optimize.sh restore
  ```
