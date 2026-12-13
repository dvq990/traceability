# ADR 0002: Chỉ thu và chỉ gửi dữ liệu tối thiểu; đồng ý có bằng chứng; mọi lần gửi ra nước ngoài được ghi sổ

Trạng thái: chấp nhận, cập nhật ở bản 0.2 sau khi đối chiếu Luật 91/2025 và Nghị định 356/2025
(chi tiết: [../phap-ly-du-lieu.md](../phap-ly-du-lieu.md))

## Bối cảnh

EUDR cần tọa độ từng thửa, quốc gia, khối lượng, thời gian thu hoạch, định danh bên cung cấp và bên nhận, cùng bằng
chứng không phá rừng và hợp pháp. Nhà nhập khẩu EU nộp tờ khai thẩm định; công ty xuất khẩu cung cấp dữ liệu. Luật
Bảo vệ dữ liệu cá nhân 91/2025 và Nghị định 356/2025 có hiệu lực từ 01/01/2026. Vị trí lấy qua dịch vụ định vị là
dữ liệu nhạy cảm. Đại lý lo bị lộ nguồn hàng nếu khai danh sách hộ.

## Quyết định

- Gói GeoJSON gửi ra nước ngoài chỉ có tọa độ, diện tích, xã, tỉnh và mã quốc gia. Không có tên hộ
  (`ProducerName` là tùy chọn).
- Không lưu số căn cước, không chụp giấy tờ tùy thân. Giấy tờ đất chỉ lưu loại và số.
- GPS chỉ bật khi người dùng bấm đo; chỉ lưu vị trí thửa.
- Đồng ý dựa trên một thông báo đầy đủ, có phiên bản và mã SHA-256; bản ghi đồng ý lưu mã đó, cách lấy và số phiếu
  giấy khi đại lý ghi thay. Hai nút riêng, không chọn sẵn. Rút lại có hiệu lực ngay.
- Hộ tự tải dữ liệu và gửi yêu cầu sửa, hạn chế, phản đối, xóa; doanh nghiệp xử lý trong thời hạn của Nghị định 356.
- Xóa là khử nhận dạng: tên, điện thoại, giấy tờ đất, tọa độ thửa. Dữ liệu đã nằm trong lô xuất được giữ đến hết 5
  năm sau ngày xuất, trong thời gian đó chỉ lưu.
- Gói tọa độ chỉ xuất theo lô xuất có tên nhà nhập khẩu; mỗi lần gửi ghi vào sổ chuyển dữ liệu ra nước ngoài.
- Đại lý chỉ thấy hộ do mình đăng ký. Mọi lần xem phiếu, nhận hàng, gửi tọa độ đều ghi nhật ký cho hộ xem.

## Cái giá

- Khi cơ quan chức năng EU hỏi sâu, công ty phải tra danh tính hộ từ hệ thống của mình, không có sẵn trong gói.
- Thêm bước đồng ý có phiếu giấy làm chậm việc đăng ký hộ mới.
- Một hộ rút đồng ý hoặc yêu cầu hạn chế có thể làm kẹt lô xuất chưa gửi (ADR 0003).
