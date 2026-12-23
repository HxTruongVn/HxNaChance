# NaChance – kiến trúc hợp nhất

Nhánh thử nghiệm dùng giao diện Qt và giữ cách vận hành của main. Core có thể mở độc lập. Mỗi workshop dùng cửa sổ riêng hoặc tự chạy trong tiến trình riêng.

## Chạy thử

Mở NaChance.py bằng môi trường Qt của dự án. Danh sách bên trái hiển thị các thư mục workshop hợp lệ tại thời điểm mở ứng dụng. Chọn OPEN cạnh crop_print_lite để mở Crop Print Lite. CLOSE yêu cầu tiến trình lưu phiên và thoát nếu launcher hỗ trợ kênh điều khiển. Khi thêm hoặc gỡ shop, mở lại NaChance để tạo phiên mới.

- Ctrl+O chọn ảnh cho Core hoặc shop Qt đang hoạt động.
- Ctrl+R chạy Layout hoặc Photo. Trong Core, phím này chạy pipeline đang chọn. Với tiến trình độc lập, host chỉ yêu cầu đưa cửa sổ lên trước.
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

Với UI Qt tích hợp, viết adapter phía host và đăng ký các hàm hỗ trợ trong BINDINGS. Chỉ đăng ký pipeline khi có cả hàm nhận ảnh và hàm chạy trả về đường dẫn output. Hiện chỉ Layout và Photo có đủ hai hàm. Không tự chạy hàm tùy ý theo tên lấy từ manifest. Các adapter Qt hiện còn dùng chung thuộc tính của cửa sổ chính và chưa cách ly hoàn toàn trạng thái từng shop.

## Kiểm tra

Chạy python -m pytest -q với QT_QPA_PLATFORM=offscreen. Bài kiểm thử pipeline trong tests/qt/test_unified_host.py dùng ảnh thật và thay worker bằng hàm kiểm thử. Cần kiểm tra thêm thao tác in, GPU và cửa sổ ngoài trên Windows khi phát hành.
