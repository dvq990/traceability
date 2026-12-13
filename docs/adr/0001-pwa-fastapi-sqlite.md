# ADR 0001: Web app chạy offline, FastAPI, SQLite và Shapely

Trạng thái: chấp nhận cho bản 0.1

## Bối cảnh

Người dùng chính là nông hộ trồng cà phê ở Tây Nguyên: điện thoại Android phổ thông, sóng chập chờn ngoài rẫy,
nhiều người ngại cài app. Đại lý và doanh nghiệp dùng điện thoại hoặc máy tính văn phòng. Một vùng thu mua có vài
nghìn hộ và vài chục nghìn phiếu mỗi vụ: tải rất nhỏ. Đội vận hành nhỏ.

## Quyết định

- Giao diện là web app cài được lên màn hình chính, mở bằng đường link, chạy khi mất sóng (service worker giữ
  trang; dữ liệu đọc được lưu trên máy; ghi vào hàng chờ). Không qua cửa hàng ứng dụng, không cần build.
- Máy chủ FastAPI, lưu SQLite một file. Kiểm hình học bằng Shapely; diện tích tính trên ellipsoid WGS 84 bằng pyproj.
- Mỗi bản ghi tạo trên điện thoại mang `client_id`; server bỏ qua bản gửi lại. Đây là cách “gửi ít nhất một lần
  cộng ghi idempotent”, đủ để không mất và không trùng khi mạng đứt giữa chừng.
- Cùng một bộ quy tắc kiểm chạy ở hai nơi: bản rút gọn trên điện thoại để báo lỗi ngay lúc đo, bản đầy đủ trên
  server là kết quả chính thức.

## Phương án đã loại

- App Android gốc: phải qua CH Play, cập nhật chậm, tốn công gấp đôi khi cần thêm iOS.
- Zalo Mini App: quen thuộc với nông dân nhưng cần tài khoản doanh nghiệp và qua duyệt; để dành cho bản sau,
  dùng lại cùng API.
- PostgreSQL và PostGIS ngay từ đầu: thêm một hệ thống phải vận hành trong khi tải chưa cần.

## Cái giá

- SQLite chỉ một máy ghi; nhiều vùng cùng ghi thì phải chuyển PostgreSQL.
- Hàng chờ offline dùng localStorage; khi thêm ảnh thửa hoặc giấy tờ thì phải chuyển sang IndexedDB.
- GPS, camera và service worker chỉ chạy qua HTTPS.

## Xem lại khi

Trên 3 vùng thu mua cùng ghi, cần truy vấn không gian phức tạp ở server, hoặc cần lưu ảnh.
