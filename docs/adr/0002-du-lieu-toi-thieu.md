# ADR 0002: Chỉ thu và chỉ gửi dữ liệu tối thiểu

Trạng thái: chấp nhận cho bản 0.1

## Bối cảnh

EUDR cần tọa độ từng thửa, quốc gia, khối lượng, thời gian thu hoạch, định danh bên cung cấp và bên nhận, cùng bằng
chứng không phá rừng và hợp pháp. Nhà nhập khẩu EU nộp tờ khai thẩm định; công ty xuất khẩu cung cấp dữ liệu.
Luật Bảo vệ dữ liệu cá nhân của Việt Nam có hiệu lực từ 01/01/2026. Đại lý lo bị lộ nguồn hàng nếu khai danh sách hộ.

## Quyết định

- Gói GeoJSON gửi ra nước ngoài chỉ có tọa độ, diện tích, xã, tỉnh và mã quốc gia. Không có tên hộ
  (`ProducerName` là tùy chọn).
- Không lưu số CCCD. Giấy tờ đất chỉ lưu loại và số.
- Đồng ý chia sẻ là bản ghi riêng, có phiên bản nội dung, rút lại được; chưa đồng ý thì không vào dòng EU.
- Ghi lại mọi lần xem phiếu, nhận hàng và xuất gói tọa độ; nông hộ xem được.

## Cái giá

- Khi cơ quan chức năng EU hỏi sâu, công ty phải tra danh tính hộ từ hệ thống của mình, không có sẵn trong gói.
- Thêm một bước đồng ý làm chậm việc đăng ký hộ mới.
