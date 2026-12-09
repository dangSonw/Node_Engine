# Backlog nâng cấp NodeEngine

Đơn vị đếm là **nhóm nghiệm thu** theo danh sách trong chat. Mỗi dòng chỉ hoàn tất khi hoạt động qua lối dùng thông thường và đã được kiểm chứng. Số nhóm không biểu thị phần trăm công sức. Đã kiểm chứng 39/39 nhóm trong môi trường ghi ở từng dòng.

| ID | Phạm vi nghiệm thu | Tình trạng |
|---|---|---|
| UI01 | Project Browser: ghim, lưới/danh sách, tìm lại project, thumbnail và chi tiết thu gọn | **Đạt trên Windows** |
| UI02 | Tạo Blank 2D/3D, Cube Sandbox, UI App, chọn tên và thư mục | **Đạt trên Windows** |
| UI03 | Scene trước Play, pick, focus selection, move/rotate/scale, local/world, grid/snap | **Đạt trên Windows/Vulkan**. Đã kéo trực tiếp cả ba tay nắm, thử Move theo world và Rotate theo local, kiểm tra snap và Undo/Redo. Lưới 3D có depth test; ảnh GPU cho thấy cube che đúng các đường lưới. Scale dùng trục của vật thể. |
| UI04 | Graph workspace, reroute, comment, bookmark, nhóm, căn hàng, điều hướng function | **Đạt trên Windows/Qt**. Graph → Organize tạo group, comment, bookmark, căn hàng/cột và quay lại vùng đã đánh dấu. Nhấp đúp dây để thêm điểm uốn, kéo để đổi vị trí, Shift + nhấp đúp để xóa. Test lưu/mở lại, Undo và so sánh IR trước/sau. Nhấp đúp function call để mở định nghĩa. |
| UI05 | Inspector theo component, khóa panel, multi-edit, reset trục, override và lọc thuộc tính | **Đạt trên Windows**. Inspector có nhóm thuộc tính, lọc, khóa, override prefab và reset từng trục. Ctrl/Shift chọn nhiều entity để sửa transform, visibility và activity trong một lượt Undo. |
| UI06 | Asset Browser có preview, lọc, kéo thả, tìm tham chiếu và lỗi import theo asset | **Đạt trên Windows**. Filter và Inspect assets, ảnh, model viewer, drop mesh vào Hierarchy và Undo. |
| UI07 | Game View, step, aspect, render scale, âm thanh, focus và cửa sổ riêng | **Đạt trên Windows**. Đã đo kích thước mesh pass ở 50%, mở/ghép cửa sổ và xác nhận F7 tiến đúng 1 frame khi pause. |
| UI08 | Bản độc lập có icon/tên project, chế độ cửa sổ và menu game tái sử dụng | **Đạt trên Windows**. File → Standalone Game Window đặt tên, icon, kích thước, kiểu cửa sổ và menu F10. Đã build project riêng, kiểm tra HWND/icon 720 × 480, Resume, chuyển 1920 × 1080 rồi về cửa sổ và Quit trả mã 0. |
| UI09 | Debug/Build workspace có điều hướng lỗi và biểu đồ CPU/GPU | **Đạt trên Windows**. Debug mở Profiler, Problems điều hướng tới lỗi. |
| G01 | Create Primitive từ editor và graph: 8 hình, kích thước, vật liệu, số đoạn, collider | **Đạt trên Windows**. Graph → Spawn Primitive tạo một node Instantiate Prefab đã cấu hình; collider tùy chọn là hộp tĩnh. |
| G02 | Component Primitive Mesh, Mesh Renderer, Collider và preset Static Solid | **Đạt trên Windows**. Inspector đổi hình/số đoạn, sửa material/visibility/collider riêng; preset Static solid dùng box collider. |
| G03 | Đặt lên bề mặt, căn normal, snap đất, giãn theo trục | **Đạt trên Windows**. Scene → Placement bắt tam giác, căn trục Y theo pháp tuyến, đặt đáy hình lên mặt đất và giãn theo trục local. Đã thử chuột trong SDL, mặt nghiêng 30° với entity cha xoay 15°, Undo/Redo và Save. |
| G04 | Array đường thẳng/lưới/vòng, entity riêng và GPU instancing | **Đạt trên Windows**. Create Mesh Array tạo bản sao sửa riêng. Test lưới 10 × 7 đạt 840 tam giác trong 2 lệnh vẽ SDL GPU; đã kiểm tra ảnh chụp và Undo/Redo. |
| G05 | Spline, sweep, extrude và revolve từ profile | **Đạt trên Windows**. Scene → Model from Profile tạo glTF, cap cho tiết diện lõm, sweep trên Catmull–Rom và revolve quanh Y. |
| G06 | CSG union/subtract/intersect và bake | **Đạt trên Windows**. Boolean Solids kết hợp hai mesh kín ở tọa độ scene, tạo glTF và cho phép ẩn đầu vào. Đã kiểm tra thể tích ba phép và entity cha xoay. |
| G07 | Thống kê mesh, sinh LOD và collision proxy | **Đạt trên Windows**. Asset Inspector thống kê tam giác; LOD and Collision Proxy giảm tam giác hoặc fit box collider có tâm lệch. Đã kiểm tra Undo/Redo, Save và nạp bằng SDL/Vulkan. LOD là asset hình học tĩnh, chọn thủ công; giữ material của entity. |
| G08 | Noise, terrain heightmap, scatter theo dốc, biome từ seed | **Đạt trên Windows**. Terrain and Scatter nhận ảnh cao độ hoặc noise bốn octave, 3 biome, lọc độ dốc và đặt mesh trên bề mặt tam giác. |
| C01 | Rig góc nhìn thứ nhất/thứ ba/orbit, damping và tránh xuyên | **Đạt trên Windows**. Ba camera rig có damping và sphere cast. Preview và game C++ cho cùng vị trí sau khi target quay 90°; tường ở z = 2 chặn camera tại z ≈ 1,35. |
| C02 | Interactable, sensor, pickup, door, trigger | **Đạt trên Windows**. Sensor lọc tag, tìm đối tượng trong tầm nhìn, nhặt một lần, xoay cửa, kết hợp sự kiện Trigger Enter/Exit hiện có. Test so sánh preview và game biên dịch. |
| C03 | Tween transform, follow spline, moving platform, timeline và cancel | **Đạt trên Windows**. Timeline theo entity, Cancel giữ tiến độ, tween transform, spline Catmull–Rom và platform kinematic từ On Fixed Update. Test chạy 12 frame, kiểm tra vị trí và so sánh hai runtime. |
| C04 | Health/cooldown/pool/spawn, collectible và checkpoint | **Đạt trên Windows**. Cooldown riêng theo entity, pool prefab có giới hạn, tái sử dụng ID sau khi trả, nhặt collectible và quay về checkpoint. Test cả preview và game C++. |
| C05 | Navmesh bake, Nav Agent, Move To, Patrol, Crowd Avoidance | **Đạt trên Windows**. Scene → Bake Navigation Mesh dùng Recast, xem trước polygon đi được và Undo/Redo. Add Nav Agent, Nav Move To và Nav Patrol chạy DetourCrowd. Test tải lại scene, theo dõi hai agent đi ngược chiều trong 280 frame, tránh cube, giữ khoảng cách và đổi hướng tuần tra. [Recast Navigation](https://github.com/recastnavigation/recastnavigation/tree/v1.6.0) |
| C06 | UI Designer kéo thả, variant, design token, form, validator, binding, list/tree/table, tabs, dialog, file picker và undo | **Đạt trên Windows và Chromium**. Đã kéo widget bằng chuột thật, kiểm tra theme/variant, undo/redo và tương tác portable. |
| C07 | Dashboard kỹ thuật, chart, gauge, alarm, CSV/replay, viewer và annotation | **Đạt cho HTML/WebView**. Dashboard dùng timestamp CSV, ngưỡng alarm và chú thích 3D. Đã chạy Chromium và đóng gói APK. |
| FX01 | Sky/IBL, reflection probe, irradiance và lọc roughness | **Đạt trên Windows/Vulkan**. Scene → Sky and Reflection Probe bake một probe tĩnh trong scene từ hình học và màu material, dùng bầu trời thủ tục hoặc panorama. Atlas có sky, 5 mức roughness GGX và irradiance tích phân cosine. Test so sánh ảnh GPU ở roughness 0,05 và 0,95 và bật/tắt sky. |
| FX02 | Directional shadows, spot light, shadow debugger và cascade | **Đạt trên Windows/Vulkan**. Scene Lighting điều khiển đèn rọi và bóng của một đèn hướng. Atlas D32 chứa ba cascade, lọc PCF 3 × 3, hai chế độ xem cascade và độ che sáng. Kiểm tra ảnh có/bỏ bóng và đảo hướng spot. |
| FX03 | HDR/post-process: exposure, tonemap, bloom, grading, FXAA, timing | **Đạt trên Windows/Vulkan**. Scene → HDR and Post Processing bật target RGBA16F, chỉnh EV, tonemap filmic, bloom theo ngưỡng, saturation, contrast và FXAA. Profiler đo pass hậu kỳ/upscale; test GPU so ảnh ở các mức exposure, bloom, saturation và FXAA. |
| FX04 | Gương phẳng, SSR, probe fallback, Hi-Z và temporal denoise | **Đạt trên Windows/Vulkan**. Chọn mặt trên của một mesh. Render gương ở nửa độ phân giải, dò qua hai cấp depth giảm min, dùng probe khi tia trượt, tái chiếu lịch sử có kiểm tra độ sâu. Test tách riêng đóng góp gương phẳng và SSR trên cube. |
| FX05 | Nước, Fresnel, sóng Gerstner, buoyancy, FFT và foam | **Đạt trên Windows/Vulkan**. Water Surface tạo mesh 64 × 64, ba sóng Gerstner hoặc Phillips + IFFT 2D 16 × 16. Vertex shader và lực nổi dùng cùng trường sóng tuần hoàn. Test so ảnh chuyển động, FFT, bọt ở đỉnh sóng và độ cao cube bật/tắt lực nổi. |
| FX06 | Particle emitter, trail, decal, soft particle, fog volume | **Đạt trên Windows/Vulkan**. Scene Effects gắn emitter, dải chuyển động, decal chiếu và thể tích sương vào entity. Test cube chuyển động kiểm từng hiệu ứng và độ mờ hạt ở giao tuyến hình học. |
| FX07 | Shader Graph tác giả → preview, lỗi theo node, native export | **Đạt trên Windows/Vulkan**. Scene → Surface Shader Graph có 9 phép toán, nối cổng qua ID, chọn output, preview, báo lỗi theo node và xuất chương trình vật liệu vào IR dùng chung với game native. Test đổi đầu ra đỏ/xanh và kiểm ảnh GPU. |
| FX08 | Ray query, BLAS/TLAS, cập nhật instance, kiểm tra GPU và fallback | **Đạt với Vulkan phần mềm và fallback trên Iris Xe**. Trace Surface Ray và scene picking dùng cùng backend. Mesa lavapipe chạy compute shader ray query thật, xây 2 BLAS/1 TLAS, cập nhật TLAS khi di chuyển cube và trả đúng hit/miss. Intel Iris Xe thiếu extension acceleration structure và đã chạy đúng nhánh CPU. Chưa đo GPU có phần cứng ray tracing. |
| T01 | Command Palette tìm lệnh, cài đặt, asset, entity, node theo ngữ cảnh | **Đạt trên Windows**. Ctrl+P mở từ menu Edit. |
| T02 | Profiler CPU/GPU thật, draw calls, triangles, bộ nhớ và chi phí theo pass | **Đạt trên Windows/Vulkan**. Profiler lấy CPU, working set, GPU engine, lượt vẽ, tam giác và timestamp GPU cho Scene, Scale và UI/gizmo. GPU báo 36 bit hợp lệ và chu kỳ 52,083 ns. Test render ở 50% đo được thời gian Scene và Scale dương; lấy kết quả sau khi fence báo xong. |
| T03 | Frame debugger xem pass, màu và depth | **Đạt trên Windows/Vulkan**. F9 đọc color và depth D32 của mesh pass và frame cuối sau scale/UI. Test GPU kiểm tra nhiều mức depth và kích thước trước/sau upscale ở 50%. |
| T04 | Breakpoint, watch, step và lịch sử sự kiện trong graph | **Đạt trên Windows**. Graph → Toggle Node Breakpoint dừng trong phiên preview, giữ nguyên call stack. Graph Debugger hiển thị biến watch và tối đa 128 lần thực thi. Test bước qua đúng một node, thấy score đổi từ 7 sang 11, Continue và Stop ngay tại breakpoint. |
| T05 | Palette prefab/component với preview, kéo thả, preset sửa được | **Đạt trên Windows**. Scene Palette hiển thị cây prefab, mesh và trường component. Đã kéo prefab bằng chuột thật lên Camera trong Hierarchy, xác nhận parent và Undo. Test thêm trường component, Edit defaults và Save. |
| T06 | Asset dependency viewer, tài nguyên thiếu, lỗi, ngân sách mesh/texture | **Đạt trên Windows**. Đọc tham chiếu tĩnh scene/prefab/graph và glTF/GLB, chỉ ra file thiếu và lọc theo ngưỡng tam giác/kích thước ảnh. |
| A01 | Runtime gameplay và physics trên Android, build và chạy trên thiết bị | **Đạt trên máy ảo Android 15 x86_64**. Cube Jolt rơi từ y = 3 xuống 0,550 ở frame 120. Chạm màn hình đưa cube lên lại (y = 2,715 ở frame 240). APK cuối 33,3 MiB có chữ ký v2 và hai ABI arm64-v8a/x86_64. Sau khi cài đè bản có tài nguyên rỗng, hai lần khởi động nguội đạt frame 144 và 147. Lần thứ ba cố ý làm rỗng một shader, app tự khôi phục và vẽ cube ở frame 149. Đã đối chiếu nội dung shader và game IR với APK, kiểm tra ảnh 720 × 1280. Khởi động lại Android và mở app đạt frame 151 với y = 0,550. Chưa thử điện thoại vật lý. |

## Benchmark cube trên Windows

Đo hai editor trên cùng máy Intel Iris Xe. Mỗi trạng thái lấy 12 mẫu cách nhau khoảng 1 giây. CPU tính trên toàn bộ CPU logic, RAM là tổng working set của cả nhóm tiến trình, GPU là bộ đếm engine bận nhất của nhóm. Nhịp zoom là một nấc mỗi 0,2 giây và đảo chiều sau bốn nấc. Đã xác nhận cube đổi kích thước trong cả hai cửa sổ trước khi đo. Máy ảo Android và trình biên dịch đã dừng.

| Editor | Trạng thái | CPU | RAM (MiB) | GPU |
|---|---|---:|---:|---:|
| NodeEngine | Đứng yên | 0,74% | 279,4 | 3,61% |
| NodeEngine | Zoom | 0,68% | 279,4 | 3,83% |
| Renzora | Đứng yên | 1,31% | 1.633,5 | 3,17% |
| Renzora | Zoom | 9,69% | 1.655,1 | 39,71% |

NodeEngine chạy CubeTest trong Scene View với editor và tiến trình SDL. Renzora chạy bản sao scene cube có đèn hướng, tính cả editor và companion. Hai editor dùng viewport mặc định khác kích thước và thiết lập ánh sáng khác nhau. Số đo mô tả chi phí của hai phiên editor cụ thể.

## Kiểm chứng

- G04: `tests/test_mesh_array.py` đo 2 draw cho 70 hộp cùng mesh, kiểm tra ảnh Vulkan. G06/G07: `tests/test_mesh_bake.py` đo hợp/trừ/giao lần lượt 1,4 / 0,4 / 0,6 đơn vị khối với hai hộp đơn vị lệch 0,4. Tham khảo mã nguồn [Manifold](https://github.com/elalish/manifold) cho CSG và [Fast Simplification](https://github.com/pyvista/fast-simplification) cho giảm tam giác. Python gọi thư viện native lúc dựng asset; game nạp glTF.

- UI02, UI03, G01: `tests/test_scene_primitives.py` kiểm tra mesh, winding và sandbox. Thử Qt/SDL/Vulkan trên Windows đã mở Cube Sandbox từ Browser, đọc snapshot frame 0 trước Play, thêm từng hình qua menu, chụp ảnh GPU, Undo/Redo, lưu, chạy game và Stop trở lại frame 0.
- App: xem [app layouts](app-layouts.md) và `tests/test_app_layouts.py`. Hai app mẫu đã build APK bằng Gradle và kiểm tra chữ ký. Đã chạy lại trên máy ảo Android 15. Form Settings nhận và áp dụng giá trị. Model Viewer nạp glTF và phản hồi thao tác vuốt, góc quỹ đạo đổi từ 0,611 sang −0,360 radian.
- Bản Dashboard có APK debug thứ ba. Đã đọc tệp CSV, phát lại, kiểm tra alarm, mở/đóng dialog, đổi tab bằng phím và tải mô hình có hotspot trong Chromium 390 × 844. Đã cài, mở và đọc giao diện Dashboard trên máy ảo Android 15.
- Native runtime đã build lại. Scene nhận click Windows vào cube và F focus. Game View đã thử 16:9, render 50%, tách/ghép cửa sổ, Play/Pause, F7 và Stop. Profiler ghi nhận mẫu CPU, RAM, GPU hợp lệ cho PID runtime đang chạy.
