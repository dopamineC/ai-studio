# Hướng dẫn tài sản đồ họa (Pixel Office Assets)

Thư mục `pixel_office/assets/` chứa các gói sprite bên thứ ba được loại khỏi git (`.gitignore`) để tôn trọng điều khoản không tái phân phối của tác giả. Nếu máy chưa có sprite, `render_office_html()` sẽ tự động chuyển sang **chế độ hình vẽ đơn giản (`fillRect`)** và hiển thị thông báo trên HUD mà không báo lỗi.

## Danh sách các gói sprite

| Gói | Tác giả | Link tải | Điều khoản đã biết | Thư mục đặt file |
| --- | --- | --- | --- | --- |
| **MetroCity - Free Top Down Character Pack** | JIK-A-4 | https://jik-a-4.itch.io/metrocity-free-topdown-character-pack | Tác giả ghi *"You can use it as you wish"* (học tập & thương mại); chưa rõ điều khoản tái phân phối file gốc | `pixel_office/assets/characters/` |
| **MetroCity - Free Top Down Interior Asset Pack** | JIK-A-4 | https://jik-a-4.itch.io/metrocity | Tác giả ghi *"You can use it as you wish"*; chưa rõ điều khoản tái phân phối file gốc | `pixel_office/assets/interior/` |
| **Modern Office Tileset 16x16 - Free Sample** | Rubber Studio | https://rubberstudio.itch.io/modern-office-tileset-16x16 | Dùng miễn phí cho dự án học tập/thương mại; **KHÔNG được tái phân phối hoặc bán lại asset gốc** | `pixel_office/assets/modern_office/` |
| **Pixel_Interiors** (`Interior.png`) | *Chưa rõ* | *Chưa rõ (người dùng tự bổ sung)* | **Chưa rõ giấy phép** (không có file LICENSE đi kèm) | `pixel_office/assets/pixel_interiors/` |
| **Pixel Life - Desk Essentials** | *Chưa rõ* | *Chưa rõ (người dùng tự bổ sung)* | **Chưa rõ giấy phép** (không có file LICENSE đi kèm) | `pixel_office/assets/pixel_life/` |

## Cấu trúc thư mục mong đợi

```text
pixel_office/assets/
├── CREDITS.md
├── README_ASSETS.md
├── compiled/              # Chứa 60 sprite PNG đã cắt sẵn để renderer.py nạp base64
│   ├── pm.png, designer.png, dev.png, tester.png
│   ├── mo_*.png           # Ghế xoay, bảng trắng, sofa, cây, tủ hồ sơ, máy in, lọc nước...
│   ├── pl_*.png           # Bàn, màn hình, bàn phím, chuột, cửa, giấy note, cốc...
│   ├── pi_*.png           # Bàn họp tròn, thảm, tranh núi
│   └── floor_wood.png, painting.png, ...
├── characters/            # Gói gốc MetroCity Character Pack
├── interior/              # Gói gốc MetroCity Interior Pack
├── modern_office/         # LICENSE.txt, README.txt (Modern Office)
├── pixel_interiors/       # Interior.png
└── pixel_life/            # spritesheet.png
```
