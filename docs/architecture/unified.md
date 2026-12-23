# NaChance – kiến trúc hợp nhất

Nhánh thử nghiệm dùng giao diện Qt và giữ cách vận hành của main. Core có thể mở độc lập. Mỗi workshop dùng cửa sổ riêng hoặc tự chạy trong tiến trình riêng.

## Chạy thử

Mở NaChance.py bằng môi trường Qt của dự án. Danh sách bên trái hiển thị các workshop có launcher hoặc adapter tương thích Qt tại thời điểm mở ứng dụng. Manifest hỏng không chặn Core; workshop chỉ có UI Tk không được nhúng vào Qt. Chọn OPEN cạnh crop_print_lite để mở Crop Print Lite. CLOSE yêu cầu tiến trình lưu phiên và thoát nếu launcher hỗ trợ kênh điều khiển. Khi thêm hoặc gỡ shop, mở lại NaChance để tạo phiên mới.

- Ctrl+O chọn ảnh cho Core hoặc shop Qt đang hoạt động.
- Ctrl+R chạy Layout hoặc Photo. Trong Core, phím này chạy pipeline đang chọn. Tiến trình độc lập chưa có cổng Run thì Không chạy; dùng Window → Open / Focus để chuyển cửa sổ nếu launcher hỗ trợ.
- F2 bật hoặc tắt xem trước cho shop hỗ trợ.
- Tool → System → Sync Workshop Models chạy đồng bộ tài nguyên qua Core. Cửa sổ Qt chỉ kiểm kê kho cục bộ khi mở. Bootstrap và launcher ngoài có thể có quy trình cài đặt riêng.

## Phân chia trách nhiệm

| Thành phần | Trách nhiệm |
| --- | --- |
| Core và app/workshop_discovery.py | Đọc manifest và lọc descriptor hợp lệ, không nhập UI khi lập danh sách Qt |
| app/qt_ui/main_window.py | Giao diện Core, lệnh theo ngữ cảnh, theme, cấu hình, tài nguyên |
| app/qt_ui/window_manager.py và windows.py | Mở, đóng, chuyển cửa sổ, quản lý preview |
| app/qt_ui/process_manager.py | Khởi chạy, gửi lệnh và theo dõi tiến trình độc lập |
| app/qt_ui/adapters.py và các tệp *_adapter.py | Ánh xạ lệnh Qt cho các shop tích hợp sẵn, nạp engine khi dùng |
| app/qt_ui/pipeline.py | Lưu từng bước và chuyển kết quả sang bước kế tiếp khi worker báo xong |
| core/document.py | Đọc và ghi .nachance-state. Đường dẫn import cũ của Photo vẫn dùng được |

## Thêm shop

Ưu tiên launcher độc lập nếu shop đã có giao diện riêng. Dùng khai báo self_hosted và launcher tương tự workshops/crop_print_lite/manifest.json. Giữ mã xử lý trong shop. Không cần thêm tên vào cửa sổ chính để shop xuất hiện.

Photo, Layout và Onboarding là adapter tương thích nội bộ: manifest của mỗi shop khai báo `ui.qt_adapter`; host chỉ tra bảng adapter có sẵn. Manifest không thể gọi tùy ý vào host. Không cần viết adapter như vậy cho workshop bên ngoài có launcher riêng. Host lấy danh sách nhận ảnh từ `io.accepts` và chỉ hiện đích có cổng nhận thực tế. Với `json-lines-v1`, host gửi `open` kèm đường dẫn UTF-8 và dùng EOF để yêu cầu đóng. Gửi thành công không đồng nghĩa workshop đã xử lý xong.

Photo có input riêng; nhận ảnh từ Core hoặc chạy pipeline không thay thế input Core. Snapshot, Cancel và kiểm tra đang bận do adapter cung cấp. Các adapter tương thích vẫn dùng chung đối tượng cửa sổ chính trong bản này, chưa phải các controller Qt hoàn toàn độc lập.

Pipeline chỉ chạy workshop có cả cổng nhận ảnh và cổng chạy trả đường dẫn output. Hiện Layout và Photo có đủ hai cổng. Mỗi lượt chạy có thư mục tạm riêng, chỉ chuyển bước khi tệp kết quả tồn tại. Crop Print hiện nhận ảnh nhưng chưa trả kết quả tự động cho pipeline.

## Kiểm tra

Chạy python -m pytest -q với QT_QPA_PLATFORM=offscreen. Bài kiểm thử pipeline trong tests/qt/test_unified_host.py dùng ảnh thật và thay worker bằng hàm kiểm thử. Bài kiểm thử launcher chạy một tiến trình thật với tên thư mục mới, gửi đường dẫn tiếng Việt và đóng bằng EOF, không cần model. Kiểm thử Windows tự động không thay cho việc mở Crop Print thật, kiểm tra máy in và GPU. Xem [checklist nghiệm thu Windows](#nghiệm-thu-trên-windows).

## Nghiệm thu trên Windows

1. Trong GitHub Desktop, chọn nhánh `refactor/unified-architecture` rồi Fetch/Pull. Mở đúng bản checkout bằng **Show in Explorer**, chạy `NaChance.py`.
2. Mở Crop Print Lite bằng OPEN, dùng Window → Open / Focus, xác nhận không sinh cửa sổ thứ hai.
3. Từ Core, chuyển một ảnh có tên tiếng Việt sang Crop Print. Cắt, xếp phôi và in thử; GPU và máy in không phải điều kiện để Core khởi động.
4. Bấm CLOSE, mở lại và kiểm tra phiên làm việc được lưu. Không xóa thư mục model chung để thử lại.
5. Nếu cần nghiệm thu Core trống, dùng bản sao checkout riêng, chuyển các thư mục workshop ra ngoài rồi khởi động lại. Không xóa workshop đang sử dụng.

## Các việc phải chốt trước khi thay main

| Việc còn lại | Tiêu chí hoàn thành |
| --- | --- |
| Tách adapter Qt cũ ra khỏi host | Photo, Layout và Onboarding giữ widget, trạng thái và worker trong từng controller; xóa một adapter không cần sửa cửa sổ chính. |
| Chuẩn hóa trao đổi với tiến trình riêng | Workshop khai báo lệnh thực sự hỗ trợ; Core phân biệt đã gửi, đã nhận, thành công và thất bại. Không coi lệnh focus là Run. |
| Kết nối môi trường và kho tài nguyên | Dùng một quy trình quản lý ở Core cho workshop đã chuyển đổi. Tải theo yêu cầu, không tự tải model khi mở host; giữ tương thích với kho hiện tại cho đến khi chuyển đổi được xác nhận. |
| Kiểm chứng ngoài CI | Chạy checklist trên Windows với ảnh thực và máy in; giữ nguyên `main` cho đến khi xác nhận. |

Không thêm workshop mẫu vào sản phẩm để chứng minh Core hoạt động. Các test tạo workshop tạm và xóa sau khi kiểm thử.
