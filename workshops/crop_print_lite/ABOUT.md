# Crop_print_Lite · Cắt ảnh và xếp phôi

Trong NaChance Qt, chọn **crop_print_lite → OPEN**. Cửa sổ riêng có hai tab **Cắt ảnh** và **Xếp phôi**. Dùng Ctrl+O để chọn ảnh, Ctrl+Shift+O để chọn thư mục hoặc kéo thả trực tiếp. Có thể chọn crop_print_lite trong Workshop Exchange để gửi ảnh kết quả từ Core. Gửi ảnh mới sẽ thay danh sách nguồn trong tab Cắt ảnh.

- Trong Core, mở lại bằng lệnh Run sẽ đưa cửa sổ đang chạy lên trước. Chọn CLOSE để lưu phiên và đóng. Khi đóng bằng dấu X, Core tự cập nhật nút OPEN.
- Ảnh được lưu hoặc in trong workshop. Chưa tự động chuyển kết quả trở lại pipeline của Core.
- Lần đầu cần Internet nếu thiếu thư viện. Dùng Python 3.10–3.12 x64 của NaChance để tạo môi trường riêng. Quá trình cài có thể mất vài phút. Nếu đóng lúc đang cài, tiến trình cài sẽ hoàn tất trước khi cửa sổ đóng.
- Trên Windows, thư viện và mô hình nằm trong %LOCALAPPDATA%\HxTruong\Crop_print. Workshop dùng lại môi trường tương thích và mô hình của bản Lite độc lập. Gỡ mô hình ở đây cũng ảnh hưởng bản độc lập nếu cùng kho. Kiểm tra nachance.log trong thư mục đó khi gặp lỗi.
- Không cần mô hình để cắt thủ công và xếp phôi. Muốn tự nhận diện, vào **Cắt ảnh → Quản lý mô hình** và tải mô hình cần dùng. ONNX Runtime chỉ cài theo yêu cầu.

## Tích hợp

Mã trong source/ lấy từ [nghiencuu/apps/Crop_print_Lite](https://github.com/HxTruongVn/nghiencuu/tree/8a86ffb51de82ab51626493556254da9e76a22c0/apps/Crop_print_Lite). Chỉ đưa vào mã studio, các tệp requirements cần khi chạy và giấy phép mô hình. Không kèm EXE, mô hình, dữ liệu mẫu hay bộ cài Go. Khi cập nhật, đối chiếu lại với repo nguồn.

Manifest dùng launcher process. NaChance gửi từng dòng JSON qua stdin khi launcher khai báo json-lines-v1. Lệnh open có trường path, focus kích hoạt cửa sổ, EOF yêu cầu đóng. PyQt6 chạy trong tiến trình riêng, tách khỏi PySide6. Có thể chạy từ thư mục gốc bằng `python -m workshops.crop_print_lite` với đường dẫn ảnh hoặc thư mục tùy chọn.
