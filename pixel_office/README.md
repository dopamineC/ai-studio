# Văn phòng Pixel 2D (`pixel_office`)

Lấy cảm hứng từ Pixel Agents (MIT).
Tài nguyên đồ họa ngoài được loại khỏi git (`.gitignore`); xem hướng dẫn tải & giấy phép tại `pixel_office/assets/README_ASSETS.md` và `pixel_office/assets/CREDITS.md`. Nếu máy chưa có sprite, `render_office_html()` tự động chuyển sang **chế độ hình vẽ đơn giản (`fillRect`)** và hiển thị thông báo trên HUD.

## Bố cục & Chế độ sống tự nhiên
- **Bố cục trung tâm (`app.py`):** Tab đầu tiên là **Văn phòng** chia 2 cột `7:3` (cảnh pixel bên trái dùng HTML ổn định không nháy khi rerun; thẻ **Giao việc** bên phải). Tab thứ hai là **Sản phẩm** (xem trước, file, báo cáo Tester, ảnh chụp, chạy lại từng stage và phát lại `events.json`).
- **Định nghĩa vật thể & chỗ ngồi (`FURNITURE`, `SEATS` trong `renderer.py`):** Mọi vật thể (bàn, ghế, sofa, tủ, cây, máy lọc nước, thùng rác) khai báo tập trung với `footprint` (ô chặn), `pad` (lề đệm px), `zBaseY` (độ sâu Y-sort). Mỗi ghế trong `SEATS` có `chairTile`, `approach` (ô tiếp cận để trượt 0.25s vào ghế), `seatPx`, `dir`, `sinkPx`, `cropH` và tách 2 lớp khi quay lên (`backClipH`) để lưng ghế/mặt bàn che đúng phần thân dưới nhân vật.
- **Chế độ gỡ lỗi (`?debug=1` hoặc phím `D`):** Vẽ chồng lưới ô chặn, `footprint` + lề đệm, hộp chân nhân vật (`10x6px`), điểm neo ngồi + ô tiếp cận + hướng ngồi và đường đi BFS.
- **Đạo diễn sống tự nhiên (`renderer.py`):** Khi mở trang không có lượt chạy, nhân vật tự động dạo quanh các điểm (máy lọc nước, sofa, tủ sách, bảng trắng, máy in, cây cảnh), ngồi làm việc nhẹ và trò chuyện 2–4 câu theo cặp vai trò/bối cảnh. Khi có `stage_start`, nhân vật hủy hoạt động rảnh và đi bộ từ vị trí hiện tại về bàn (không dịch chuyển tức thời). Sau `run_end`, giữ dòng `"Lượt gần nhất: ..."` rồi tản ra sống tiếp từ chỗ đang đứng.
- **Tắt/bật hội thoại & tối ưu hiệu năng:** Dùng 2 nút **Hội thoại: Bật/Tắt** và **Đi lại tự nhiên: Bật/Tắt** ngay trên thanh điều khiển cảnh. Logic chạy ở `30 Hz` và tự tạm dừng khi tab ẩn (`document.hidden`) hoặc iframe nằm ngoài khung nhìn (`IntersectionObserver`).
- **Thêm câu mẫu (`pixel_office/chatter.json`):** Thêm câu tiếng Việt `<= 40` ký tự vào các nhóm `contexts` (`startup`, `idle_general`, `after_pass_r1`, `after_fix_pass`, `after_quota_error`, `after_request_limit`) hoặc `pairs` (`pm_dev`, `dev_tester`, ...); chỉ được dùng chỗ trống an toàn `{fix_round}` và `{requests}`.

## Luồng sự kiện live (`LiveEventServer`)
- `workflow.py` (`OfficeEventEmitter`) phát sự kiện thread-safe (`run_start`, `stage_start`, `stage_end`, `tester_fail`, `fix_round`, `tester_pass`, `run_end`), ghi `output/<project>/events.json` và đẩy vào `LiveEventServer` (`127.0.0.1`, cổng tự chọn, yêu cầu token ngẫu nhiên & khóa CORS chỉ cho localhost).
- Nhãn HUD: `SỐNG TỰ NHIÊN`, `KỊCH BẢN MẪU`, `LƯỢT THẬT`, `XEM LẠI`.

## Định dạng sự kiện (`events.json` / `replay_demo.json`)
```json
{
  "t": 0.12,
  "stage": "pm",
  "type": "stage_start",
  "message": "Đang chạy PM...",
  "requests": 1,
  "tokens": 1100,
  "run_id": "a1b2c3d4",
  "fix_round": 0
}
```
- `stage`: `"pm" | "designer" | "dev" | "tester" | "all"`
- `type`: `"run_start" | "stage_start" | "stage_end" | "tester_fail" | "fix_round" | "tester_pass" | "run_end"`
- `message`: chuỗi tối đa 80 ký tự, đã qua `mask_secrets`.
