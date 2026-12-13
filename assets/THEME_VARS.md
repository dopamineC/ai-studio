# Biến chủ đề Pico.css v2.1.1 cho Designer

## 1. Quy tắc selector bắt buộc (độ đặc hiệu >= Pico v2.1.1)
Pico `2.1.1` khai báo biến sáng trên `:root:not([data-theme=dark]), [data-theme=light]` (đặc hiệu `(0,2,0)`).
Do đó, `design.css` (đặt **sau** `vendor-pico.css`) **BẮT BUỘC** dùng selector:
- Chế độ sáng: `:root:not([data-theme="dark"]), [data-theme="light"]`
- Chế độ tối: `:root[data-theme="dark"], [data-theme="dark"]`

## 2. Danh sách biến `--pico-*` được phép ghi đè (đã kiểm chứng trong `pico.min.css` v2.1.1)
- `--pico-primary`: Màu nhấn chính (link, viền focus)
- `--pico-primary-background`: Màu nền nút chính (`button`, `[role="button"]`)
- `--pico-primary-hover`: Màu chữ link khi hover
- `--pico-primary-hover-background`: Màu nền nút chính khi hover
- `--pico-primary-focus`: Màu đổ bóng focus
- `--pico-primary-inverse`: Màu chữ trên nền `--pico-primary-background`
- `--pico-background-color`: Màu nền trang chính
- `--pico-color`: Màu chữ nội dung chính
- `--pico-muted-color`: Màu chữ phụ/mô tả
- `--pico-card-background-color`: Màu nền thẻ `<article>`
- `--pico-card-border-color`: Màu viền thẻ `<article>`
- `--pico-muted-border-color`: Màu viền mảnh (danh sách, đường kẻ)
- `--pico-border-radius`: Bo góc chuẩn (ví dụ `0.5rem`, `0.75rem`)
- `--pico-font-family`: Font chữ hệ thống (`system-ui, -apple-system, "Segoe UI", Roboto, sans-serif`)
- `--pico-del-color`: Màu cảnh báo/xóa (dùng cho `.btn-danger`)

## 3. 4 chủ đề mẫu (Sáng + Tối, đạt tương phản WCAG >= 4.5)

### A. Xanh dương (Công việc)
```css
:root:not([data-theme="dark"]), [data-theme="light"] {
  --pico-background-color: #f8fafc;
  --pico-card-background-color: #ffffff;
  --pico-color: #0f172a;
  --pico-muted-color: #475569;
  --pico-primary: #1d4ed8;
  --pico-primary-background: #1d4ed8;
  --pico-primary-hover: #1e40af;
  --pico-primary-hover-background: #1e40af;
  --pico-primary-inverse: #ffffff;
  --pico-border-radius: 0.5rem;
}
:root[data-theme="dark"], [data-theme="dark"] {
  --pico-background-color: #0b1120;
  --pico-card-background-color: #111827;
  --pico-color: #f1f5f9;
  --pico-muted-color: #94a3b8;
  --pico-primary: #60a5fa;
  --pico-primary-background: #2563eb;
  --pico-primary-hover: #93c5fd;
  --pico-primary-hover-background: #1d4ed8;
  --pico-primary-inverse: #ffffff;
  --pico-border-radius: 0.5rem;
}
```

### B. Xanh lá (Tài chính)
```css
:root:not([data-theme="dark"]), [data-theme="light"] {
  --pico-background-color: #f6fbf8;
  --pico-card-background-color: #ffffff;
  --pico-color: #0f2419;
  --pico-muted-color: #425b4c;
  --pico-primary: #15803d;
  --pico-primary-background: #15803d;
  --pico-primary-hover: #166534;
  --pico-primary-hover-background: #166534;
  --pico-primary-inverse: #ffffff;
  --pico-border-radius: 0.5rem;
}
:root[data-theme="dark"], [data-theme="dark"] {
  --pico-background-color: #07170f;
  --pico-card-background-color: #0f2419;
  --pico-color: #ecfdf5;
  --pico-muted-color: #94b8a6;
  --pico-primary: #4ade80;
  --pico-primary-background: #166534;
  --pico-primary-hover: #86efac;
  --pico-primary-hover-background: #15803d;
  --pico-primary-inverse: #ffffff;
  --pico-border-radius: 0.5rem;
}
```

### C. Tím (Sáng tạo)
```css
:root:not([data-theme="dark"]), [data-theme="light"] {
  --pico-background-color: #faf7ff;
  --pico-card-background-color: #ffffff;
  --pico-color: #1e1338;
  --pico-muted-color: #5b4b7a;
  --pico-primary: #6d28d9;
  --pico-primary-background: #6d28d9;
  --pico-primary-hover: #5b21b6;
  --pico-primary-hover-background: #5b21b6;
  --pico-primary-inverse: #ffffff;
  --pico-border-radius: 0.75rem;
}
:root[data-theme="dark"], [data-theme="dark"] {
  --pico-background-color: #120b24;
  --pico-card-background-color: #1b1233;
  --pico-color: #f5f3ff;
  --pico-muted-color: #b4a7d6;
  --pico-primary: #c084fc;
  --pico-primary-background: #6d28d9;
  --pico-primary-hover: #d8b4fe;
  --pico-primary-hover-background: #5b21b6;
  --pico-primary-inverse: #ffffff;
  --pico-border-radius: 0.75rem;
}
```

### D. Cam ấm (Đời sống)
```css
:root:not([data-theme="dark"]), [data-theme="light"] {
  --pico-background-color: #fffaf5;
  --pico-card-background-color: #ffffff;
  --pico-color: #271509;
  --pico-muted-color: #6b4c35;
  --pico-primary: #c2410c;
  --pico-primary-background: #c2410c;
  --pico-primary-hover: #9a3412;
  --pico-primary-hover-background: #9a3412;
  --pico-primary-inverse: #ffffff;
  --pico-border-radius: 0.625rem;
}
:root[data-theme="dark"], [data-theme="dark"] {
  --pico-background-color: #1c1109;
  --pico-card-background-color: #29190d;
  --pico-color: #fff7ed;
  --pico-muted-color: #d6b398;
  --pico-primary: #fb923c;
  --pico-primary-background: #c2410c;
  --pico-primary-hover: #fdba74;
  --pico-primary-hover-background: #9a3412;
  --pico-primary-inverse: #ffffff;
  --pico-border-radius: 0.625rem;
}
```
