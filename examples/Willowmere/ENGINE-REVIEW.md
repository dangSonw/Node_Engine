# NodeEngine qua cảnh Willowmere

Willowmere là một project native. 36 model GLB cung cấp hình học cho 572 entity đặt trong scene. Graph nạp thêm một hoa súng khi Play. NodeEngine quản lý transform, camera, vật liệu, ánh sáng, shader nước và gió, va chạm, input, cùng quá trình đóng gói ứng dụng Windows. Graph chính có 37 node và 37 dây. Hàm **Explore on foot** có 68 node và 93 dây. Có thể mở hàm để sửa ngay trong editor.

## Các thay đổi đã áp dụng

| Trở ngại ban đầu | Thao tác hiện tại |
| --- | --- |
| Khó phân biệt project native và Portable App | Loại project và renderer hiện cạnh Play. Hierarchy của Portable App có nút mở Live App Designer. |
| Camera cần mesh phụ để tìm và chỉnh | Chọn **Walk camera** rồi nhấn **F** trong Hierarchy. Khung màu vàng và tay nắm FOV hiện trong Scene View. Inspector hiển thị ảnh từ camera đã chọn và nút đặt camera theo góc đang quan sát. |
| Phải dựng lại graph đi bộ cho từng project | **Scene → Landscape tools → Install exploration controller** cài hàm, các trục input và lời gọi khi cập nhật. **Draw walk area** nhận hai điểm trên mặt đất. Bộ điều khiển đọc các giới hạn đó, dò mặt sàn ở layer 0 và quét vật cản ở layer 1. |
| Phải rải hoa và cỏ bằng script ngoại tuyến | **Vegetation brush** đặt các cụm trên tam giác địa hình thật. Người dùng chọn model, bán kính, mật độ, seed, độ dốc tối đa và khoảng cao độ. Mỗi lần bấm tạo một nhóm có thể Undo. **Detach painted instance** giữ tư thế thế giới của cây được tách. |
| Gió xoay cả cụm và phản chiếu mặt hồ phẳng | Shader uốn đỉnh theo chiều cao và pha riêng theo vị trí instance. Bóng đổ và ảnh phản chiếu cây dùng cùng biến dạng. Phản chiếu mặt nước lấy pháp tuyến từ trường sóng. Điểm lóe dùng hướng và màu của đèn định hướng trong scene. |
| Khó tìm một cây giữa hàng trăm entity | **Isolate selected entities** cô lập lựa chọn trong viewport. **Orbit model in Inspector** cho xoay mẫu GLB. Trong Asset Inspector, **Go to scene instance…** chuyển đến đúng entity. |
| Cần tạo collider và kiểm tra địa hình thủ công | **Fit obstacle colliders to selection** tạo collider hàng loạt và đặt các vật cản lên layer 1. **Show selected terrain collider** hiển thị cạnh của collider mesh. Khi chọn vật thể, Inspector kiểm tra dấu vân tay của model và các tệp phụ thuộc đối với collider có ghi nguồn. |

## Chuột và viewport

Mở **Edit → Settings → Viewport mouse**. Có thể đổi riêng nút chọn/gizmo, xoay, kéo cảnh, chiều xoay hai trục và chiều cuộn. Mặc định giữ phải để xoay, giữ giữa để kéo, cuộn để zoom tại con trỏ, hoặc giữ Ctrl cùng nút kéo để zoom liên tục. Có thể đổi Ctrl thành Shift hoặc Alt. Các thiết lập dùng lại cho những lần mở editor sau. **View → 2D scene view (XY)** chuyển sang phép chiếu trực giao để bố trí scene 2D.

## Kết quả trên Windows x64

- Đã thử Shift + chuột phải bằng input Windows trong cả editor Play và bản game biên dịch. Camera tiếp tục xoay sau khi thả nút. Tab tạm nhả con trỏ và chặn di chuyển trong lúc đang chỉnh. Đóng bảng khôi phục chế độ nhìn trước đó. Trong cả hai bản, chọn Night đổi độ sáng của cảnh, tắt HDR đổi đường render và đặt Render scale ở 50% giảm một nửa chiều rộng render.

- Trong scene thật, phép đo sau một lượt kéo 33 pixel sang phải và 16 pixel lên trên cho sai số chiếu lại dưới 0,1 pixel ở cả góc nhìn phối cảnh và trực giao. Khi zoom ngay trên cây, điểm bề mặt vẫn nằm ở vị trí con trỏ. Đã thử đổi nút kéo sang chuột phải, đổi chiều xoay, giữ Ctrl để zoom, nạp lại thiết lập và từ chối hai lệnh trùng nút.
- Kéo tay nắm camera trong viewport đã đổi FOV từ 47° xuống 39,8°. Đã thử Undo sau khi đổi FOV và sau khi đặt camera theo góc nhìn editor. Ảnh preview 16∶9 của Willowmere hiển thị trong Inspector trong khi viewport chính vẫn dùng camera tự do.
- Đã nạp và xoay GLB trong Inspector, chuyển từ asset đến instance, thử cô lập, xem collider địa hình, vẽ biên, rải cây, tách instance và Undo. Một lượt thử trên project khác đã cài được graph điều khiển, biên dịch, Undo rồi Redo và biên dịch lại.
- Giữ D trong 24 frame ở bước thời gian 1/60 giây di chuyển 1,40 đơn vị trong cả runtime và EXE. Đi tới từ điểm xuất phát dừng ở Z = 6,25 trước mặt nước. Replay thử vật cản tại tảng đá đầu tiên dừng ở Z ≈ 6,12. Với cùng lộ trình và collider của riêng tảng đá đó được bỏ đi, camera đi tới Z ≈ 4,19.
- Bản ZIP được giải nén sang thư mục khác rồi chạy EXE với PATH chỉ chứa Windows System32. Ảnh GPU sau ba frame được so từng pixel với bản đóng gói gốc. GIF dùng các frame của EXE, kích thước 864 × 486, 96 frame và lặp liên tục.

## Kết quả render và build sau khi chỉnh viewport

Trên Intel Iris Xe, viewport 1628 × 609 ở góc tổng quan hồ dùng trung bình 91,84% GPU 3D khi editor dừng ở bản trước. Cùng kích thước, góc tổng quan và tiến trình native, bản mới có năm mẫu liên tiếp bằng 0% khi đứng yên. Sau Play rồi Stop cũng thu được năm mẫu bằng 0%. Khi gửi thao tác xoay camera liên tục, năm mẫu nằm trong khoảng 31–45%. Khi Play ở giới hạn 30 FPS và bật VSync, GPU đạt 46–74% với tốc độ ổn định khoảng 29 FPS. Đây là bộ đếm Windows của tiến trình viewport, lấy một mẫu mỗi giây.

Với cùng snapshot và cache Willowmere đã nóng, Build Game qua worker cũ mất 8,21 giây và worker mới mất 4,51 giây. Editor đã chạy Build Game thành công và nhận được log. Play tái sử dụng host đang mở cho graph built-in. Cả host và EXE sử dụng Windows GUI subsystem. Trong lần quan sát qua Play/Stop, không xuất hiện cửa sổ console mới.

Các phép thử gồm chuyển bảy preset bằng phím T trong bản đóng gói, giải nén sang vị trí khác, so ảnh hoàng hôn từng pixel, so frame cùng thời gian có/không có cơn gió G, đổi chu kỳ ngày và Undo trong editor. Cùng camera thử, giảm bán kính model chi tiết từ 1000 xuống 0 làm bộ đếm tam giác của lượt vẽ chính giảm từ 726.278 xuống 644.454. GIF được thu lại từ bản Windows sau khi thay đổi.

## Chất lượng và tải GPU ở góc nhìn người chơi

Đo trên Intel Iris Xe với cửa sổ 1280 × 720, cùng camera nhìn ra hồ, 573 entity sau khi Play, VSync bật và giới hạn 30 FPS. Mỗi lần đo khởi động lại game và đóng bảng Tab trước khi lấy mẫu. Cột GPU là trung vị của bảy mẫu bộ đếm 3D của tiến trình, mỗi giây một mẫu. FPS lấy từ runtime. Số tam giác chỉ tính lượt vẽ màu chính.

| Phiên bản / mức | GPU 3D trung vị | FPS | Tam giác |
| --- | ---: | ---: | ---: |
| Trước tối ưu | 55,9% | 29,4 | 810.782 |
| Economy | 35,4% | 29,4 | 392.196 |
| Balanced | 35,8% | 29,6 | 577.872 |
| Natural Ultra | 85,3% | 29,7 | 670.422 |

Trong lượt đi và xoay bằng W và phím mũi tên ở Economy, lượt vẽ chính dao động từ 16.904 đến 473.610 tam giác tùy hướng nhìn. Các phép đo tải phụ thuộc xung GPU và cảnh. Ở góc cố định, Economy giảm tam giác rõ hơn mức giảm tải GPU so với Balanced.

Engine loại cây cỏ theo hộp bao đã nới đủ cho gió, kiểm tra từng tầng bóng theo camera của đèn và kiểm tra ảnh gương theo camera phản chiếu. Các dải chỉ mục trên lưới địa hình được xếp theo ô rồi kiểm tra riêng. Cây, cụm hoa, núi và một số tảng đá ven bờ đổi mesh theo kích thước hình chiếu. Logic đi bộ, va chạm và thời gian trong graph vẫn chạy. Cách chọn độ chi tiết xa và loại theo vùng nhìn tham khảo [Distant Horizons](https://modrinth.com/mod/distanthorizons) và [tài liệu visibility của Unreal Engine](https://dev.epicgames.com/documentation/en-us/unreal-engine/visibility-and-occlusion-culling-in-unreal-engine).

Balanced tái sử dụng bản đồ bóng và ảnh gương giữa các lần cập nhật khi camera đứng yên. Engine vẽ lại khi camera đổi góc. Economy dùng phản xạ bầu trời trên nước. Natural Ultra dựng gương và bóng mỗi khung hình, render nội bộ 1920 × 1080 ở cửa sổ thử, và chuyển độ sắc nét của bóng dần giữa ba tầng. Bản Windows giải nén riêng đã được kiểm bằng phím Tab, chọn chất lượng, đổi ánh sáng và khóa/nhả chuột. [Nguồn vật liệu quét](assets/CREDITS.md)

Bộ 34 kiểm thử hồi quy về ánh sáng, nước, vật liệu, phản chiếu, hoạt ảnh và đóng gói đã đạt. Một phép thử liên kết tượng trưng bị bỏ qua vì Windows không cho tạo liên kết trong môi trường kiểm thử. Trong một lần kiểm tra qua bàn phím giả lập hệ thống, W không tới được điều khiển tiến. Gửi phím vào đúng cửa sổ game và chạy replay ở cả runtime biên dịch lẫn thông dịch đều di chuyển được. Chưa xác định nguyên nhân ở đường input hệ thống.

## Giới hạn còn lại

- Cảnh ban đầu có shader riêng cho vân đá, thân cây và khúc xạ đáy hồ. Bản native dùng glTF có pháp tuyến và texture, gợn sóng bề mặt, bầu trời thủ tục và sương theo khoảng cách/độ cao. Mô phỏng tán xạ thể tích và khúc xạ đáy hồ theo độ sâu là hai cải tiến kế tiếp để đưa hình ảnh gần bản đầu hơn.
- Renderer hỗ trợ bốn nguồn sáng trong một lượt vẽ vật liệu và bóng cascade của một đèn định hướng. Natural Ultra dùng TAA để giảm nhấp nháy tán lá. Economy và Balanced dùng FXAA.
- LOD hiện chọn các mesh tĩnh đã chuẩn bị theo bán kính và kích thước màn hình. Ngưỡng chuyển mức có khoảng trễ mặc định 8%. Cảnh có thể [phân vùng tài nguyên theo ô](../../docs/feature-pipeline.md#world-streaming) bằng cách gán ID từng entity. Tạo LOD tự động và loại vật bị che khuất hoàn toàn vẫn là hướng cải tiến cho cảnh rừng lớn. Mesh có xương vẫn dùng đường xử lý đỉnh riêng và tính lại pháp tuyến theo mặt.

- Vùng đi bộ hiện là hình chữ nhật theo trục X/Z. Nước được chặn theo độ cao sàn tối thiểu. Một bờ có hang, cầu hoặc nhiều tầng sẽ cần vùng đa giác hoặc liên kết điều hướng riêng.
- Bộ điều khiển quét lần hai theo tiếp tuyến để trượt dọc vật cản. Bước qua bậc cao và xử lý các vật thể động cần thêm logic chuyển động. Collider của thân cây và đá trong mẫu là khối hộp gần đúng.
- Cọ tạo entity riêng để tiện chọn và sửa. Các địa hình rất lớn sẽ cần phân vùng, xem trước mật độ và đo chi phí render với số instance cao hơn. Đường dây collider được lấy mẫu ở mesh nhiều hơn 4.096 tam giác.
- Gió dùng chung một trường dao động, có biến thiên theo vị trí. Cây có thân và cành nhiều tầng sẽ cần trọng số riêng của nghệ sĩ. Phản chiếu phẳng, phép dò trên màn hình và atlas môi trường đều có giới hạn khi che khuất và ở góc nhìn sát mặt nước.
- Kết quả kiểm chứng áp dụng cho Windows x64/Vulkan trên máy thử. Số đo FPS ở trên áp dụng cho góc máy và độ phân giải đã nêu. Android và các GPU khác chưa được kiểm tra lại.
