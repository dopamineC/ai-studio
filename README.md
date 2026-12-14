# AI Software Studio

1. Tạo và kích hoạt venv Python 3.11 tại `D:\Projects\ai-studio`: `py -3.11 -m venv venv` -> `.\venv\Scripts\Activate.ps1`
2. Cài thư viện: `pip install -r requirements.txt`
3. Cài trình duyệt cho Tester (tùy chọn): `pip install playwright` rồi `playwright install chromium`
4. Cấu hình `.env`: `copy .env.example .env`, điền `GROQ_API_KEY` (hoặc `GEMINI_API_KEY` / `OPENROUTER_API_KEY`)
5. Chạy giao diện web Streamlit: `streamlit run app.py`
6. Chạy kiểm thử đơn vị (không tốn quota): `python -m pytest tests/ -v`
7. Chạy lại riêng từng stage trên dự án có sẵn (tiết kiệm quota):
   - CLI: `python run_stage.py --project <ten_du_an> --stage designer|dev|tester`
   - Giao diện Streamlit: chọn dự án ở sidebar -> mục **Chạy lại riêng stage** -> chọn stage (`designer` / `dev` / `tester`) -> bấm **Chạy lại stage đã chọn**.
8. **Văn phòng Pixel 2D (`pixel_office`)**:
   - Tab đầu tiên **Văn phòng** (bố cục `7:3`): cảnh pixel sống tự nhiên bên trái + thẻ **Giao việc** bên phải; tab **Sản phẩm** chứa xem trước, file, báo cáo Tester và nút chạy lại từng stage.
   - Bấm **Hội thoại** / **Đi lại tự nhiên** trên thanh điều khiển cảnh để bật/tắt nhanh khi trình bày; thêm câu thoại tại `pixel_office/chatter.json` (`<= 40` ký tự/câu).
   - Dự phòng máy yếu/giật hoặc thiếu sprite: đặt `PIXEL_OFFICE_NO_ASSETS=1` để dùng hình vẽ `fillRect` siêu nhẹ; xem thêm `pixel_office/assets/README_ASSETS.md`.
