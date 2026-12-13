# Sổ Vườn

Hồ sơ EUDR cho vườn cà phê, từ thửa đất tới container: nông hộ tự đánh dấu thửa trên điện thoại, ghi đợt hái,
tạo phiếu bán có mã QR; đại lý quét mã khi nhận hàng; doanh nghiệp sản xuất, xuất khẩu gom phiếu thành lô nguyên
liệu, chế biến, phân bổ vào lô xuất, kiểm đủ 7 nhóm thông tin của EUDR và gửi gói tọa độ cho nhà nhập khẩu châu Âu.
Dữ liệu cá nhân được xử lý theo Luật Bảo vệ dữ liệu cá nhân 91/2025 và Nghị định 356/2025.

*Sổ Vườn is an offline-first web app and API for EUDR traceability of smallholder coffee: plot geolocation with
field checks, harvest periods, sale tickets with QR codes, agent intake, purchase lots, processing batches with
segregation rules, export shipments with a 7-group check, the GeoJSON package for the EUDR Information System, and
personal data protection under Vietnam's Law 91/2025 (notice and verifiable consent, data subject requests with
statutory deadlines, a register of transfers abroad, retention and erasure).*

> Dữ liệu trong bản demo là dữ liệu mẫu. Lớp “mất rừng sau 2020” đi kèm chỉ là một đa giác mẫu cho khu demo:
> khi dùng thật phải thay bằng bản đồ rừng chính thức (xem [Lớp rừng](#lớp-rừng)).

## Ba vai, một chuỗi

| Vai | Làm gì trong app |
| --- | --- |
| Nông hộ | Đứng giữa vườn bấm một nút (thửa dưới 4 ha) hoặc đi quanh vườn bấm từng góc (từ 4 ha); ghi đợt hái; tạo phiếu bán có mã QR; đọc thông báo xử lý dữ liệu rồi đồng ý hoặc không; tải toàn bộ dữ liệu của mình; gửi yêu cầu sửa, hạn chế, phản đối, xóa; xem ai đã xem dữ liệu của mình |
| Đại lý, HTX | Quét mã phiếu bằng camera hoặc nhập tay khi nhận hàng; nhập thay cho hộ không có smartphone (ghi rõ “nhập thay”, đồng ý phải kèm số phiếu giấy hộ đã ký). Chỉ thấy hộ do mình đăng ký |
| Doanh nghiệp sản xuất, xuất khẩu | **Lô**: gom phiếu dòng EU thành lô nguyên liệu, kiểm 7 nhóm. **Chế biến**: đưa lô đạt vào mẻ, nhập cân vào, các loại hàng ra, phụ phẩm. **Xuất hàng**: tạo lô xuất (hợp đồng, nhà nhập khẩu, container), kiểm 7 nhóm ở mức lô xuất, gửi gói tọa độ, tải hồ sơ thông tin thẩm định, lưu mã DDS, đánh dấu đã xuất, truy xuất ngược tới phiếu và thửa. **Dữ liệu**: xử lý yêu cầu của hộ đúng hạn, sổ chuyển dữ liệu ra nước ngoài, số chủ thể so với ngưỡng. **Độ phủ**: việc cần làm theo từng hộ |

## Chạy thử trên máy

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
python -m sovuon.seed                                   # dữ liệu mẫu vào sovuon.db
python -m sovuon                                        # http://localhost:8000
```

Tài khoản mẫu: nông hộ `0905555101` / `1111`, đại lý `0905555201` / `2222`, doanh nghiệp `0905555301` / `3333`.

Thông tin công ty trong thông báo xử lý dữ liệu và trong hồ sơ lô xuất đặt bằng biến môi trường
`SOVUON_COMPANY_NAME`, `SOVUON_COMPANY_ADDRESS`, `SOVUON_COMPANY_EMAIL`, `SOVUON_COMPANY_PHONE`,
`SOVUON_STORAGE_LOCATION`.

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

Khi nhận hàng, phiếu còn bị kiểm thêm: hộ đã đồng ý chia sẻ chưa (`NO_CONSENT`), hộ có yêu cầu hạn chế xử lý không
(`RESTRICTED`), thửa còn lỗi chặn không (`PLOT_NOT_READY`), đã ghi đợt hái của vụ đó chưa (`NO_HARVEST_RECORD`), và
tổng đã bán trong vụ có vượt diện tích nhân năng suất hợp lý không (`OVER_YIELD`, mặc định 4.000 kg nhân mỗi ha,
đặt bằng `SOVUON_YIELD_KG_HA`). Phiếu có lỗi chặn vẫn nhận được, nhưng vào dòng thường, không vào lô EU.

## Chế biến và xuất hàng

Lô nguyên liệu → mẻ chế biến → lô xuất. EUDR không chấp nhận cân bằng khối lượng, nên app giữ tách dòng:

| Quy tắc | Mức |
| --- | --- |
| Mẻ chỉ nhận lô nguyên liệu đạt đủ 7 nhóm; mỗi lô vào một mẻ | chặn |
| Cân vào nhà máy vượt tổng đã mua quá 0,5% (có hàng ngoài lẫn vào) | chặn |
| Hàng ra cộng phụ phẩm vượt hàng vào | chặn |
| Hao hụt trên 5% (`SOVUON_MIN_RECOVERY`, mặc định 0,95) | lưu ý |
| Lô xuất lấy từ một loại hàng ra nhiều hơn phần còn lại | chặn |
| Lô xuất khai mọi thửa của mọi lô nguyên liệu trong các mẻ nó lấy hàng | luôn |

7 nhóm được kiểm lại ở mức lô xuất: thời gian thu hoạch là khoảng từ ngày hái sớm nhất tới muộn nhất của các thửa,
định danh gồm công ty (bên cung cấp) và nhà nhập khẩu (bên nhận: tên, địa chỉ, email, quốc gia). Hồ sơ thông tin
thẩm định (`GET /api/shipments/{id}/dossier`) gom các mục nhà nhập khẩu cần để nộp tờ khai, kèm mã SHA-256 của gói
tọa độ đã gửi. Khi nhà nhập khẩu gửi lại số tham chiếu và số xác minh của tờ khai, nhập vào lô xuất. Đánh dấu đã xuất
thì hồ sơ được giữ đến ngày xuất cộng 5 năm. Lý do thiết kế: [ADR 0003](docs/adr/0003-che-bien-tach-dong.md).

## 7 nhóm thông tin EUDR nằm ở đâu

| Nhóm | Lấy từ | Kiểm ở |
| --- | --- | --- |
| Không phá rừng, sản xuất hợp pháp | kết quả chồng thửa lên lớp rừng (lưu tên lớp và ngày kiểm); loại và số giấy tờ đất | `geo.check_plot`, `eudr.lot_check` |
| Mô tả sản phẩm | mã HS và mô tả của lô xuất (mặc định 0901 11, Robusta nhân xanh) | `shipments` |
| Khối lượng | kg trên phiếu thu mua; cân vào và hàng ra của mẻ; kg phân bổ vào lô xuất | `receipts`, `batches`, `shipment_items` |
| Quốc gia | tọa độ trong lãnh thổ Việt Nam; `ProducerCountry: "VN"` | `OUTSIDE_VN` |
| Tọa độ thửa | điểm hoặc đa giác, sai số GPS, nguồn (GPS, chép tay, đại lý nhập thay) | `plots` |
| Thời gian thu hoạch | đợt hái gắn với thửa và vụ; khoảng ngày ở mức lô xuất | `harvests`, `shipping.harvest_period` |
| Định danh, đồng ý | hộ, đại lý, công ty, nhà nhập khẩu; đồng ý có mã thông báo | `households`, `consents`, `shipments` |

Chi tiết: [docs/eudr-mapping.md](docs/eudr-mapping.md).

## Gói GeoJSON

Theo mô tả GeoJSON của hệ thống EUDR: WGS 84, thứ tự `[kinh độ, vĩ độ]`, tối đa 6 chữ số thập phân; chỉ
`Point` và `Polygon`; đa giác khép kín, ít nhất 4 vị trí, không lỗ, không tự cắt; thuộc tính `ProducerCountry`
(mã ISO 2 ký tự), `ProductionPlace` (xã, tỉnh) và `Area` (số, đơn vị ha, cho điểm). Gói **không có tên nông hộ**.
Gói chỉ xuất theo lô xuất (`POST /api/shipments/{id}/geojson`), khi lô xuất đạt đủ 7 nhóm; mỗi lần gửi được ghi
vào sổ chuyển dữ liệu ra nước ngoài và vào nhật ký của từng hộ có thửa trong gói.

## Dữ liệu cá nhân

Đối chiếu đầy đủ với Luật 91/2025 và Nghị định 356/2025: [docs/phap-ly-du-lieu.md](docs/phap-ly-du-lieu.md).
Tóm tắt những gì app làm:

- **Thông báo và đồng ý.** Thông báo 9 mục, đọc được trước khi đăng nhập, nói rõ tọa độ thửa được gửi cho nhà nhập
  khẩu ở EU và rằng vị trí lấy qua định vị là dữ liệu nhạy cảm. Đồng ý bằng nút riêng, không chọn sẵn; bản ghi lưu
  phiên bản và mã SHA-256 của văn bản. Đại lý ghi thay phải nhập số phiếu giấy hộ đã ký.
- **Quyền của hộ.** Tải toàn bộ dữ liệu; yêu cầu sửa, hạn chế, phản đối, xóa; rút đồng ý có hiệu lực ngay. Doanh
  nghiệp thấy hạn trả lời (2 ngày làm việc) và hạn xong (10, 15 hoặc 20 ngày) của từng yêu cầu.
- **Xóa và lưu trữ.** Chưa vào lô EU thì xóa ngay (tên, điện thoại, giấy tờ đất, tọa độ). Đã vào lô EU thì chỉ lưu,
  tự xóa khi hết 5 năm sau ngày xuất: chạy `python -m sovuon.privacy --purge` hằng ngày.
- **Phân quyền và bảo mật.** Đại lý chỉ thấy hộ mình đăng ký. Token lưu dạng băm, phiên hết hạn sau 30 ngày, khóa
  15 phút sau 5 lần sai PIN. Đăng xuất xóa dữ liệu đã lưu trên điện thoại; bản ghi chờ gửi chỉ gửi dưới tài khoản
  của người tạo.
- **Sổ chuyển ra nước ngoài.** Mỗi lần gửi gói tọa độ ghi bên nhận, quốc gia, mục đích, loại dữ liệu, cơ sở pháp
  lý, số hộ, số thửa và mã SHA-256. Trang Dữ liệu nhắc hạn nộp hồ sơ đánh giá tác động (60 ngày từ lần gửi đầu) và
  đếm số chủ thể so với ngưỡng 100.000. `python -m sovuon.privacy` in sổ xử lý dữ liệu dạng JSON.

Việc doanh nghiệp vẫn phải tự làm (hồ sơ đánh giá tác động, thỏa thuận với nhà nhập khẩu và đại lý, nhân sự bảo vệ
dữ liệu, quy trình sự cố 72 giờ, đặt máy chủ trong nước) được liệt kê trong tài liệu đối chiếu.

## Offline

Trang ứng dụng được service worker giữ lại nên mở được khi mất sóng. Dữ liệu đã xem được lưu trên máy để đọc lại.
Thửa, đợt hái, phiếu, đồng ý, yêu cầu và phiếu nhận hàng ghi lúc mất sóng nằm trong hàng chờ trên máy và được gửi
khi có sóng. Mỗi bản ghi mang một `client_id` tạo trên điện thoại, nên gửi lại bao nhiêu lần cũng không sinh bản
trùng. Riêng phiếu bán cần có sóng để lấy mã.

## Lớp rừng

`SOVUON_FOREST_LAYER` trỏ tới một file GeoJSON gồm các đa giác mất rừng sau 31/12/2020. File đi kèm chỉ là mẫu.
Khi dùng thật, thay bằng lớp từ cơ sở dữ liệu rừng quốc gia phục vụ EUDR khi được cung cấp, hoặc từ nguồn công khai
như Global Forest Watch, rồi gọi `POST /api/plots/{id}/recheck` cho các thửa cũ. Mỗi thửa lưu tên lớp đã dùng để kiểm.

## Kiểm thử

```bash
ruff check src tests && pytest                      # 50 test: hình học, quyền, chế biến, xuất hàng, dữ liệu cá nhân
pip install playwright && playwright install chromium
python tests/e2e/run_e2e.py                          # chạy app thật trong Chromium, cả ba vai
```

## Giới hạn của bản này

- Đăng nhập bằng số điện thoại và mã PIN; chưa có OTP.
- SQLite trên một máy chủ; đủ cho một HTX hoặc một vùng thu mua. Lên PostgreSQL và PostGIS khi nhiều vùng cùng ghi.
- Chưa sửa hoặc xóa thửa trong app; đo lại thì tạo thửa mới. Yêu cầu sửa dữ liệu được ghi và theo dõi hạn, việc sửa
  làm bằng tay.
- Hạn trả lời tính theo ngày làm việc nhưng chưa trừ ngày lễ.
- Chưa theo dõi tồn kho phụ phẩm, chưa nhập số liệu chất lượng (độ ẩm, tạp chất) theo mẻ.
- Quét QR bằng camera chỉ chạy ở trình duyệt có `BarcodeDetector` (Chrome trên Android); nơi khác nhập mã tay.
- Không có ảnh nền bản đồ khi offline; app vẽ hình dạng thửa theo tọa độ.

Quyết định kiến trúc: [ADR 0001](docs/adr/0001-pwa-fastapi-sqlite.md), [ADR 0002](docs/adr/0002-du-lieu-toi-thieu.md),
[ADR 0003](docs/adr/0003-che-bien-tach-dong.md).
