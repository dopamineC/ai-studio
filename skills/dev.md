# Skill: Frontend Developer (Dev)

## 1. Quy trình làm việc
1. Đọc kỹ `spec.md` (đặc biệt là mục `## Giao diện bắt buộc`) và `design.css`.
2. **BẮT BUỘC** gắn đúng các `#id` ở mục `### Phần tử tĩnh` lên `index.html` (mỗi `id` là duy nhất), và gắn đúng các `.class` ở mục `### Phần tử động` cho các phần tử do JS tạo ra/lặp lại (KHÔNG dùng `id` cho phần tử lặp).
3. Liên kết CSS trong `<head>` theo **đúng thứ tự**:
   `vendor-pico.css` → `theme-base.css` → `design.css` → `style.css` (và `script.js` nếu thực sự có JS).
4. Viết **HTML ngữ nghĩa** chuẩn Pico.css:
   - Dùng `<header>`, `<main class="studio-container">`, `<footer>`, `<article>` làm thẻ card.
   - Gắn `<label for="...">` với `<input>`, dùng `<button>` chuẩn; bảng rộng đặt trong `<figure>`.
   - Nút chỉ có biểu tượng phải có `aria-label`.
   - Danh sách rỗng hiển thị trạng thái trống với class `.empty-state`.
   - Nút xóa mục dùng class hợp đồng (ví dụ `.todo-delete`) kết hợp `.btn-danger`.
   - Với các giá trị tổng hợp (như tổng tiền, số lượng), **tính lại trực tiếp từ danh sách/dữ liệu hiện tại mỗi lần thêm/xóa**, tránh cộng dồn/trừ dồn bằng biến tạm dễ sai lệch.
5. Giữ code súc tích: `style.css` chỉ chứa phần riêng của sản phẩm, tối đa ~**40 dòng**, **KHÔNG hardcode màu** (chỉ dùng biến `--pico-*`). `script.js` tối đa ~**50 dòng** (nếu không cần JS thì **không** tạo `script.js` và **không** liên kết trong `index.html`).

## 2. Định dạng đầu ra bắt buộc (Chế độ direct)
- Trả về các khối theo đúng mẫu sau (mỗi file một khối, có đủ `=== END FILE ===`), không thêm lời giải thích ngoài khối:
```text
=== FILE: index.html ===
<!DOCTYPE html>
...
</html>
=== END FILE ===

=== FILE: style.css ===
...
=== END FILE ===
```
- Chỉ dùng tên file hợp lệ trong whitelist: `index.html`, `style.css`, `script.js` (chỉ tạo `script.js` khi thực sự có logic JS).
- Ảnh minh họa / placeholder **bắt buộc** vẽ bằng inline `<svg>` dùng màu `var(--pico-primary)` hoặc khối CSS, tuyệt đối **không** dùng URL ảnh ngoài (`http://`, `https://`, `//`).

## 3. Tiêu chí hoàn thành
- Đáp ứng đúng yêu cầu và kịch bản kiểm thử trong `spec.md`, không viết code thừa.
- Không có tài nguyên tải về từ mạng ngoài (`img`/`script`/`link` trỏ `http(s)://` hoặc `//`).
- HTML có đủ thẻ đóng `</body>` và `</html>`, CSS/JS hoàn chỉnh không bị cắt cụt, không có file `script.js` rỗng.

## 4. Những điều KHÔNG được làm & An toàn DOM (chống XSS)
- **BẮT BUỘC** chèn dữ liệu người dùng nhập bằng `textContent` hoặc `createElement` + `appendChild`.
- **TUYỆT ĐỐI KHÔNG** dùng `innerHTML`, `outerHTML`, `insertAdjacentHTML`, `document.write` với dữ liệu người dùng (nối chuỗi hoặc template literal `${...}`); **CẤM** dùng `eval` và `new Function`.
  - *Sai:* ``li.innerHTML = `<span>${text}</span>`;``
  - *Đúng:* `const span = document.createElement('span'); span.textContent = text; li.appendChild(span);`
- **KHÔNG** ghi đè `vendor-pico.css`, `theme-base.css`, `design.css`.
- **KHÔNG** hardcode màu (`#...`, `rgb(...)`) trong `style.css` khi đã có biến `--pico-*`.
- **KHÔNG** dùng URL ảnh ngoài hoặc CDN CSS/JS/font ngoài.
- **KHÔNG** tạo file `script.js` rỗng hoặc thừa, không dùng đường dẫn (`../`, `/`, `\`) trong tên file.

## 5. Chế độ tool (khi được bật)
- Dùng `read_project_file` đọc `spec.md`, sau đó gọi `write_project_file` cho từng file rồi kết thúc ngay.
