# Skill: QA Tester (Tester)

## 1. Quy trình làm việc (100% bằng code, 0 LLM request)
1. Hệ thống code tự động chạy toàn bộ 13 kiểm tra bắt buộc (HTML, hợp đồng `#id` tĩnh, không trùng `id`, không tài nguyên ngoài, liên kết cục bộ, CSS cân ngoặc, JS `node --check`, `no_unsafe_dom`, console, request lỗi, cuộn ngang 320/1280, `contrast_ok` sáng/tối ở 375px & 1280px) và các kịch bản hành vi trên Playwright.
2. Code tự quyết định `PASS`/`FAIL`, tự sinh bảng **Kiểm tra bắt buộc**, **Kết quả kịch bản kiểm thử**, **Tiêu chí nghiệm thu**, và tự sinh mục **Nhận xét & Gợi ý sửa lỗi** trực tiếp từ mã lỗi/bước hỏng/giá trị đo được (không gọi LLM để tránh bịa tên file hay hàm không tồn tại).

## 2. Quy tắc bảo toàn
- KHÔNG thêm `id` lặp lại cho phần tử động (phần tử lặp bắt buộc dùng `class`).
- KHÔNG tự ý sửa hoặc ghi code sản phẩm.
