<img src="docs/images/release-1.0.0/nodeengine.png" width="84" alt="Logo NodeEngine">

# NodeEngine 1.0.0

NodeEngine là editor Windows để dựng game 2D, cảnh 3D và ứng dụng tương tác bằng graph. Bạn kéo node, nối cổng dữ liệu và sự kiện, chạy ngay trong editor, rồi xuất game C++ độc lập. Node C++ cho phép viết thêm hành vi khi thư viện node có sẵn chưa đủ. Với ứng dụng biểu mẫu hoặc dashboard, bạn có thể xuất giao diện sang HTML và Android WebView.

**[Tải bộ cài Windows x64 (.exe)](https://github.com/dangSonw/Node_Engine/releases/download/v1.0.0/NodeEngine-1.0.0-Windows-x64-Setup.exe)** · [Trang phát hành và SHA-256](https://github.com/dangSonw/Node_Engine/releases/tag/v1.0.0) · [Giấy phép MIT](LICENSE)

## Cài đặt và mở project đầu tiên

1. Dùng Windows 10/11 x64, kết nối Internet khi cài. Setup cài theo tài khoản hiện tại và tự chuẩn bị Python, Qt cùng thư viện editor. Bộ cài kiểm SHA-256 cho từng gói tải về. Trình cài của bản 1.0.0 chưa có chữ ký Authenticode của nhà phát hành.
2. Giữ tùy chọn **Windows C++ build tools** nếu cần xuất game Windows. Tùy chọn này tải thêm khoảng 230 MiB LLVM-MinGW, CMake và Ninja. Có thể bỏ chọn khi chỉ cần mở editor, xem project và chạy các mẫu bằng runtime dựng sẵn. Node có mã C++ tùy chỉnh cần biên dịch.
3. Mở **NodeEngine** từ Start Menu. Chọn **Examples → Flappy Bird**, mở project, nhấn **F5**, nhấp vào Game View rồi nhấn **Space** để vỗ cánh. **Shift+F5** dừng game. Để bắt đầu app, chọn **New Project → 2D Application** hoặc **3D Viewer App**.
4. Chọn **Build → Build Game** để biên dịch bản Windows độc lập. Giữ EXE cùng DLL, shader, font và asset trong thư mục đầu ra khi chuyển sang máy khác. Máy chạy game cần driver hỗ trợ Vulkan. Cài đặt dự án mới mặc định nằm trong thư mục **Documents/NodeEngine Projects**.

## Hình ảnh từ ứng dụng

| Chọn project | Flappy Bird đang chạy |
|---|---|
| ![Project Browser của NodeEngine](docs/images/release-1.0.0/project-browser.png) | ![Flappy Bird trong native runtime, điểm 2](docs/images/games/flappy.png) |

**Nối node để dựng hành vi vỗ cánh.** Đây là graph hàm `Flap` của template. Graph đọc trạng thái sống và tạm dừng, kiểm tra điều kiện, đặt vận tốc của chim và chuyển sang trạng thái hoạt ảnh vỗ cánh. Bấm ảnh để xem tên cổng và đường nối ở kích thước gốc.

[![Graph Flap trong Function Editor](docs/images/release-1.0.0/flappy-node-graph.png)](docs/images/release-1.0.0/flappy-node-graph.png)

| Viết C++ trực tiếp trong node | Cube trên mặt nước FFT | App xem mô hình 3D |
|---|---|---|
| [![Node spin xoay nhân vật và ghi số lần cập nhật](docs/images/release-1.0.0/cpp-node.png)](docs/images/release-1.0.0/cpp-node.png) | [![Frame Vulkan của cube trên sóng FFT](docs/images/release-1.0.0/cube-water.png)](docs/images/release-1.0.0/cube-water.png) | [![Model Viewer với form điều khiển](docs/images/release-1.0.0/model-viewer.png)](docs/images/release-1.0.0/model-viewer.png) |

## Khả năng và công nghệ

| Công việc | Thành phần có thể sử dụng |
|---|---|
| Dựng gameplay | Graph có kiểu dữ liệu, hàm, sự kiện, timer, input, scene, entity, prefab, lưu trạng thái và hook C++. Flappy Bird và Isometric Snake đi kèm graph để mở và sửa. |
| Làm app | 38 mục trong bảng widget, gồm 13 mục chuyên cho HTML/Android. Có form, tab, list, tree, dialog, nhập CSV, chart, gauge và trình xem glTF có chú thích. |
| Dựng cảnh | Chọn và biến đổi vật thể, primitive, array, spline, CSG, tạo LOD, terrain, camera, collider, navmesh và agent. |
| Đồ họa | Đổ bóng theo cascade, HDR, bloom, gương phẳng, SSR, reflection probe, sóng Gerstner/FFT, lực nổi, hạt và sương. Có Frame Debugger và Profiler. |
| Kiến trúc | Editor Python/PySide6 và NodeGraphQt giao tiếp với runtime C++ riêng. SDL3 GPU/Vulkan vẽ cảnh trên GPU. Flecs quản lý entity, Jolt xử lý vật lý, ozz-animation xử lý hoạt ảnh, Recast/Detour phục vụ điều hướng, RmlUi vẽ giao diện runtime. |

## Nền tảng và giới hạn của 1.0.0

| Đầu ra | Phạm vi đã kiểm tra |
|---|---|
| Windows x64 | Editor, preview và game C++ có cửa sổ. Bản game độc lập chạy với asset và thư viện native đi kèm. |
| Android native | Build APK **debug** cho arm64-v8a và x86_64. Cube và vật lý đã chạy trên máy ảo Android 15 x86_64. Chưa thử điện thoại ARM thực, chưa có luồng AAB release trong editor. Build cần JDK 17, Android SDK 35, NDK r27c cùng source SDL_image/mixer. |
| HTML / Android WebView | Xuất layout, widget và trình xem mô hình WebGL. Đã thử Settings, Dashboard và Model Viewer. Trình xuất portable chỉ thực hiện các hành vi UI được hỗ trợ, chưa biên dịch graph gameplay hoặc vật lý tùy ý. |
| Linux, macOS, iOS | Chưa kiểm chứng quy trình đóng gói native từ editor. |

Ray query dùng để chọn vật thể và dò bề mặt. Đã thử đường Vulkan bằng driver phần mềm Mesa và đường CPU dự phòng trên Iris Xe. Chưa đo GPU ray tracing vật lý hay path tracing toàn cảnh. LOD tạo được dưới dạng asset tĩnh và được chọn thủ công. Kết quả chi tiết có trong [39 nhóm nghiệm thu](docs/backlog-nodeengine.md).

## Hiệu năng tham khảo

Cùng máy Intel Iris Xe, mỗi trạng thái có 12 mẫu khoảng một giây. CPU là phần trăm trên toàn bộ CPU logic, RAM là tổng working set của nhóm tiến trình, GPU là bộ đếm engine bận nhất của nhóm. Khi tương tác, phép đo zoom một nấc mỗi 0,2 giây rồi đổi chiều sau bốn nấc.

| Editor và scene cube | CPU | RAM (MiB) | GPU |
|---|---:|---:|---:|
| NodeEngine đứng yên | 0,74% | 279,4 | 3,61% |
| NodeEngine zoom | 0,68% | 279,4 | 3,83% |
| Renzora đứng yên | 1,31% | 1.633,5 | 3,17% |
| Renzora zoom | 9,69% | 1.655,1 | 39,71% |

Hai editor dùng kích thước viewport và ánh sáng mặc định khác nhau. Các số trên mô tả hai phiên editor cụ thể. Hiệu năng game độc lập, thời gian mỗi frame, cảnh lớn và Android cần phép đo riêng. [Phương pháp đo](docs/backlog-nodeengine.md#benchmark-cube-trên-windows)

## Tài liệu và mã nguồn

- [Dựng Flappy Bird từng node](docs/games/flappy-bird.md) · [Danh mục node](docs/node-reference.md) · [Viết C++ trong node](docs/node-code-editor.md)
- [Làm app và xuất Android](docs/app-layouts.md) · [Kiến trúc, build và ghi chú phát triển](DEVELOPMENT.md)
- [Dựng lại bộ cài và dùng bộ dependency native](packaging/windows/README.md) · [Nguồn gốc thư viện](docs/dependencies.md)

Mã và tài liệu gốc của NodeEngine phát hành theo [MIT](LICENSE). Thành phần của bên thứ ba giữ giấy phép riêng. [Danh mục và thông báo giấy phép](THIRD_PARTY.md)
