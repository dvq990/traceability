# Sổ Vườn

Hồ sơ EUDR cho vườn cà phê: nông hộ tự đánh dấu thửa trên điện thoại, ghi đợt hái, tạo phiếu bán có mã QR;
đại lý quét mã khi nhận hàng; doanh nghiệp gom phiếu thành lô, kiểm đủ 7 nhóm thông tin của EUDR và xuất gói
tọa độ GeoJSON cho nhà nhập khẩu châu Âu.

*Sổ Vườn is an offline-first web app and API that helps smallholder coffee farmers, buying agents and exporters
assemble EUDR traceability data: plot geolocation with field checks, harvest periods, sale tickets with QR codes,
agent intake, lot checks against the seven groups of Article 9 information, and a GeoJSON package in the format
the EUDR Information System accepts.*

> Dữ liệu trong bản demo là dữ liệu mẫu. Lớp “mất rừng sau 2020” đi kèm chỉ là một đa giác mẫu cho khu demo:
> khi dùng thật phải thay bằng bản đồ rừng chính thức (xem [Lớp rừng](#lớp-rừng)).

## Ba vai, một chuỗi

| Vai | Làm gì trong app |
| --- | --- |
| Nông hộ | Đứng giữa vườn bấm một nút (thửa dưới 4 ha) hoặc đi quanh vườn bấm từng góc (từ 4 ha); ghi đợt hái; tạo phiếu bán có mã QR; đồng ý hoặc rút lại việc chia sẻ dữ liệu; xem ai đã xem dữ liệu của mình |
| Đại lý, HTX | Quét mã phiếu bằng camera hoặc nhập tay khi nhận hàng; nhập thay cho hộ không có smartphone (ghi rõ “nhập thay”) |
| Doanh nghiệp | Gom phiếu dòng EU thành lô, kiểm 7 nhóm, xuất GeoJSON; xem độ phủ hồ sơ và việc cần làm theo từng hộ |

## Chạy thử trên máy

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
python -m sovuon.seed                                   # dữ liệu mẫu vào sovuon.db
python -m sovuon                                        # http://localhost:8000
```

Tài khoản mẫu: nông hộ `0905555101` / `1111`, đại lý `0905555201` / `2222`, doanh nghiệp `0905555301` / `3333`.

**Dùng trên điện thoại ngoài vườn:** trình duyệt chỉ cho lấy GPS, bật camera và chạy offline khi trang được mở qua
HTTPS (hoặc `localhost`). Đặt app sau một reverse proxy có chứng chỉ (IIS, nginx, Caddy) hoặc dùng một tunnel
HTTPS khi thử. Mở bằng Chrome trên Android rồi chọn “Thêm vào màn hình chính”.

## Kiểm tra lúc đo thửa

Mỗi lỗi có lời nhắn bằng tiếng Việt cho người đang đứng ngoài vườn và một mã cố định cho kỹ thuật tra cứu.
“Chặn” nghĩa là thửa không vào được dòng hàng đi EU.

| Mã | Mức | Khi nào |
| --- | --- | --- |
| `NO_GEOMETRY` | chặn | chưa có vị trí |
| `PRECISION_LOW` | chặn | tọa độ chép tay có ít hơn 5 chữ số thập phân (không áp dụng cho số đọc từ GPS) |
| `OUTSIDE_VN` | chặn | nằm ngoài Việt Nam, thường do đảo kinh độ và vĩ độ |
| `POLYGON_REQUIRED` | chặn | thửa từ 4 ha trở lên mà chỉ có một điểm |
| `TOO_FEW_VERTICES`, `SELF_INTERSECTION`, `INVALID_POLYGON` | chặn | đa giác dưới 3 góc, tự cắt, hoặc không hợp lệ |
| `DEFORESTATION` | chặn | thửa chạm vùng mất rừng sau 31/12/2020 trong lớp rừng đang dùng |
| `GPS_ACCURACY` | lưu ý | sai số GPS trên 15 m |
| `DUPLICATE_VERTEX`, `AREA_MISMATCH` | lưu ý | góc trùng; diện tích vẽ lệch trên 30% so với giấy tờ |
| `OVERLAP`, `DUPLICATE_POINT` | lưu ý | chồng lấn hoặc trùng điểm với thửa của hộ khác |
| `LAND_DOCUMENT_MISSING` | lưu ý | chưa có giấy tờ quyền sử dụng đất hoặc hợp đồng thuê |

Khi nhận hàng, phiếu còn bị kiểm thêm: hộ đã đồng ý chia sẻ chưa (`NO_CONSENT`), thửa còn lỗi chặn không
(`PLOT_NOT_READY`), đã ghi đợt hái của vụ đó chưa (`NO_HARVEST_RECORD`), và tổng đã bán trong vụ có vượt
diện tích nhân năng suất hợp lý không (`OVER_YIELD`, mặc định 4.000 kg nhân mỗi ha, đặt bằng `SOVUON_YIELD_KG_HA`).
Phiếu có lỗi chặn vẫn nhận được, nhưng vào dòng thường, không vào lô EU.

## 7 nhóm thông tin EUDR nằm ở đâu

| Nhóm | Lấy từ | Kiểm ở |
| --- | --- | --- |
| Không phá rừng, sản xuất hợp pháp | kết quả chồng thửa lên lớp rừng (lưu tên lớp và ngày kiểm); loại và số giấy tờ đất | `geo.check_plot`, `eudr.lot_check` |
| Mô tả sản phẩm | mã HS và mô tả của lô (mặc định 0901 11, Robusta nhân xanh) | `lots` |
| Khối lượng | kg trên phiếu thu mua; giới hạn năng suất theo thửa | `receipts`, `OVER_YIELD` |
| Quốc gia | tọa độ trong lãnh thổ Việt Nam; `ProducerCountry: "VN"` | `OUTSIDE_VN` |
| Tọa độ thửa | điểm hoặc đa giác, sai số GPS, nguồn (GPS, chép tay, đại lý nhập thay) | `plots` |
| Thời gian thu hoạch | đợt hái gắn với thửa và vụ; giữ trong hệ thống, không đưa vào GeoJSON | `harvests` |
| Định danh, đồng ý | hộ, đại lý, người nhận; bản ghi đồng ý có phiên bản nội dung | `households`, `consents`, `users` |

Chi tiết và lý do thiết kế: [docs/eudr-mapping.md](docs/eudr-mapping.md).

## Gói GeoJSON

Theo mô tả GeoJSON của hệ thống EUDR: WGS 84, thứ tự `[kinh độ, vĩ độ]`, tối đa 6 chữ số thập phân; chỉ
`Point` và `Polygon`; đa giác khép kín, ít nhất 4 vị trí, không lỗ, không tự cắt; thuộc tính `ProducerCountry`
(mã ISO 2 ký tự), `ProductionPlace` (xã, tỉnh) và `Area` (số, đơn vị ha, cho điểm). Gói **không có tên nông hộ**:
`ProducerName` là trường tùy chọn nên bỏ, tên và số điện thoại ở lại trong công ty. Trước khi trả file, server chạy
`eudr.validate_eu_geojson`; lô chưa đạt đủ 7 nhóm thì API trả 409.

## Dữ liệu cá nhân

- Đồng ý chia sẻ do chính hộ bấm, rút lại được; đại lý chỉ ghi nhận thay khi có phiếu giấy (phiên bản đồng ý ghi rõ
  “recorded-by-agent”). Chưa đồng ý thì phiếu không vào dòng EU.
- Mọi lần đại lý xem phiếu, nhận hàng và doanh nghiệp xuất gói tọa độ đều được ghi lại; nông hộ xem được trong tab Hồ sơ.
- Không lưu số CCCD. Giấy tờ đất chỉ lưu loại và số.

Phần này là định hướng kỹ thuật theo Luật Bảo vệ dữ liệu cá nhân, không thay cho ý kiến pháp chế.

## Offline

Trang ứng dụng được service worker giữ lại nên mở được khi mất sóng. Dữ liệu đã xem được lưu trên máy để đọc lại.
Thửa, đợt hái, phiếu, đồng ý và phiếu nhận hàng ghi lúc mất sóng nằm trong hàng chờ trên máy và được gửi khi có
sóng. Mỗi bản ghi mang một `client_id` tạo trên điện thoại, nên gửi lại bao nhiêu lần cũng không sinh bản trùng.
Riêng phiếu bán cần có sóng để lấy mã.

## Lớp rừng

`SOVUON_FOREST_LAYER` trỏ tới một file GeoJSON gồm các đa giác mất rừng sau 31/12/2020. File đi kèm chỉ là mẫu.
Khi dùng thật, thay bằng lớp từ cơ sở dữ liệu rừng quốc gia phục vụ EUDR khi được cung cấp, hoặc từ nguồn công khai
như Global Forest Watch, rồi gọi `POST /api/plots/{id}/recheck` cho các thửa cũ. Mỗi thửa lưu tên lớp đã dùng để kiểm.

## Kiểm thử

```bash
ruff check src tests && pytest                      # 23 test: hình học, quyền, offline, luồng đủ, GeoJSON
pip install playwright && playwright install chromium
python tests/e2e/run_e2e.py                          # chạy app thật trong Chromium, cả ba vai
```

## Giới hạn của bản này

- Đăng nhập bằng số điện thoại và mã PIN; chưa có OTP, chưa có phân quyền theo vùng cho nhiều đại lý.
- SQLite trên một máy chủ; đủ cho một HTX hoặc một vùng thu mua. Lên PostgreSQL và PostGIS khi nhiều vùng cùng ghi.
- Chưa sửa hoặc xóa thửa trong app; đo lại thì tạo thửa mới.
- Quét QR bằng camera chỉ chạy ở trình duyệt có `BarcodeDetector` (Chrome trên Android); nơi khác nhập mã tay.
- Không có ảnh nền bản đồ khi offline; app vẽ hình dạng thửa theo tọa độ.

Quyết định kiến trúc: [docs/adr/0001-pwa-fastapi-sqlite.md](docs/adr/0001-pwa-fastapi-sqlite.md),
[docs/adr/0002-du-lieu-toi-thieu.md](docs/adr/0002-du-lieu-toi-thieu.md).
