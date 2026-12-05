# Báo cáo tiến trình đánh giá và cải tiến `planner_contest`

## 26/11/2026 · Kết quả trực tuyến Mock Contest 14 của DAU 2

Cập nhật lúc 17:45 giờ Việt Nam. Tổng **5.477 Q** qua 8 trận, tăng **109 Q** so với 5.368 Q ở lượt 24/11. Đội giữ L và D tối đa trên cả 8 map. Trong 74 ngày, **32 ngày tăng, 42 ngày bằng và 0 ngày giảm** so với đúng ngày ở mốc đó.

Bot nộp bài trực tiếp qua API của web bằng tài khoản đội 78. Mỗi dòng lấy từ một trận nộp đủ ngày. Số phần từng ngày khớp khung cuối replay và cộng lại đúng tổng Q máy chủ. Bấm tên map để mở kết quả trận. [Trang Mock Contest 14](https://hexudon.hairbui76.id.vn/tournament/1/round/1/match/14/questions)

| Map | L/D | Hạng | Q 24/11 | Q mới | Tăng | Q từ ngày 1 đến ngày cuối |
|---|---:|---:|---:|---:|---:|---|
| [Q01](replays/contest-m14-Q01-t78-20261126-172555-summary.json) | 20/200 | 1/59 | 721 | **724** | +3 | 91, 57, 70, 54, 54, 33, 90, 96, 91, 88 |
| [Q02](replays/contest-m14-Q02-t78-20261126-100540-summary.json) | 20/200 | 1/58 | 710 | **732** | +22 | 74, 82, 57, 88, 90, 87, 52, 79, 35, 88 |
| [Q03](replays/contest-m14-Q03-t78-20261126-172555-summary.json) | 20/200 | 1/59 | 820 | **841** | +21 | 66, 73, 98, 119, 42, 97, 115, 72, 105, 54 |
| [Q04](replays/contest-m14-Q04-t78-20261126-094523-summary.json) | 20/200 | 1/59 | 708 | **714** | +6 | 55, 63, 90, 76, 58, 90, 69, 58, 86, 69 |
| [Q05](replays/contest-m14-Q05-t78-20261126-095728-summary.json) | 15/150 | 1/59 | 928 | **956** | +28 | 97, 49, 120, 57, 80, 116, 120, 110, 91, 116 |
| [Q06](replays/contest-m14-Q06-t78-20261126-173248-summary.json) | 15/150 | 1/59 | 871 | **877** | +6 | 55, 107, 56, 133, 68, 55, 127, 82, 128, 66 |
| [Q11](replays/contest-m14-Q11-t78-20261126-100027-summary.json) | 16/112 | 1/59 | 323 | **325** | +2 | 52, 50, 53, 34, 48, 34, 54 |
| [Q18](replays/contest-m14-Q18-t78-20261126-173404-summary.json) | 16/112 | 1/59 | 287 | **308** | +21 | 24, 48, 60, 59, 58, 29, 30 |

**16/74 ngày đã chứng minh đạt trần Q từ trạng thái buổi sáng trong replay.** Cận trên tính theo tồn kho, vị trí xuất phát và thời gian di chuyển. Bộ giải cho phép xe có đủ xăng. Khi điểm thực tế bằng cận, mọi tuyến xuất phát với cùng vai trò và trạng thái đó đều thu được tối đa chừng ấy. Các ô còn khoảng cách có thể do tuyến còn cải thiện được hoặc do cận còn rộng. Việc đổi ô đỗ tối hôm trước có thể thay đổi trần hôm sau. [Q và cận trên từng ngày](artifacts/online-bounds-20261126.json)

| Map | Ngày đã xác nhận đạt trần | Cận trên từ ngày 1 đến ngày cuối |
|---|---|---|
| Q01 | 1, 8 | 91, 61, 73, 59, 58, 37, 91, 96, 92, 89 |
| Q02 | 5 | 78, 86, 62, 90, 90, 93, 60, 84, 41, 89 |
| Q03 | Chưa chứng minh | 71, 82, 104, 120, 51, 104, 116, 78, 108, 60 |
| Q04 | 3, 6 | 63, 69, 90, 78, 65, 90, 76, 63, 87, 72 |
| Q05 | 1, 3, 7, 9, 10 | 97, 53, 120, 62, 83, 117, 120, 112, 91, 116 |
| Q06 | 7 | 63, 110, 65, 134, 77, 56, 127, 94, 130, 71 |
| Q11 | 1, 2, 5, 7 | 52, 50, 54, 37, 48, 38, 54 |
| Q18 | 3 | 29, 50, 60, 60, 60, 31, 32 |

### So với các lượt bổ sung đêm 25–26/11

- Q02 có ngày 3 còn 57/59 Q, ngày 6 còn 87/88 Q, ngày 7 còn 52/53 Q. [Lượt đối chiếu](replays/contest-ca4f5676-t78-20261126-000415-summary.json)
- Q05 có ngày 6 còn 116/118 Q. [Lượt đối chiếu](replays/contest-2dd1ab59-t78-20261125-002628-summary.json)

### Thay đổi chiến thuật và vận hành

- Planner ưu tiên giữ số loại của từng ngày rồi mới tăng Q. Bộ tìm tuyến tính số phần còn lại sau khi các patrol khác đi qua quán, giữ các loại udon chỉ một xe có thể lấy, rồi thử thay thứ tự ghé và đổi ô đỗ. Mô phỏng kiểm đủ xăng và tất cả các ngày còn lại trước khi lưu tuyến. [Bộ tìm tuyến](hexudon/offline/route_target.py)
- Q05 cho thấy tác động của ô đỗ. Với bộ tuyến 956 Q, bốn patrol sáng ngày 6 có cận lần lượt 29, 30, 29 và 29 phần. Để vượt 117 phải đổi trạng thái xuất phát. Tuyến mới cho thêm một patrol đỗ ở ô 308 cuối ngày 5 để hai patrol cùng lấy 30 phần ngày 6.
- Lượt vào giữa trận từng chỉ nộp được 4/10 ngày Q05, 2/10 ngày Q06 và 2/7 ngày Q11. Bộ chạy nay chờ cửa sổ chọn xe, kiểm đúng trận và đội, đối chiếu số ngày nộp, tổng điểm và replay trước khi đưa vào bảng. [Chạy online](scratch/test_online_match14.py) · [Đối chiếu replay](scratch/report_online_match14.py)

## 26/11/2026 · Đối chiếu lỗi chạy web bằng lệnh `--game`

Bộ hồi quy chạy 389 test, 388 đạt và 1 bỏ qua. Nhóm 24 test riêng cho luồng web, kế hoạch tham chiếu và lookahead cũng đạt sau lần chỉnh log cuối.

Các lượt Q01, Q02 và Q11 cuối ngày 25 và đầu ngày 26 đều nộp đủ số ngày. Simulator khớp replay server và không có bài nào bị từ chối. Lệnh đã chạy thiếu `--reference-dir` nên phiên bản lúc đó tìm kiếm lại toàn bộ tuyến. Q01 gặp thêm một lần đọc `/state` quá hạn, sau đó nộp thành công cả ngày 9 và ngày 10. Riêng Q02 chọn tanker ở xe số 0 trong khi kế hoạch đã kiểm dùng xe số 1 (đánh số từ 0).

| Map | Q thực tế trong log | Q khi kiểm lại bộ mặc định mới bằng giao thông của lượt đó | L/D |
|---|---:|---:|---:|
| Q01 | 701 | 722 | 20/200 |
| Q02 | 715 | 724 | 20/200 |
| Q05 | 937 | 956 | 15/150 |
| Q11 | 323 | 325 | 16/112 |

Lệnh cũ nay tự chọn kế hoạch theo ID câu ở chế độ test với planner contest. Bot kiểm lại cấu hình, chọn role và dùng simulator kiểm từng bài trên trạng thái thật. Đã thử đủ 74 ngày bằng vai trò của bộ mặc định và giao thông ghi nhận. Một test riêng chạy từ `web --game` qua chọn xe, nộp bài và lấy kết quả Q01 trên server giả của project: đủ 10 bài, replay khớp, Q = 722. Lỗi hiển thị tên xe tiếp và thông báo timeout cũng đã được sửa. Lookahead truyền hạn chót vào bộ tìm kiếm ngày kế tiếp. [Bộ kế hoạch mặc định](data/mock_references) · [Test luồng web](tests/test_web_runner.py)

Q05 dùng tanker số 1, phối hợp các tuyến patrol đã ghi trên cùng map quanh lịch xuất phát từ lượt 22/11. Q từng ngày là 97, 49, 120, 57, 80, 116, 120, 110, 91, 116. Cả 8 map giữ mức Q từng ngày của bộ ngày 24/11 trong bảng bên dưới. So riêng với log mới người dùng gửi, Q05 ngày 6 còn thấp hơn 2 phần (116 so với 118). Q02 ngày 3, 6 và 7 lần lượt thấp hơn 2, 3 và 1 phần. Các con số mới là kết quả mô phỏng khi bắt đầu từ bước chọn vai trò. Chưa có lượt nộp trực tuyến mới để xác nhận.

## Kết quả tối ưu Q theo từng ngày của Mock Contest 14

**25/11/2026.** Dùng tám lượt DAU 2 bắt đầu tối 24/11 làm mốc, tái tạo các bài server đã nhận và chọn tuyến theo từng ngày. Trên cùng trạng thái giao thông đã ghi, tổng **Q tăng từ 5.368 lên 5.423 (+55)**. Cả **8/8 map** tăng tổng Q. Trong **74 ngày**, có **20 ngày tăng, 54 ngày hòa, 0 ngày giảm**. Từng ngày giữ toàn bộ tập loại udon đã thu ở lượt gốc. Các số mới là kết quả chạy offline từ những replay này.

Mỗi ô ghi Q mới của một ngày. Phần trong ngoặc là số phần tăng so với đúng ngày đó của lượt gốc.

| Map | L/D giữ được | Q gốc → mới | Ngày 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Q01 | 20/200 | 721 → **722** | 91 | 57 | 69 | 53 (+1) | 54 | 33 | 90 | 96 | 91 | 88 |
| Q02 | 20/200 | 710 → **724** | 74 | 81 (+1) | 57 | 86 (+2) | 88 (+4) | 85 (+2) | 52 | 79 | 35 | 87 (+5) |
| Q03 | 20/200 | 820 → **834** | 66 | 73 (+3) | 94 | 118 | 41 | 97 (+1) | 115 | 71 (+3) | 105 (+3) | 54 (+4) |
| Q04 | 20/200 | 708 → **714** | 55 | 63 | 90 | 76 | 58 | 90 | 69 | 58 | 86 | 69 (+6) |
| Q05 | 15/150 | 928 → **930** | 97 | 46 | 120 | 52 | 77 | 111 (+1) | 120 | 110 | 85 | 112 (+1) |
| Q06 | 15/150 | 871 → **872** | 55 | 107 | 56 | 132 | 68 | 55 | 127 | 79 | 127 | 66 (+1) |
| Q11 | 16/112 | 323 → **325** | 52 (+1) | 50 | 53 | 34 | 48 | 34 | 54 (+1) | — | — | — |
| Q18 | 16/112 | 287 → **302** | 24 | 48 | 60 | 58 (+1) | 54 (+13) | 28 | 30 (+1) | — | — | — |

**Thay đổi đã triển khai.** Bộ tìm kiếm giữ phần đầu tuyến, thử nhiều phần đuôi từ thời điểm xe đã thu udon hoặc vừa được tanker nạp xăng, rồi kiểm lại toàn đội bằng `strict_fuel=True`. Khi tối ưu replay, nếu patrol đổi vị trí cuối ngày, bộ giải thử nối lại tuyến ngày sau và giữ mức Q từng ngày. Hai ngày cuối còn được tối ưu cùng nhau. Trên ngày cuối dư kho, có thể ghép tuyến của nhiều patrol để một xe đảm nhận loại mà xe khác bỏ lại. Bước tìm phần đuôi và ghép tuyến ngày cuối cũng được gọi trong planner thông thường khi còn ngân sách. [Thuật toán phần đuôi](hexudon/planner_contest/detours.py) · [Bộ tối ưu theo replay](hexudon/offline/replay_q.py)

**Cách kiểm.** Dùng bài được chấp nhận cuối cùng của mỗi ngày, đối chiếu tổng L/D/Q gốc với summary chính thức, rồi mô phỏng tuần tự từ ngày đầu với vị trí và xăng chuyển tiếp. Q06 thiếu file replay chi tiết của server nhưng log JSONL có đủ 10 trạng thái ngày và các bài được chấp nhận. Cả tám bộ kế hoạch đã chạy lại qua chọn vai trò và hàm nộp bài cục bộ của `MatchStrategist`. Phép đo dùng tình trạng đường đã ghi ở từng ngày. Nếu giao thông hoặc vị trí xuất phát thay đổi ở lượt web mới, điểm thực tế có thể khác.

Đã đối chiếu từng ô của bảng với tám file kế hoạch. Ở bảy map có replay chi tiết, Q gốc và số loại mỗi ngày khớp với frame cuối ngày của server. Ở Q06, mười mốc Q gốc dựng lại từ bài được chấp nhận cộng đúng 871 phần trong summary chính thức.

**Kiểm thử hồi quy ngày 25/11.** Lệnh `python -B -X utf8 -m unittest discover -s tests` hoàn tất với 388 test, 387 đạt và 1 bỏ qua. Ba test mới kiểm tra việc thu thêm phần trước hạn, chọn lại tuyến khi xăng thực tế thay đổi và phối hợp hai patrol để giữ loại hiếm. [Test tối ưu Q](tests/test_replay_q.py)

**Tái lập từ thư mục gốc bằng PowerShell**

```powershell
$logs = (Get-ChildItem replays -Filter 'contest-*-t78-20261124-*.jsonl' |
    Where-Object { $_.Name -match '223954|225320|230359|231416|232649|233618|234701|235844' }).FullName
python -m hexudon.offline.replay_q --out-dir artifacts/q-daily-20261124 $logs
```

Đã lưu tám file kế hoạch, mỗi file mang ID của câu. Có thể thêm `--reference-dir artifacts/q-daily-20261124` vào lệnh `web --planner contest` khi muốn dùng các bài này. Bot kiểm cấu hình map trước khi chọn vai trò và mô phỏng lại bài từ trạng thái thực của ngày trước khi nộp. Nếu bài không hợp lệ, hụt Q mục tiêu, mất loại hoặc không giữ được vị trí và mức xăng cần cho ngày tiếp theo, bot lập lại kế hoạch bằng chiến thuật contest. Mức tăng 55 phần ở trên thuộc chế độ dùng kế hoạch đã tối ưu từ replay. [Tám kế hoạch](artifacts/q-daily-20261124) · [Kiểm tra trước khi dùng](hexudon/planner_contest/strategy.py)

## Đánh giá trước khi tối ưu theo replay

**Cập nhật ngày 25/11/2026.** Đã rà soát mã đang có trong workspace, gồm các thay đổi cục bộ trên commit `16f49aa`, đối chiếu benchmark lưu trong repo và chạy kiểm tra offline. Mục tiêu là tăng Q cả trận trên những map đã giữ được L/D, đồng thời cải thiện độ phủ trên những map còn bỏ sót loại. L là số loại cả trận, D là tổng số loại đếm riêng từng ngày, Q là tổng số phần.

**Ưu tiên trước mắt:** kiểm chứng lại tác dụng của archive trên Q05 và thống nhất cách chọn nghiệm theo L/D/Q. Sau đó mới đáng dành thêm thời gian CPU cho dự báo ngày mai. Hai vấn đề này tác động trực tiếp đến việc thuật toán nào được chọn và cách ta biết lựa chọn đó có hiệu quả.

## 1. Chiến thuật hiện tại mạnh ở đâu?

| Thành phần | Cách chơi và lợi ích | Giới hạn quan sát được |
|---|---|---|
| Chọn vai trò đầu trận | Chọn một tanker, thử các vị trí xuất phát bằng mô phỏng trọn trận. Khi đủ giờ, vòng cuối so nhiều seed. | Khi chạy theo thời gian, mô phỏng chọn vai trò dùng tuyến khởi tạo từng ngày. Thứ hạng tanker có thể thay đổi khi chạy bộ tìm kiếm đầy đủ hoặc khi có giao thông từ đối thủ. |
| Dựng tuyến đầu ngày | Luôn thử phương án chèn quán ưu tiên độ phủ. Khi kho trung bình đủ lớn, thử thêm phương án cho xe đi theo một chu trình chung. Có bài hợp lệ để nộp sớm và làm mốc cho tìm kiếm. | Khi so hai phương án, `construct` xét số loại trong ngày trước. Một tuyến thu lại nhiều loại cũ có thể lấn tuyến lấy được loại mới cả trận. |
| Tìm kiếm ALNS | Liên tục bỏ rồi chèn lại một phần tuyến, thay điểm hẹn và điều chỉnh tần suất dùng từng phép biến đổi. Nghiệm giữ lại dựa trên kết quả thu thực tế sau giải mã. | Hai phép `zero_gain` và `chain_dup` hiện cùng chọn lượt ghé vào quán bị vượt kho, cùng rơi về xóa ngẫu nhiên nếu tập này rỗng. Chúng chiếm hai vị trí trong bộ chọn nhưng khám phá cùng kiểu thay đổi. |
| Cứu loại thiếu và thu thêm phần | Sau ALNS còn các bước chèn loại thiếu, tìm tuyến bằng beam trên map dư kho và tận dụng thời gian chờ cuối ngày. Việc giải mã toàn đội kiểm được kho, xăng và thời điểm gặp tanker. | Beam hiện chỉ chạy khi mọi quán đủ hàng cho tất cả patrol và ít nhất nửa số loại có nhiều quán. Một quán ít hàng cũng đủ để tắt nhánh này cho cả map. |
| Chọn vị trí cuối ngày | Strategist mặc định bật terminal archive, giữ tối đa tám phương án khác nhau về vị trí/xăng và có thể mô phỏng ngày sau. Điều này phù hợp vì xăng và vị trí được mang qua ngày. | Archive ghi nhận chữ ký đã thấy ngay cả khi phương án bị đẩy khỏi danh sách. Tuyến xuất hiện sau với cùng vị trí/xăng có thể thu nhiều hơn hoặc gây ít tắc hơn nhưng mất cơ hội vào lại. Lookahead chỉ xét tối đa ba phương án ngoài bài hiện giữ. |

Luồng dùng khi thi đi qua `MatchStrategist.plan_day` và `engine.plan_day`. Cờ thử nghiệm `enable_lookahead` và cờ `enable_terminal_archive` là hai cờ riêng. [Chọn vai trò](hexudon/planner_contest/roles.py) · [Dựng tuyến](hexudon/planner_contest/construct.py) · [ALNS](hexudon/planner_contest/alns.py) · [Beam](hexudon/planner_contest/dense_search.py) · [Điều phối](hexudon/planner_contest/engine.py) · [Nhìn trước](hexudon/planner_contest/lookahead.py)

## 2. Bằng chứng đã kiểm tra

| Phép đo | Kết quả | Ý nghĩa đối với quyết định |
|---|---|---|
| Beam trên Q05, snapshot cũ, seed 0, 1.000 vòng/ngày | 15/150/939 → 15/150/952. Tám map đối chứng ở 300 vòng hòa cả tám. | Giữ beam làm mốc trên map dư kho. Kết quả này chỉ đo các snapshot và ngân sách đã ghi. [Q05](artifacts/micro-final-target.json) · [Tám map](artifacts/micro-final-batch.json) |
| Lookahead thử nghiệm cũ, tám cấu hình Mock | 5 thắng, 1 hòa, 2 thua. Q05 giảm 950 → 947, Q06 giảm 809 → 784, cả hai giữ L/D. | Tổng Q tăng vẫn có thể che khuất map bị giảm. Đây là thử nghiệm trước phiên bản terminal archive hiện tại. [Báo cáo](artifacts/lookahead-paired-mock-20261120-v1.json) |
| Thử đổi thứ tự tiếp xăng, tám cấu hình Mock | 1 thắng, 6 hòa, 1 thua. Riêng Q06 giữ 15/150 nhưng Q giảm 809 → 704. | Khi đánh giá lịch hẹn tốt hơn hôm nay, cần theo dõi xăng và khả năng thu của các patrol ngày sau. [A/B](artifacts/tanker-order-paired-mock-20261120-v1.json) · [Chẩn đoán Q06](artifacts/tanker-order-q06-prefix-diagnostic-20261120-v1.json) |
| Kiểm tra lần này trên Q05, ngày đầu, seed 0, tanker cuối danh sách, tối đa 1.000 vòng | Với hạn ngày 4 giây và lề mạng 1,5 giây, ngân sách còn 2,5 giây, số lần gọi bộ chọn terminal **bằng 0**. Phép đối chứng offline với lề 0 có ngân sách 4 giây, gọi bộ chọn **1 lần**, hoàn tất 2 lượt mô phỏng và giữ bài ban đầu. Cả hai bài hợp lệ. | Script Q05 hiện tại giữ đường trống suốt trận và dùng cấu hình 4 giây có lề mạng. Do archive cần ít nhất 3 giây còn lại sau dựng bài, chênh lệch 918 → 935 trong ghi chú chưa xác lập được tác dụng của archive. Lề 0 chỉ dùng để kiểm đường chạy offline. [Script Q05](scratch/compare_terminal_archive.py) · [Ghi chú trước](PLANNER_CONTEST_Q_OPTIMIZATION.md) |

## 3. Các hướng cải tiến theo thứ tự triển khai

### P0 · Đo đúng đường chạy trước khi chọn chiến thuật

Đóng băng hai phiên bản và giữ cùng map, role, seed, giao thông, đối thủ và ngân sách cho từng cặp. Với mỗi ngày, ghi thời gian thực còn sau khi dựng bài, số vòng ALNS thực chạy, số ứng viên archive, số mô phỏng hoàn tất, có đổi bài hay không và bài nào thật sự được nhận. Chạy một lượt tắt archive, một lượt bật archive; thêm một lượt bật nhưng chỉ chừa thời gian nếu cần tách chi phí lấy bớt ngân sách ALNS khỏi lợi ích chọn vị trí đỗ.

Chạy riêng hai bài đo: số vòng cố định để tái lập quyết định và thời gian cố định để đánh giá thi đấu. Hiện `MatchStrategist` có thể tự tạo deadline khi bật archive dù đã truyền `search_iterations`; phải ghi cả số vòng thực tế. Dùng giao thông ghi nhận theo ngày để chẩn đoán, sau đó cho giao thông thay đổi theo tuyến mới khi đấu trọn trận. Quan sát cần có là ít nhất một ca bộ chọn được gọi và so xong, cùng một ca ngân sách ngắn xác nhận nó bỏ qua. [Strategist](hexudon/planner_contest/strategy.py) · [Bộ so sánh offline](hexudon/offline/contest_compare.py)

### P1 · Thống nhất quyết định giữ bài, ưu tiên loại mới cả trận

Ví dụ đã kiểm trực tiếp: với ba loại mới và năm phần đang có, `non_regressive_ld` trả về `False` cho ứng viên bốn loại mới và bốn phần. Hàm hiện yêu cầu cả Q hôm nay không giảm. Ở chiều khác, khi chưa thu loại nào, thay tập `{A,B}` bằng `{B,C}` cùng số phần lại qua được hàm. Nếu A chỉ còn một cơ hội ghé thì việc đổi A lấy C có thể ảnh hưởng L cuối trận. [Hàm so sánh](hexudon/planner_contest/objective.py)

Đề xuất dùng hai quy tắc rõ ràng. Khi **cải thiện độ phủ**, so mức tăng L trước rồi D, với điều kiện bảo vệ từng tiêu chí L/D theo mục tiêu của project; cho phép hy sinh một phần Q khi tăng độ phủ. Khi **chỉ tối ưu Q hoặc đổi vị trí đỗ**, so với bài tốt nhất đang giữ và bảo vệ các loại hiếm đã lấy. Áp dụng cùng quy tắc cho lựa chọn Standard/Master, nghiệm cuối ALNS, hậu xử lý và nộp bài. Trên ngày cuối có thể so trực tiếp điểm cả trận vì đã biết toàn bộ lịch sử. Thêm ca kiểm tăng L nhưng giảm Q, đổi hai tập loại có cùng kích cỡ và bài trung gian đã được server nhận. Đo riêng số trận tăng L/D và ΔQ trên các cặp hòa L/D. [Dựng tuyến](hexudon/planner_contest/construct.py) · [Giữ bài cuối](hexudon/planner_contest/engine.py) · [Nộp bài](hexudon/planner_contest/strategy.py)

### P2 · Nâng chất lượng archive và giữ đúng hạn dự báo

Cho phép cập nhật đại diện tốt hơn khi gặp lại cùng vị trí/xăng. Khi hai tuyến thu cùng L/D/Q, ưu tiên giữ phương án khác biệt có ý nghĩa cho ngày sau, chẳng hạn tanker có thể tới patrol ít xăng sớm hơn hoặc một tuyến tránh làm ô đường quan trọng vượt ngưỡng tắc. Có thể dành một suất so sánh cho phương án đổi chỗ đỗ nếu danh sách từ ALNS đã lấp đủ ba suất.

Truyền deadline còn lại xuống `project_next_day` và `plan_day` con. Hiện vòng ngoài kiểm giờ trước và sau mỗi lượt nhưng lời gọi bên trong chỉ nhận số vòng. Đo chi phí mỗi lượt rồi mới thử seed thứ hai cho hai nghiệm sát điểm. Theo dõi tỷ lệ so xong, tỷ lệ chọn đúng phương án có Q cả trận cao hơn trong đối chứng tiếp diễn từ cùng trạng thái, và p95 thời gian trả bài. Tách thử nghiệm sửa archive và sửa deadline để biết thay đổi nào có tác dụng. [Archive](hexudon/planner_contest/engine.py) · [Mô phỏng ngày sau](hexudon/planner_contest/lookahead.py)

### P3 · Cải thiện tuyến trên map thiếu kho hoặc thiếu xăng

Thử thay một trong hai phép xóa tương đương của ALNS bằng phép **đổi đoạn giữa hai patrol có chung vùng phục vụ**. Ưu tiên cặp xe đang tranh phần cuối ở một quán hoặc một xe bỏ hẹn tiếp xăng. Dựng lại điểm hẹn gắn với đoạn được chuyển rồi giải mã cả đội. Giữ seed và ngân sách như cũ, đo số phần thu thêm, số loại được cứu, số hẹn bị lỡ và số lần giải mã trên mỗi cải thiện. ALNS vốn điều chỉnh tần suất dựa trên lịch sử hiệu quả của phép biến đổi, nên theo dõi thêm mức cải thiện trên mỗi mili giây. [ALNS của project](hexudon/planner_contest/alns.py) · [Røpke và Pisinger, 2006](https://doi.org/10.1287/trsc.1050.0135)

Sau đó thử thay ngưỡng phạt xăng cố định `fuel < 50` và khoảng cách `> 2` bằng phép ước lượng cụ thể: patrol còn đủ xăng đến quán kế hoặc tới ô hẹn nào, tanker đến đó lúc nào, và phải chờ bao nhiêu bước. Thử trước trên Q06 cùng nhóm map bình nhỏ. Kiểm tra cả D ngày sau và Q trọn trận. Đây cũng là đầu vào cho một thử nghiệm chọn vị trí tanker tốt hơn giữa hai ứng viên đầu mà vẫn giữ chính sách một tanker. [Định giá cuối ngày](hexudon/planner_contest/objective.py) · [Rollout chọn role](hexudon/planner_contest/roles.py)

## 4. Nhật ký và tiêu chí nghiệm thu

| Ngày | Hạng mục | Trạng thái và kết quả |
|---|---|---|
| 25/11/2026 | Rà mã và đối chiếu kết quả lịch sử | Hoàn tất. Đã đối chiếu số từng map trong các báo cáo beam, lookahead và tanker. |
| 25/11/2026 | Kiểm tra hành vi hiện tại | Hoàn tất. 74 test liên quan đều đạt. Đã kiểm riêng hai trường hợp của hàm so L/D/Q và đếm lời gọi lookahead ở ngày đầu Q05. |
| 25/11/2026 | Chạy planner trên dữ liệu đang mở của Mock Contest 14 | Q05, ngày 6. Server trả HTTP 200 cho trạng thái, cấu hình và dữ liệu ngày. Bài do planner tính được simulator kiểm hợp lệ với `strict_fuel=True`, thu 15 loại và 140 phần trong ngày mô phỏng. Chưa nộp bài lên server. |
| Tiếp theo | P0, thiết lập lại A/B trên Q05, Q06, map có loại hiếm và tập map giữ riêng | Chờ thực hiện. Đầu ra cần có là kết quả từng cặp, cấu hình tái lập và số lần từng nhánh thực sự chạy. |
| Sau P0 | P1, P2, P3 | Đề xuất. Triển khai từng thay đổi và đo riêng trước khi kết hợp. |

Lệnh chạy lại nhóm test của lần đánh giá này từ thư mục gốc:

```powershell
python -B -m unittest tests.test_planner_contest tests.test_contest_adaptive tests.test_contest_coverage tests.test_terminal_lookahead tests.test_dense_search tests.test_tanker_order_search tests.test_submit_policy
```

**Điều kiện đề xuất trước khi đổi chiến thuật mặc định.** Chạy toàn bộ test và đấu cặp trọn trận trên nhiều seed, có cả map giữ riêng. Ghi số bài sai, nộp trễ và thời gian phản hồi khi hòa điểm. Đối với thay đổi nhằm tăng Q, yêu cầu từng cặp giữ L và D, sau đó báo ΔQ trung bình, trung vị, trường hợp tệ nhất và tỷ lệ thắng/hòa/thua trên các cặp hòa L/D. Đặt trước mức giảm Q tệ nhất có thể chấp nhận. Khi thử thay đổi cách chọn vai trò, chạy thêm một lượt được chọn lại role sau lượt khóa role. Bảng tiến trình trên mới ghi nhận việc đánh giá, chưa có kết quả toàn trận cho các đề xuất P1–P3.
