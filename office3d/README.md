# Văn phòng 3D (Claw3D Adapter — Nấc 1)

Adapter WebSocket nhẹ (`office3d/gateway.js`) giả lập 4 agent của AI Software Studio (**PM**, **Designer**, **Dev**, **Tester**) theo giao thức `Demo backend` của Claw3D, dùng thư viện `ws` có sẵn trong `CLAW3D_DIR`.

## Cách chạy nhanh nhất (Double-click / CMD)
- **Khởi động tất cả:** chạy `office3d\start-all.cmd` (tự đặt `CLAW3D_DIR`, `UPSTREAM_ALLOWLIST=localhost,127.0.0.1`, kiểm tra cổng trống, mở 2 cửa sổ Gateway + Claw3D và tự mở trình duyệt tới `http://localhost:3000/office`).
- **Tắt tất cả:** chạy `office3d\stop-all.cmd` (chỉ tắt tiến trình giữ cổng `3000` và `18789`, không tắt `node.exe` lạ).

## Lệnh chạy thủ công

### PowerShell
1. **Gateway (replay kịch bản `office3d/replay.json`):**
   ```powershell
   $env:CLAW3D_DIR="D:\Projects\claw3d-demo"
   node D:\Projects\ai-studio\office3d\gateway.js --replay --speed 1.0 --verbose
   ```
2. **Claw3D bản production (`UPSTREAM_ALLOWLIST` bắt buộc trong production):**
   ```powershell
   cd D:\Projects\claw3d-demo
   $env:UPSTREAM_ALLOWLIST="localhost,127.0.0.1"
   npm run build   # chỉ cần chạy 1 lần
   npm run start
   ```
3. **Mở trình duyệt:** `http://localhost:3000/office`

### CMD (Command Prompt)
1. **Gateway:**
   ```cmd
   set CLAW3D_DIR=D:\Projects\claw3d-demo
   node D:\Projects\ai-studio\office3d\gateway.js --replay --speed 1.0 --verbose
   ```
2. **Claw3D bản production:**
   ```cmd
   cd /d D:\Projects\claw3d-demo
   set UPSTREAM_ALLOWLIST=localhost,127.0.0.1
   npm run start
   ```

## Thao tác bấm trên giao diện Claw3D
1. Mở `http://localhost:3000/office` (mặc định đang chọn `openclaw`).
2. Bấm **`Demo backend`** (kiểm tra dòng `Selected backend: demo`).
3. Kiểm tra URL là `ws://localhost:18789`, để **trống** ô token.
4. Bấm **`Connect`** → đợi vài giây thấy `DEMO • CONNECTED` và **4 nhân vật** (`PM`, `Designer`, `Dev`, `Tester`).

## Lưu ý RAM (`npm run dev` vs `npm run start`)
- `npm run dev`: tiến trình `node` tốn ~**2,053 MB** (~2.05 GB), `chrome` ~1,123 MB.
- `npm run build` + `npm run start`: tiến trình `node` chỉ tốn ~**304 MB** (nhẹ hơn gần **7 lần**), `chrome` ~**870–880 MB**, RAM hệ thống còn trống ~**4.1–5.0 GB** (trên máy 16 GB).
