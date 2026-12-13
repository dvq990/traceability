# Đối chiếu với pháp luật về dữ liệu

Đối chiếu ngày 13/12/2026, áp cho bản 0.2. Đây là đối chiếu kỹ thuật để thiết kế phần mềm, không thay ý kiến
pháp chế. Những chỗ chưa chắc được ghi ở mục cuối.

## Văn bản áp dụng

| Văn bản | Hiệu lực | Dùng cho |
| --- | --- | --- |
| Luật Bảo vệ dữ liệu cá nhân số 91/2025/QH15 | 01/01/2026 | đồng ý, quyền chủ thể, xóa, chuyển ra nước ngoài, dữ liệu vị trí |
| Nghị định 356/2025/NĐ-CP hướng dẫn Luật 91 (thay Nghị định 13/2023) | 01/01/2026 | danh mục dữ liệu nhạy cảm, cách lấy đồng ý, thời hạn, hồ sơ đánh giá tác động, miễn trừ, thông báo vi phạm |
| Luật Dữ liệu số 60/2024/QH15 và Quyết định 20/2025/QĐ-TTg (danh mục dữ liệu quan trọng, cốt lõi) | 01/07/2025 | dữ liệu đất đai của nhà nước |
| Quy định (EU) 2023/1115 (EUDR), Điều 9 và hỏi đáp của Ủy ban châu Âu | 30/12/2026 với doanh nghiệp lớn, vừa | thông tin phải thu, lưu 5 năm |

## Bảng đối chiếu

| # | Yêu cầu | Căn cứ | Bản 0.1 | Bản 0.2 |
| --- | --- | --- | --- | --- |
| 1 | Đồng ý chỉ có hiệu lực khi tự nguyện và biết rõ loại dữ liệu, mục đích, bên xử lý, quyền và nghĩa vụ | Điều 9 Luật 91 | Một ô tích với một câu; không nói tọa độ đi ra nước ngoài, không nói thời hạn lưu, không nêu quyền | Thông báo 9 mục: ai giữ, dữ liệu nào, vị trí, mục đích, ai nhận (kể cả nhà nhập khẩu EU và Hệ thống EUDR), lưu bao lâu, quyền và thời hạn, nếu không đồng ý, bảo mật. Đọc được cả trước khi đăng nhập (`GET /api/privacy/notice`) |
| 2 | Kiểm chứng được người đồng ý, thời điểm, nội dung; bên kiểm soát lưu và tự chứng minh | Điều 6 khoản 1, 2 NĐ 356 | Chỉ lưu chuỗi phiên bản | Lưu phiên bản, mã SHA-256 của đúng văn bản, cách lấy (ứng dụng, phiếu giấy, cuộc gọi ghi âm), số phiếu, người ghi, thời điểm. Server từ chối nếu mã không khớp bản hiện hành |
| 3 | Không đặt sẵn mặc định đồng ý, không chỉ dẫn gây nhầm | Điều 6 khoản 3 NĐ 356 | Ô tích | Hai nút riêng “Tôi đồng ý” và “Không đồng ý / Rút lại”, không nút nào chọn sẵn |
| 4 | Vị trí xác định qua dịch vụ định vị là dữ liệu nhạy cảm; phải báo cho chủ thể biết khi xin đồng ý | Điều 4 khoản 1 điểm h, Điều 6 khoản 4 NĐ 356; Điều 31 Luật 91 | Không nói | Mục “Về vị trí” trong thông báo. GPS chỉ bật khi người dùng bấm đo ở vườn; chỉ lưu vị trí thửa, không lưu đường đi, không chạy nền |
| 5 | Quyền được biết, xem, sửa, rút đồng ý, hạn chế, phản đối, xóa | Điều 4 Luật 91 | Chỉ rút đồng ý | Tải toàn bộ dữ liệu của hộ (JSON); gửi yêu cầu sửa, hạn chế, phản đối, xóa ngay trong ứng dụng; doanh nghiệp xử lý ở trang Dữ liệu |
| 6 | Phản hồi trong 2 ngày làm việc; xem, sửa xong trong 10 ngày; rút đồng ý, hạn chế, phản đối 15 ngày; xóa 20 ngày; gia hạn một lần | Điều 5 NĐ 356 | Không có | Mỗi yêu cầu có hạn trả lời và hạn xong tính tự động; trang Dữ liệu đánh dấu trễ, quá hạn. Rút đồng ý có hiệu lực ngay |
| 7 | Xóa, hủy, khử nhận dạng; không xóa khi thuộc các trường hợp của Điều 19 | Điều 14 Luật 91 | Không có | Chưa vào lô EU: xóa tên, điện thoại, giấy tờ đất, tọa độ ngay. Đã vào lô EU: hạn chế ngay (chỉ lưu), tự xóa khi hết 5 năm sau ngày xuất (`python -m sovuon.privacy --purge`). SQLite bật `secure_delete` |
| 8 | Chỉ thu dữ liệu cần thiết, đúng mục đích | Điều 3 Luật 91 | Không thu căn cước | Giữ nguyên. Gói gửi EU không có tên, điện thoại, giấy tờ đất |
| 9 | Chuyển dữ liệu ra nước ngoài: lập hồ sơ đánh giá tác động, nộp trong 60 ngày từ khi bắt đầu chuyển, cập nhật 6 tháng một lần | Điều 20 Luật 91; Điều 17, 18, 20 NĐ 356 | Tải GeoJSON theo lô, không ghi ai nhận | Gói tọa độ chỉ xuất theo lô xuất có tên, địa chỉ, email, quốc gia nhà nhập khẩu. Mỗi lần gửi ghi vào sổ: bên nhận, quốc gia, mục đích, loại dữ liệu, cơ sở pháp lý, số hộ, số thửa, SHA-256 của file. Trang Dữ liệu nhắc hạn nộp hồ sơ |
| 10 | Chia sẻ nội bộ trong phạm vi cần thiết, có biện pháp bảo mật | NĐ 356 | Đại lý xem được mọi hộ | Đại lý chỉ xem, ghi hộ do mình đăng ký. Mở phiếu bằng mã khi nhận hàng vẫn được, và được ghi nhật ký cho hộ xem |
| 11 | Biện pháp bảo vệ kỹ thuật | Luật 91 | Phiên không hết hạn, lưu token thô; đăng xuất còn dữ liệu trên máy; hàng chờ offline có thể bị gửi dưới tài khoản người đăng nhập sau | Lưu SHA-256 của token, phiên hết hạn 30 ngày, đăng xuất hủy phiên; khóa 15 phút sau 5 lần sai PIN; đăng xuất xóa dữ liệu đã lưu trên máy; mỗi bản ghi chờ gắn với người tạo, chỉ gửi khi đúng người đó đăng nhập |
| 12 | Lộ dữ liệu vị trí: báo chủ thể trong 72 giờ; báo cơ quan chuyên trách; lưu hồ sơ ít nhất 5 năm | Điều 28, 29 NĐ 356 | Không có | Ứng dụng có danh sách hộ, số điện thoại và nhật ký truy cập để xác định ai bị ảnh hưởng. Quy trình là việc của doanh nghiệp (mục dưới) |
| 13 | Miễn trừ cho doanh nghiệp nhỏ, khởi nghiệp, siêu nhỏ không áp dụng khi trực tiếp xử lý dữ liệu nhạy cảm hoặc từ 100.000 chủ thể | Điều 41 NĐ 356 | Không có | Trang Dữ liệu đếm số hộ, so với ngưỡng 100.000. Vì vị trí thửa lấy bằng định vị là dữ liệu nhạy cảm, nhiều khả năng doanh nghiệp không được miễn |
| 14 | Dữ liệu đất đai do cơ quan nhà nước thu thập, quản lý mà chưa công bố là dữ liệu quan trọng | Quyết định 20/2025/QĐ-TTg | Không nói | Tọa độ do hộ tự đo tại vườn. Không chép tọa độ từ cơ sở dữ liệu đất đai của nhà nước vào ứng dụng khi chưa được phép |
| 15 | EUDR: lưu thông tin 5 năm; nông hộ không phải bên cung cấp trực tiếp thì chỉ cần tọa độ thửa, không cần thông tin cá nhân | EUDR Điều 9; hỏi đáp 1.10, 1.23 | Gói không có tên | Giữ nguyên; lô xuất ghi ngày giữ hồ sơ đến (ngày xuất + 5 năm) |

## Việc doanh nghiệp phải làm ngoài phần mềm

1. **Hồ sơ đánh giá tác động xử lý dữ liệu cá nhân** (Điều 21 Luật 91, mẫu theo NĐ 356), gửi Cục An ninh mạng và
   phòng, chống tội phạm sử dụng công nghệ cao (A05) qua Cổng dịch vụ công Bộ Công an.
2. **Hồ sơ đánh giá tác động chuyển dữ liệu ra nước ngoài**, trong 60 ngày từ lần gửi gói tọa độ đầu tiên; cập
   nhật 6 tháng một lần khi có mục đích hoặc bên nhận mới. Sổ chuyển dữ liệu ở trang Dữ liệu là đầu vào.
3. **Thỏa thuận bằng văn bản** với từng nhà nhập khẩu về dữ liệu họ nhận, và với từng đại lý, HTX (bên xử lý
   thay mặt doanh nghiệp).
4. **Nhân sự hoặc bộ phận bảo vệ dữ liệu cá nhân** đủ điều kiện theo NĐ 356.
5. **Quy trình sự cố**: phát hiện, khoanh vùng, báo A05 theo mẫu của NĐ 356; nếu lộ vị trí thửa, báo từng hộ trong
   72 giờ (danh sách và số điện thoại lấy từ ứng dụng); lưu hồ sơ ít nhất 5 năm.
6. **Phiếu đồng ý giấy** cho hộ không dùng điện thoại: in thông báo, đọc cho hộ nghe, hộ ký, đánh số phiếu, đại
   lý nhập số phiếu vào ứng dụng. Lưu phiếu gốc.
7. **Đặt máy chủ tại Việt Nam.** Dùng máy chủ hoặc dịch vụ đám mây ở nước ngoài là thêm một lần chuyển dữ liệu ra
   nước ngoài, phải đưa vào hồ sơ.
8. **Chạy dọn dữ liệu hết hạn hằng ngày**: `python -m sovuon.privacy --purge`.
9. **Ngày lễ**: hạn trả lời tính theo ngày làm việc nhưng phần mềm chỉ bỏ thứ Bảy, Chủ nhật; kỳ nghỉ Tết, 30/4,
   2/9 phải tính tay.

## Chỗ chưa chắc, cần pháp chế xác nhận

- **Tọa độ thửa không kèm tên có phải dữ liệu cá nhân không.** Luật định nghĩa dữ liệu cá nhân gồm cả thông tin
  “giúp xác định một con người cụ thể”. Tọa độ một thửa nhỏ đối chiếu được ra chủ đất, nên ứng dụng coi gói GeoJSON
  là dữ liệu cá nhân.
- **Miễn hồ sơ chuyển ra nước ngoài.** Điểm đ khoản 3 Điều 17 NĐ 356 miễn khi cung cấp dữ liệu để ký hợp đồng,
  vận chuyển, hậu cần. Gói tọa độ phục vụ việc thẩm định của người mua, không phải ký hợp đồng hay vận chuyển, nên
  ứng dụng coi là phải lập hồ sơ.
- **Cơ sở pháp lý.** Ứng dụng dựa trên sự đồng ý (Điều 9). Việc giữ dữ liệu đến hết 5 năm sau khi hộ yêu cầu xóa
  dựa trên khoản 2 Điều 14 và Điều 19 (thực hiện thỏa thuận theo quy định của pháp luật); EUDR là luật của EU, không
  phải luật Việt Nam, nên lập luận này cần pháp chế xem lại.
- **Mức phạt** theo Nghị định xử phạt về bảo vệ dữ liệu cá nhân năm 2026 chưa đối chiếu ở đây.

## Nguồn

- Luật 91/2025/QH15: <https://thuvienphapluat.vn/van-ban/Cong-nghe-thong-tin/Luat-Bao-ve-du-lieu-ca-nhan-2025-91-2025-QH15-625628.aspx>
- Nghị định 356/2025/NĐ-CP (bản trên Cơ sở dữ liệu quốc gia về văn bản pháp luật): <https://vbpl.moj.gov.vn/TW/Lists/vbpq/Attachments/187276/ND.356.2025.doc>
- EY, tóm tắt Nghị định 356: <https://www.ey.com/vi_vn/technical/tax/tax-and-law-updates/nghi-dinh-so-356-2025-nd-cp-quy-dinh-chi-tiet-mot-so-dieu-va-bien-phap-thi-hanh-luat-bao-ve-du-lieu-ca-nhan>
- PwC Việt Nam, quy định mới về bảo vệ dữ liệu cá nhân (01/2026): <https://www.pwc.com/vn/vn/publications/2026/20260128-new-rules-personal-data-protection.pdf>
- Quyết định 20/2025/QĐ-TTg: <https://lsvn.vn/ban-hanh-danh-muc-du-lieu-quan-trong-du-lieu-cot-loi-a159962.html>
- Hỏi đáp EUDR của Ủy ban châu Âu, lần 5 (08/2026): <https://transition-pathways.europa.eu/system/files/media/document/2026-08/FAQ-UPDATE-5th-Iteration-EN.pdf>
