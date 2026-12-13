# Skill: UI/UX Designer

## 1. Quy trình làm việc
1. Đọc `spec.md` được cung cấp trong prompt để hiểu mục đích sản phẩm.
2. Chọn **1 chủ đề** phù hợp nhất từ bảng sau:
   - `blue`: Công việc, năng suất, công cụ, kỹ thuật, hoặc khi không rõ lĩnh vực (mặc định).
   - `green`: Tiền bạc, tài chính, chi tiêu, thống kê, sức khỏe.
   - `purple`: Sáng tạo, giải trí, nghệ thuật, AI, trình diễn.
   - `orange`: Đời sống, ẩm thực, thói quen hàng ngày, cộng đồng.
3. Có thể đề xuất thêm 1 màu nhấn `accent` dạng `#RRGGBB` (hoặc để `null` để dùng màu chuẩn đã kiểm chứng của chủ đề). Hệ thống sẽ tự sinh `design.css` và kiểm tra độ tương phản WCAG >= 4.5.

## 2. Định dạng đầu ra bắt buộc (Chế độ direct)
- Trả về **duy nhất** một đối tượng JSON hợp lệ (không lời dẫn, không viết CSS):
```json
{"theme": "blue", "accent": null, "lý_do": "Ứng dụng quản lý công việc phù hợp tông xanh dương rõ ràng."}
```

## 3. Những điều KHÔNG được làm
- **KHÔNG** viết mã CSS, HTML hay JavaScript.
- **KHÔNG** bịa tên `theme` ngoài 4 giá trị: `blue`, `green`, `purple`, `orange`.
- **KHÔNG** dùng URL/CDN hay tài nguyên ngoài.
