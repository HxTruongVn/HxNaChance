# Crop_print_Lite · Cắt ảnh và xếp phôi

Trong NaChance Qt, chọn **crop_print_lite → OPEN**. Cửa sổ riêng có hai tab **Cắt ảnh** và **Xếp phôi**. Dùng Ctrl+O để chọn ảnh, Ctrl+Shift+O để chọn thư mục hoặc kéo thả trực tiếp. Có thể chọn crop_print_lite trong Workshop Exchange để gửi ảnh kết quả từ Core. Gửi ảnh mới sẽ thay danh sách nguồn trong tab Cắt ảnh.

- Trong Core, mở lại bằng lệnh Run sẽ đưa cửa sổ đang chạy lên trước. Chọn CLOSE để lưu phiên và đóng. Khi đóng bằng dấu X, Core tự cập nhật nút OPEN.
- Ảnh được lưu hoặc in trong workshop. Chưa tự động chuyển kết quả trở lại pipeline của Core.
- Lần đầu cần Internet nếu thiếu thư viện. Dùng Python 3.10–3.12 x64 của NaChance để tạo môi trường riêng. Quá trình cài có thể mất vài phút. Nếu đóng lúc đang cài, tiến trình cài sẽ hoàn tất trước khi cửa sổ đóng.
- Trên Windows, thư viện và mô hình nằm trong %LOCALAPPDATA%\HxTruong\Crop_print. Workshop dùng lại môi trường tương thích và mô hình của bản Lite độc lập. Gỡ mô hình ở đây cũng ảnh hưởng bản độc lập nếu cùng kho. Kiểm tra nachance.log trong thư mục đó khi gặp lỗi.
- OpenCV dò khung khi chưa cài AI. Chọn Tổng hợp để bỏ phiếu giữa các nguồn. Cả hai chế độ đều yêu cầu duyệt khung trước khi lưu. Muốn dùng chế độ Tự động để xử lý loạt, vào **Cắt ảnh → Quản lý mô hình** và tải mô hình cần dùng. ONNX Runtime chỉ cài theo yêu cầu.

## Tích hợp

Mã trong source/ lấy từ [nghiencuu/apps/crop-print](https://github.com/HxTruongVn/nghiencuu/tree/578136b73b3656cb6695e5a467f59305a782401c/apps/crop-print). Chỉ đưa vào mã studio, các tệp requirements cần khi chạy và giấy phép mô hình. Không kèm EXE, mô hình, dữ liệu mẫu hay bộ cài Go. Khi cập nhật, đối chiếu mã Git của từng tệp với source-lock.json. Chạy `python -m pytest tests/contract/test_crop_print_source.py` từ gốc repo để kiểm tra bản đã đưa vào Git.

Manifest dùng launcher process. NaChance gửi từng dòng JSON qua stdin khi launcher khai báo json-lines-v1. Lệnh open có trường path, focus kích hoạt cửa sổ, EOF yêu cầu đóng. PyQt6 chạy trong tiến trình riêng, tách khỏi PySide6. Có thể chạy từ thư mục gốc bằng `python -m workshops.crop_print_lite` với đường dẫn ảnh hoặc thư mục tùy chọn.
