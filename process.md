# V1.0 — Tối ưu đoạn tuyến giữ nguyên trạng thái cuối ngày

**30/11/2026 · Kết quả offline.** Trên 16 trận đã chấm, gồm 148 ngày của 8 map, V1.0 hòa bài gốc cả L, D và Q ở mọi ngày. Một ca kiểm thử dựng riêng tăng từ 1 lên 2 phần. Giữ phiên bản ở chế độ bật thử vì dữ liệu thi chưa cho thấy lợi ích điểm hoặc thời gian.

## Tiến trình và quyết định

1. Đọc luồng chọn và nộp bài trong `planner_contest/strategy.py`, bộ sửa tuyến trong `detours.py` và thứ tự cập nhật trạng thái trong simulator. Chọn bài đã được chấp nhận làm mốc online. Việc tối ưu bắt đầu sau khi planner cũ đã hoàn tất quyết định của mình.
2. Tái sử dụng phép ghé một quán rồi nhập lại tuyến giữa các điểm dừng. Thêm tìm kiếm từ các ô trung gian trên tuyến, xét tối đa 9 lệnh trong một đoạn, chỉ xét điểm rời cách quán nhiều nhất 8 bước. Dùng tổng thời gian ngắn nhất tới quán và quay lại để loại đoạn quá dài. Khi thời gian còn dư, xe chờ ở điểm nhập lại. Lọc sớm các đoạn làm thay đổi tổng số bước trên từng ô đường.
3. Thêm phép đổi hai đoạn giữa hai patrol. Hai đoạn phải có cùng ô đầu, ô cuối và thời lượng. Hai patrol có thể đi qua đoạn ở hai thời điểm khác nhau. Việc đổi người thu có thể mở thêm một lượt thu theo luật mỗi patrol được thu một lần tại mỗi quán. Simulator kiểm lại toàn đội vì lần gặp tanker và xe được ưu tiên khi tranh kho có thể thay đổi.
4. Đặt ngân sách mục tiêu 80 ms/ngày cho bước này, đồng thời tuân theo thời gian còn lại của planner. Bỏ qua khi hết giờ hoặc Q đã chạm cận kho. Các mốc phân bổ lũy kế là 50% cho ô trung gian, 70% sau bước đổi giữa hai xe và phần còn lại cho điểm dừng. Giới hạn 16 lần mô phỏng đổi đoạn và 48 lần mô phỏng ở bước ghé giữa hai điểm dừng. Một lần mô phỏng đang chạy có thể kết thúc sau mốc. Khi chơi online, strategist kiểm lại deadline ngay trước khi nộp thêm.
5. Thêm benchmark phát lại trạng thái server. Lần thử đầu dùng bài cuối có cờ `ok` trong JSONL, nhưng điểm tính lại trên Q03 ngày 22/11 lệch summary. Trường `replay_check` cũng ghi lệch ngày chỉ số 8. Benchmark hiện dựng chuỗi lệnh từ từng lần đổi ô trong frame server, dùng chi phí rời ô để khôi phục thời gian chờ, sau đó xác nhận Q ngày, vị trí và xăng của từng xe ở mọi frame trước khi so sánh.
6. Chạy trên tám lượt người dùng cung cấp và tám lượt ngày 26/11. Chạy riêng bộ đếm ứng viên trên Q03, Q06 và các kiểm thử về hạn nộp, quy tắc chấm, lựa chọn nghiệm và trạng thái server đã nhận.

## Điều kiện nhận bài

Mỗi đề xuất phải hợp lệ với `strict_fuel=True`, tăng số phần thực thu và giữ **đúng tập thương hiệu trong ngày**. Mọi xe phải kết thúc ở đúng ô, đúng mức xăng, và cả đội phải tạo đúng số bước hiện diện trên **từng ô đường** như bài gốc. Áp dụng cả ở ngày cuối. Với cùng hành động của đối thủ, thay thế như vậy bảo toàn dữ liệu chuyển tiếp mà lịch ngày sau cần. Kho được cấp lại mỗi ngày. L và D của lịch tiếp diễn gốc được giữ nguyên.

Online chỉ thử khi đã có bài được nhận và còn lượt nộp. Nếu server từ chối bài mới, strategist ghi nhớ bài đã nhận. Không trích thời gian từ ALNS để buộc V1.0 chạy. Khi hết hạn mức nộp hoặc hết giờ, một cơ hội tìm thêm Q có thể bị bỏ qua.

## Đối chứng trên replay

Mỗi cột ghi L/D/Q của bài server và cũng là kết quả V1.0 trên lượt đó.

| Map | Ngày 22/11 | Ngày 26/11 | Tổng số ngày kiểm |
|---|---:|---:|---:|
| Q01 | 20/199/715 | 20/200/724 | 20 |
| Q02 | 20/199/712 | 20/200/732 | 20 |
| Q03 | 20/200/773 | 20/200/841 | 20 |
| Q04 | 20/200/708 | 20/200/714 | 20 |
| Q05 | 15/150/947 | 15/150/956 | 20 |
| Q06 | 15/150/830 | 15/150/877 | 20 |
| Q11 | 16/112/319 | 16/112/325 | 14 |
| Q18 | 16/111/278 | 16/112/308 | 14 |

Benchmark mô phỏng lại phương án trả về cho từng ngày và kiểm toàn bộ điều kiện trạng thái. Lượt đo chung ghi trung vị **25,2 ms**, p95 **68,5 ms**, lớn nhất **85,0 ms** cho riêng bước V1.0. Máy chạy đồng thời kiểm thử nên các số thời gian có thể dao động. Đây là chi phí tăng thêm khi bật thử. Chưa ghi nhận giảm thời gian phản hồi hay điểm mới từ server online.

Riêng Q03 ngày thứ 3 và 4 của lượt 22/11 vẫn đạt 78 và 92 phần. Q06 ngày thứ 9 vẫn đạt 105 phần. Trong lượt đếm riêng, Q03 có 496 lần gọi bộ lọc nghiệm cuối, Q06 có 456. Trong số này có **0** lần vừa hợp lệ, vừa tăng Q, vừa giữ tập thương hiệu. Các ứng viên bị cắt theo cận bước hoặc theo lưu lượng đường trước đó chưa đi đến bộ lọc này. Kết quả khoanh vùng hạn chế của tập phép đổi và ngân sách V1.0. Nó chưa xác định mức tối ưu khả thi từ trạng thái đầu ngày.

## Sử dụng và tái lập

Mặc định V1.0 tắt. Trong PowerShell, đặt `$env:HEXUDON_SEGMENT_V1 = '1'` trước khi chạy lệnh web/play dùng planner contest hiện có. Đặt lại bằng `Remove-Item Env:HEXUDON_SEGMENT_V1`. Trong Python dùng `MatchStrategist(config, enable_segment_v1=True)`. Log phiên ghi cờ `enable_segment_v1`.

Chạy đối chứng từ thư mục gốc của project bằng PowerShell.

```powershell
$first = Get-ChildItem replays/contest-*-t78-20261122-*.jsonl | Where-Object {
    $_.BaseName -match '(212046|215205|220251|221305|222511|223411|224721|225817)$'
}
$rows = Get-Content artifacts/online-bounds-20261126.json -Raw | ConvertFrom-Json
$both = @($first.FullName) + @($rows | ForEach-Object { $_.summary.Replace('-summary.json','.jsonl') })
python -B -m hexudon.offline.segment_benchmark @both
python -B -m unittest tests.test_segment_v1 tests.test_submit_policy tests.test_terminal_lookahead tests.test_planner_contest tests.test_contest_coverage tests.test_simulator_rules -q
```

Nhóm kiểm thử trên đạt **51/51**. Ca dương dựng hai đường bằng số bước và xăng, một đường ghé thêm quán cùng thương hiệu. Các ca hồi quy kiểm riêng xăng, ô cuối, tập thương hiệu, lưu lượng đường, bài không hợp lệ, hết giờ và kết quả khi server nhận hoặc từ chối lần nộp mới.

Chạy toàn bộ `python -B -m unittest discover -s tests -q` với kết nối localhost cho các test HTTP mất 170,9 giây. Tổng cộng 392 test, 389 đạt, 1 bỏ qua và 2 lỗi. Cả hai lỗi thuộc `tests.test_replay_q` vì bộ thử reference gọi `MatchStrategist.load_reference`, phương thức chưa có trong checkout trước V1.0. V1.0 dùng simulator và replay server trực tiếp cho phép đo trên.

Mã thay đổi nằm ở `hexudon/planner_contest/detours.py`, `hexudon/planner_contest/strategy.py`, `hexudon/client/session.py`, `hexudon/offline/segment_benchmark.py` và `tests/test_segment_v1.py`.
