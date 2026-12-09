# Physics Cube

Mở **AndroidPhysicsCube.nen**. Cube có rigid body động và rơi xuống sàn. Chạm màn hình Android hoặc bấm chuột trái trong Game View để đưa cube lên độ cao 3 rồi thả lại.

Chọn **Build → Build Android Game APK** để xuất APK debug cho arm64-v8a và x86_64. Công cụ dùng SDK Android 35, NDK r27c và JDK 17. APK nằm trong thư mục `dist/` của project.

## Chạy và chỉnh sửa

1. Thêm node từ Node Library hoặc nhấn Tab trong graph.
2. Chọn node và nhấn F1 để xem tác dụng, IO, cách dùng và ví dụ.
3. Khai báo biến trong Scene > Scene Variables… rồi nối các cổng cùng kiểu.
4. Nhấn F5 để Play, F6 Pause, Shift+F5 Stop. Ctrl+S lưu project.

## Tài liệu của project

Mở **File > Project Markdown…** (Ctrl+Shift+M) để đọc, tạo và sửa `.md`.
Chọn **New .md** rồi nhập `docs/notes.md`. Ctrl+S trong cửa sổ Markdown lưu tài liệu.
Khung Preview hiển thị tiêu đề, danh sách, bảng, code và ảnh theo đường dẫn tương đối.

```markdown
![Ví dụ ảnh](assets/example.png)
[Mở ghi chú](docs/notes.md)
```

Đường dẫn tính từ thư mục chứa file Markdown. Lưu ảnh vào project trước khi chèn.
File `.md` và ảnh hướng dẫn là dữ liệu nguồn cần giữ khi chia sẻ project.
`generated/`, `build/`, `dist/` và cache là đầu ra có thể tạo lại.
