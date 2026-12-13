# EUDR: 7 nhóm thông tin và chỗ của chúng trong Sổ Vườn

Điều 9 của Quy định (EU) 2023/1115 liệt kê thông tin phải thu thập. Danh sách thường được gom thành 7 nhóm như dưới;
văn bản gốc tách “không phá rừng” và “hợp pháp” thành hai mục, và định danh gồm cả bên cung cấp lẫn bên nhận.

| Nhóm | Bảng, cột | Ai nhập | Kiểm tra | Gửi trong GeoJSON |
| --- | --- | --- | --- | --- |
| Không phá rừng sau 31/12/2020 | `plots.issues` (mã `DEFORESTATION`), `plots.forest_layer`, `plots.checked_at` | server | chồng thửa lên lớp mất rừng | không (chỉ tọa độ để bên nhận tự kiểm) |
| Sản xuất hợp pháp | `plots.land_doc_type`, `plots.land_doc_no` | nông hộ, đại lý | thiếu giấy tờ thì nhóm này không đạt | không |
| Mô tả sản phẩm | `lots.hs_code`, `lots.description` | doanh nghiệp | có mã HS | không |
| Khối lượng | `receipts.kg`, `tickets.kg` | đại lý cân, nông hộ khai | tổng bán theo thửa và vụ không vượt diện tích nhân năng suất | không |
| Quốc gia | suy ra từ tọa độ | server | tọa độ trong lãnh thổ Việt Nam | `ProducerCountry: "VN"` |
| Tọa độ thửa | `plots.geom_type`, `plots.coordinates`, `plots.gps_accuracy_m`, `plots.source` | nông hộ, đại lý | xem bảng mã lỗi trong README | `Point` hoặc `Polygon`, `Area` cho điểm |
| Thời gian thu hoạch | `harvests.date_from`, `harvests.date_to`, `harvests.season` | nông hộ, đại lý | có đợt hái của vụ trên phiếu bán | không (lưu 5 năm, gắn với thửa) |
| Định danh, đồng ý | `households`, `users`, `consents`, `access_log` | đại lý đăng ký, hộ đồng ý | đồng ý mới nhất là “có” | không có tên hộ |

## Vì sao ngày thu hoạch tách khỏi ngày bán

Nông dân thường trữ cà phê chờ giá rồi bán sau nhiều tháng. Ngày trên phiếu cân không phải ngày thu hoạch, nên app
ghi đợt hái riêng, gắn với thửa và vụ, và phiếu bán phải chỉ ra vụ.

## Vì sao có giới hạn năng suất

Một hộ bán nhiều hơn sức thửa của mình là dấu hiệu gom hàng từ nơi khác rồi gắn vào thửa đã có hồ sơ. Giới hạn mặc
định 4.000 kg nhân mỗi ha mỗi vụ là giả định để bắt dấu hiệu; chỉnh theo vùng bằng `SOVUON_YIELD_KG_HA`.
