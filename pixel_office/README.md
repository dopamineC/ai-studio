# Văn phòng Pixel 2D (`pixel_office`)

Lấy cảm hứng từ Pixel Agents (MIT).
Tài nguyên đồ họa nhân vật & nội thất: **MetroCity** (miễn phí, JIK-A-4 — xem chi tiết tại `pixel_office/assets/CREDITS.md`), được nhúng base64 vào HTML tự chứa (không phụ thuộc mạng/CDN).

## Kiến trúc
- **Lưới & Tỷ lệ:** Canvas gốc `20 x 12` ô, mỗi ô `16px` (`320 x 192px`), đặt `image-rendering: pixelated` và tự phóng to theo bội số nguyên (`1x..4x`) dựa trên bề rộng khung chứa (không cuộn ngang ở `375px` và `1280px`).
- **Tìm đường BFS:** Hàm `bfsPath(sx, sy, tx, ty)` trên lưới `20 x 12` tránh các ô vật cản (`solid[y][x] === 1`: tường, bàn, bàn tròn, cây, máy pha cà phê).
- **Máy trạng thái nhân vật:**
  - `idle`: đứng/nghỉ tại khu vực lounge.
  - `walking`: di chuyển theo đường BFS với hoạt ảnh 2 frame.
  - `working`: ngồi tại bàn, gõ phím 2 frame, hiện bong bóng chữ ngắn (`<= 80` ký tự).
  - `waiting`: hiển thị dấu ba chấm vàng (`...`).
  - `error`: hiển thị dấu `!` đỏ và rung nhẹ (tự tắt rung khi `prefers-reduced-motion: reduce`).
  - `done`: hiển thị dấu tick xanh (`✓`).
- **Luồng chuyển giao & sửa lỗi:** Khi `stage_end`, nhân vật đi tới bàn người kế tiếp mang biểu tượng tài liệu rồi quay về khu nghỉ. Khi `tester_fail`, Tester đi tới bàn Dev với biểu tượng `!` đỏ. Khi `tester_pass` / `run_end`, cả 4 nhân vật tụ họp quanh bàn tròn ăn mừng.

## Cách thêm trạng thái hoặc đồ nội thất
- **Thêm đồ nội thất:** thêm phần tử vào mảng `furniture` trong `pixel_office/renderer.py` (tự động đánh dấu `solid`) và vẽ nhánh `else if (f.type === "...")` trong `drawScene()`.
- **Thêm trạng thái:** cập nhật nhánh `applyEvent(ev)` và phần vẽ huy hiệu ở cuối `drawAgent()` trong `pixel_office/renderer.py`.

## Định dạng sự kiện (`replay_demo.json`)
Mỗi sự kiện là một JSON object:
```json
{
  "t": 0,
  "stage": "pm",
  "type": "stage_start",
  "message": "Đang phân tích yêu cầu và viết spec.md...",
  "requests": 1,
  "tokens": 1100
}
```
- `stage`: `"pm" | "designer" | "dev" | "tester" | "all"`
- `type`: `"stage_start" | "stage_end" | "tester_fail" | "tester_pass" | "run_end"`
- `message`: chuỗi tối đa 80 ký tự.
