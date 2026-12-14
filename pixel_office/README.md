# Văn phòng Pixel 2D (`pixel_office`)

Lấy cảm hứng từ Pixel Agents (MIT).
Tài nguyên đồ họa ngoài được loại khỏi git (`.gitignore`); xem hướng dẫn tải & giấy phép tại `pixel_office/assets/README_ASSETS.md` và `pixel_office/assets/CREDITS.md`. Nếu máy chưa có sprite, `render_office_html()` tự động chuyển sang **chế độ hình vẽ đơn giản (`fillRect`)** và hiển thị thông báo trên HUD.

## Kiến trúc (Nấc 1 & Nấc 2)
- **Lưới & Tỷ lệ:** Canvas gốc `28 x 15` ô (`448 x 240px`), 2 phòng (phòng làm việc bên trái + phòng họp tròn bên phải nối qua cửa `y = 6..9`), `image-rendering: pixelated`, không cuộn ngang ở `375px` và `1280px`.
- **Tìm đường thẳng tối thiểu rẽ ngoặt:** `bfsPath(sx, sy, tx, ty)` ưu tiên đi thẳng để tránh nhân vật xoay hướng zig-zag.
- **Luồng sự kiện live (`Nấc 2`):**
  - `workflow.py` (`OfficeEventEmitter`) phát sự kiện thread-safe tại các mốc `run_start`, `stage_start`, `stage_end`, `tester_fail`, `fix_round`, `tester_pass`, `run_end` (luôn phát trong `try/finally`), ghi ra `output/<project>/events.json` và đẩy vào `LiveEventServer` (`pixel_office/live_server.py`, chỉ nghe `127.0.0.1` cổng tự chọn).
  - Iframe trong tab **Văn phòng** poll `/events?since=<idx>` mỗi `350ms` nên đổi trạng thái trong `< 0.5s` mà không nháy lại iframe; khi chuyển tab quay lại sẽ dùng `resume=True` tua nhanh tới trạng thái hiện tại.
- **Chạy thử & Xem lại (không tốn quota):**
  - Bấm **"Chạy thử (không tốn request)"** trong tab **Văn phòng** để phát `replay_demo.json` qua đúng đường ống live.
  - Chọn dự án cũ ở sidebar để phát lại `output/<project>/events.json` (dự án cũ chưa có `events.json` sẽ báo rõ và dùng kịch bản mẫu).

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
