# Willowmere | Hồ trên núi

Mở [Willowmere.nen](Willowmere.nen) để chỉnh cảnh trong NodeEngine 1.7.0. Game dùng renderer native SDL3 GPU/Vulkan, 36 model glTF nhị phân và graph sử dụng node có sẵn. [Bốn ảnh trong README](../../README.md#willowmere) và [GIF của cảnh hồ](../../docs/images/games/willowmere.gif) được ghi từ bản Windows đã biên dịch.

## Xem và chỉnh trong editor

1. Mở project, chọn **Layout** và bấm **Expand** ở vùng preview nếu muốn dành nhiều chỗ cho cảnh.
2. Trong **Hierarchy**, mở **Trees**, chọn **Island spruce 1**, rồi nhấn **F** khi con trỏ bàn phím đang ở Hierarchy. Giữ chuột phải để xoay. Giữ nút giữa để kéo cảnh. Lăn bánh xe tại vị trí muốn phóng, hoặc giữ Ctrl + nút giữa rồi kéo lên/xuống. Đổi các nút và chiều xoay tại **Edit → Settings → Viewport mouse**. Chọn **Lake surface** rồi nhấn **F** để quay về khu hồ.
3. Trong danh sách **Select / Move / Rotate / Scale** trên viewport, chọn **Move** và kéo mũi tên màu ngay trên cây. Chọn **Rotate** và kéo vòng màu để đổi hướng. **Ctrl+Z** hoàn tác. **Ctrl+S** lưu vào project.
4. Để xem riêng một model, mở **Assets → Inspect assets…**, chọn bộ lọc **Models**, chọn một tệp như `lupine.glb`, rồi bấm **Orbit model in Inspector**. Kéo để xoay và cuộn để phóng to. **Go to scene instance…** chọn lần đặt model tương ứng trong Hierarchy. Để cô lập nhiều cây trong cảnh chính, chọn chúng rồi bật **Scene → Landscape tools → Isolate selected entities**. Model có hậu tố `-patch` là một cụm dùng chung một pivot. Model không có hậu tố này là cây hoặc hoa đơn.
5. Chọn **Walk camera** để chỉnh camera thật của game. Khung màu cam chỉ hướng nhìn trong Scene View. Kéo **Move / Rotate** ngay trên viewport để đặt máy. Kéo chấm vàng ở cạnh trên khung camera để đổi FOV. Inspector hiển thị ảnh camera và nút **Align camera to editor view**. **Edit Camera…** cho phép nhập chính xác thông số ống kính. Nhấn **F5** để nhìn qua camera, bấm **Stop** để trở lại biên tập. Nếu viewport đang bám camera, bỏ chọn **View → Game Camera** để quan sát tự do.

## Thử ánh sáng và tải GPU

Khi đang Play hoặc đang chạy bản Windows, nhấn **Tab** để mở bảng bán trong suốt ở góc trên trái. Trong **Environment**, thử ánh sáng, sương, chu kỳ ngày đêm, gió và sóng ngay khi cảnh đang chạy. Trong **Graphics**, chỉnh HDR, TAA, FXAA, phơi sáng, bloom, bóng nắng, phản chiếu, bán kính model chi tiết, tỷ lệ render, giới hạn FPS, VSync và âm thanh. Các thay đổi ở đây áp dụng cho phiên chơi hiện tại. Nhấn **Tab** hoặc **Esc** để đóng bảng.

Trong **Scene → Atmosphere and render quality…**, chọn **Dawn**, **Day**, **Sunset**, **Night**, **Fantasy**, **Dark fantasy** hoặc **Mystic**. Đổi **Distance fog multiplier** để chỉnh sương. Chọn một trong bốn thời điểm đầu rồi đặt **Day length** thành 60 và bấm Play để xem trọn một ngày trong một phút. Giá trị 0 giữ cố định thời điểm. Thay đổi trong hộp thoại hỗ trợ Undo và lưu cùng scene.

Bán kính **High-detail model radius** quyết định khoảng cách sử dụng model nhiều cành con của thông trên đảo. Trong **Graphics**, **LOD hysteresis** mặc định là 0,08 để tránh đổi model liên tục khi đi gần ngưỡng. **Natural Ultra** bật TAA và tự chuyển sang FXAA nếu thiếu shader TAA. **Economy** và **Balanced** dùng FXAA. Dùng **Edit → Settings → General** để chỉnh riêng FPS lúc điều hướng, FPS khi Play, VSync và tỷ lệ render của editor. Viewport đang dừng chỉ vẽ lại khi có thay đổi.

![Các ảnh chụp từ EXE ở cùng góc máy, lần lượt là bình minh, hoàng hôn, ban đêm và huyền bí](../../docs/images/games/willowmere-lighting.jpg)

### So sánh chất lượng ngay trên hồ

Nhấn **Tab → Quality** rồi chọn một mức. Giới hạn FPS vẫn theo thiết lập trong **Graphics**.

| Mức | Tỷ lệ render | Bóng nắng mỗi tầng | Mặt hồ và chi tiết ở xa |
| --- | --- | --- | --- |
| Economy | 70% | 256 × 256 | Nước phản chiếu bầu trời và mặt trời. Cây, hoa và núi chuyển sang mesh nhẹ sớm hơn. |
| Balanced | 100% | 512 × 512 | Gương phẳng nửa độ phân giải cảnh. Khi camera đứng yên, bóng và gương cập nhật tối đa 15 lần/giây. |
| Natural Ultra | 150% | 1024 × 1024 | Gương toàn độ phân giải cảnh, phản chiếu screen-space, lọc bóng và chuyển tầng mềm. Giữ nhiều cành, lá và đá quét 3D hơn ở gần. |

Để xem vật liệu, đi lại gần đá ven bờ, sau đó đổi giữa **Dawn** và **Day** trong **Environment**. Bờ hồ dùng ảnh chụp địa hình và normal map. Một số tảng đá dùng mô hình quét cùng chất liệu chụp thực tế. Độ sâu đáy hồ chi phối màu nước, góc nhìn chi phối phản xạ. [Nguồn vật liệu](assets/CREDITS.md)

## Đi dạo trong bản Windows

Giải nén toàn bộ `Willowmere-Windows-x64.zip` rồi mở `Willowmere.exe`. Khi chạy từ editor, bấm vào viewport để nhận bàn phím.

| Thao tác | Điều khiển |
| --- | --- |
| Đi tới, lùi, sang trái, sang phải | W, S, A, D |
| Nhìn quanh | Giữ chuột phải và kéo, hoặc dùng bốn phím mũi tên |
| Khóa và ẩn chuột để nhìn tự do | Giữ Shift, bấm chuột phải một lần rồi thả cả hai. Lặp lại để nhả chuột. |
| Mở hoặc đóng bảng cài đặt trong game | Tab. Khi mở bảng, con trỏ hiện để chỉnh. Khi đóng, game khôi phục chế độ chuột trước đó. |
| Chuyển giữa bảy kiểu ánh sáng | T |
| Tạo một cơn gió làm rung cây và mặt hồ | G |
| Đóng ứng dụng | Nút đóng cửa sổ |

Camera đi theo hướng nhìn trên mặt phẳng ngang và giữ độ cao mắt so với mặt đất. Vùng đi bộ giới hạn X từ −19 đến 19 và Z từ −26 đến 13. Bờ hồ có thể đi vòng. Graph kiểm tra mặt đất tại bước kế tiếp để chặn hướng đi xuống nước. Graph quét một hình cầu ở tầm chân để phát hiện thân cây và đá lớn. Khi đi chéo vào vật cản, camera trượt dọc bề mặt nếu lần quét thứ hai cho thấy đường trống. Hoa, cỏ và sỏi nhỏ có thể đi qua.

## Scene và graph

- **Hierarchy** chứa 572 entity đã đặt sẵn, gồm camera, địa hình, mặt hồ, cây, đá, mẫu hoa và các cụm cỏ. Có thể đổi vị trí trước khi chạy. Node **Spawn Entity** nạp thêm một hoa súng từ GLB khi Play và **Set Parent** gắn nó vào **Blossom spawn point**. Di chuyển điểm này để đổi vị trí hoa.
- **On Game Start** chọn camera và đo chiều cao mắt từ vị trí camera mà người thiết kế đã đặt.
- **On Update** đọc bàn phím, chuột, hướng camera và thời gian khung hình. Các node **Clamp** giới hạn X/Z, **Physics Raycast** lấy độ cao sàn và kiểm tra bờ trước **Set Position**.
- **Explore on foot** là subgraph có thể mở để sửa từ graph chính. **Scene → Landscape tools** cho phép cài subgraph vào project khác, vẽ vùng đi bộ bằng hai góc, tạo collider cho các instance đã chọn và rải cây bằng cọ. Các instance trong mỗi lượt rải có thể chọn và tách riêng.
- **Vegetation wind** điều khiển tốc độ và biên độ uốn đỉnh trên các mesh có tag `wind`. Đỉnh ở sát gốc ít dịch chuyển hơn ngọn. Mặt hồ dùng sóng Gerstner và phản xạ phẳng native. Mặc định cảnh dùng bầu trời bình minh được tính trong shader. Mục **Use scene sky and lights** khôi phục atlas trong `assets/lighting` và bộ đèn do scene khai báo.
- Dữ liệu model nằm trong [assets/models](assets/models). Các script trong [authoring](authoring) chỉ dùng ngoại tuyến để tạo asset và tài liệu project. Bản Windows tự chạy từ EXE, DLL, shader và asset đóng gói. Không có node nhúng C++ trong graph.

Để tạo lại một bản mẫu bên cạnh các chỉnh sửa, chạy lệnh dưới đây ở gốc repo với môi trường Python của NodeEngine và Node.js.

```powershell
.\.venv\Scripts\python.exe examples\Willowmere\authoring\build_scene.py .work\Willowmere-rebuilt
```

Xem kết quả kiểm chứng và các cải tiến đề xuất trong [đánh giá NodeEngine](ENGINE-REVIEW.md).
