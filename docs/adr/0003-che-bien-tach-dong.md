# ADR 0003: Chế biến và xuất hàng theo tách dòng, không cân bằng khối lượng

Trạng thái: chấp nhận cho bản 0.2

## Bối cảnh

Doanh nghiệp mua nhân xô từ đại lý, sàng, phân loại thành hàng xuất (R1 S18, R1 S16, R2…) và phụ phẩm, rồi đóng
container theo hợp đồng. EUDR không chấp nhận cân bằng khối lượng: không được trộn hàng có hồ sơ với hàng không rõ
nguồn rồi khai theo tỷ lệ. Một lô xuất phải khai mọi thửa có thể đã góp cà phê vào nó.

## Quyết định

- Ba bậc: **lô nguyên liệu** (phiếu nhận hàng dòng EU) → **mẻ chế biến** → **lô xuất**.
- Mẻ chỉ nhận lô nguyên liệu đạt đủ 7 nhóm; mỗi lô nguyên liệu vào đúng một mẻ.
- Cân vào nhà máy không được vượt tổng đã mua quá 0,5% (sai số cân). Vượt là có hàng ngoài lẫn vào: chặn.
- Hàng ra cộng phụ phẩm không được vượt hàng vào: chặn. Hao hụt trên 5% (đặt bằng `SOVUON_MIN_RECOVERY`): cảnh báo,
  không chặn, vì độ ẩm thật sự khác nhau giữa các vụ.
- Lô xuất lấy hàng từ một hoặc nhiều mẻ; tổng đã phân bổ từ một loại hàng ra không vượt khối lượng của nó.
- Lô xuất khai mọi thửa của mọi lô nguyên liệu trong các mẻ nó lấy hàng. Một mẻ chia cho hai lô xuất thì cả hai
  cùng khai đủ thửa của mẻ đó.
- 7 nhóm được kiểm lại ở mức lô xuất, lúc gửi gói tọa độ: hộ rút đồng ý hoặc yêu cầu hạn chế sau khi đã vào mẻ thì
  lô xuất chưa gửi bị chặn.
- Gói tọa độ chỉ xuất theo lô xuất, có tên nhà nhập khẩu, và mỗi lần gửi được ghi vào sổ chuyển dữ liệu ra nước
  ngoài (ADR 0002).

## Cái giá

- Khai thừa thửa khi một mẻ chia cho nhiều lô xuất. Hỏi đáp của Ủy ban châu Âu có mục riêng về khi nào được khai
  nhiều thửa hơn số thửa thực góp hàng (mục 1.18); nhà nhập khẩu cần đọc và đồng ý cách khai này trong hợp đồng.
- Hộ rút đồng ý khi hàng đã vào mẻ làm kẹt cả lô xuất chưa gửi. Đó là hệ quả đúng của luật; doanh nghiệp nên gửi
  gói tọa độ sớm sau khi chốt lô.
- Chưa theo dõi tồn kho phụ phẩm, chưa có nhiều lần cân trong một mẻ.
