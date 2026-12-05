# HexUdon `planner_contest`: ghi chú nghiên cứu và hướng tối ưu Q

Ngày cập nhật: 25/11/2026

## Phạm vi và nguyên tắc

- Chỉ nghiên cứu và cải tiến `hexudon/planner_contest/**` cho thuật toán planner.
- Không đọc/sửa logic trong `hexudon/planner/**` ngoài phạm vi kiểm tra cần thiết.
- Không hardcode theo riêng một map cố định.
- `L` và `D` là ràng buộc ưu tiên tuyệt đối; chỉ tối ưu `Q` trên các nghiệm không làm giảm `L/D`.
- Mọi kết luận về chất lượng phải dựa trên replay, benchmark hoặc test tái lập được.

## Những gì đã làm

### `planner_contest`

1. **Cải thiện khởi tạo tuyến trong `construct.py`**
   - Cho phép tính đến nhiều lần tiếp nhiên liệu thay vì giới hạn cứng theo một lần refill.
   - Luôn đối chiếu nghiệm Master Cycle với nghiệm Standard.
   - Không chọn nghiệm Standard chỉ vì có nhiều servings hơn nếu làm mất giá trị trạng thái cuối ngày quá lớn.
   - Khi so sánh nghiệm, ưu tiên coverage/servings thực tế trước heuristic score.

2. **Sửa đánh giá khoảng cách cuối tuyến trong `objective.py`**
   - Một decoded route có thể kết thúc ở ô không nằm trong tập source ban đầu của `DistTable`.
   - Trước đây trường hợp này có thể bị coi là unreachable và nhận phạt `INF` giả.
   - Đã thêm lazy one-source distance table cho endpoint phát sinh, chỉ tạo khi cần.

3. **Cải thiện chọn role trong `roles.py`**
   - Mở rộng candidate tanker nhưng vẫn giữ thứ tự candidate an toàn cũ.
   - Với các finalist, chạy thêm rollout nhiều seed.
   - Dùng tiêu chí robust dựa trên kết quả xấu nhất và median thay vì tin vào một rollout đơn.
   - Mục tiêu là tránh chọn role có kết quả tốt do may mắn ở seed hiện tại.

4. **Triển khai terminal Q archive trong `engine.py`, `alns.py` và `lookahead.py`**
   - ALNS gửi một mẫu candidate định kỳ và các candidate cải thiện thật sự vào archive;
     không chấm terminal heuristic ở mọi vòng để tránh lấy mất ngân sách ALNS.
   - Archive giữ tối đa 8 endpoint/fuel state khác nhau, chỉ nhận candidate không làm
     giảm L hoặc D so với nghiệm an toàn ban đầu.
   - Lookahead dùng các candidate archive cùng các phương án parking, rồi mô phỏng
     ngày kế tiếp với cùng seed để chọn tiềm năng Q tốt hơn.
   - Nhánh archive mặc định yêu cầu không giảm score hiện tại và chỉ chạy khi còn ít
     nhất 3 giây; ngân sách ngắn tự động quay về search cũ.
   - `enable_lookahead` thử nghiệm cũ vẫn được giữ riêng, không bị thay đổi hành vi.

### Network/replay

Để xử lý lỗi hậu kiểm replay:

- Tăng thời gian cho request `GET /api/game/replay`.
- Thêm retry có giới hạn ở `web_transport.py`.
- Cập nhật test mạng tương ứng trong `tests/test_net.py`.

Đây là thay đổi phục vụ việc lấy replay và chẩn đoán; không thay đổi luật tính điểm của planner.

## Kết quả kiểm chứng hiện tại

- Full test: `Ran 385 tests`, `OK (skipped=1)`.
- Benchmark 300 map một ngày: nghiệm mới tốt hơn 12 map, bằng 288 map, không thấp hơn map nào theo cặp `(brands, servings)`.
- Benchmark 80 map nhiều ngày: nghiệm mới tốt hơn 5 map, bằng 75 map, không thấp hơn map nào theo cặp `(brands, servings)`.
- Benchmark chọn role trên 10 map thử: multi-seed selection chọn đúng role tốt nhất trong tập rollout an toàn ở cả 10 map.

Các benchmark trên chứng minh an toàn tương đối của L/D, nhưng chưa chứng minh Q tổng trên tournament. Cần tiếp tục benchmark Q thực tế trên replay cố định.

Sau khi triển khai terminal archive, một A/B có role cố định trên Q05 với 4 giây/ngày
và 1000 iteration cho kết quả `D=150` ở cả hai nhánh; tổng servings mô phỏng tăng từ
`Q=918` lên `Q=935`. Đây chỉ là bằng chứng trên Q05 trong điều kiện kiểm soát, chưa
được coi là chứng minh tăng Q trên toàn bộ tournament.

## Chẩn đoán Q05

Các replay Q05 đã quan sát:

| Ngày chạy | L | D | Q | role tanker |
|---|---:|---:|---:|---|
| 22/11 | 15 | 150 | 947 | `[0,1,0,0,0]` |
| 24/11 | 15 | 150 | 928 | `[0,0,0,0,1]` |
| 25/11 | 15 | 150 | 937 | `[0,0,0,0,1]` |

Replay mới nhất có đủ 10 ngày, mỗi ngày thu đủ 15 loại, tổng `D=150`, và request replay trả HTTP 200. Vì vậy đây không phải lỗi mất dữ liệu thu thập Q.

Nguyên nhân chính là hai kế hoạch có cùng L/D nhưng kết thúc ở trạng thái khác nhau. Ở một ngày trong Q05, hai tuyến cùng đạt Q ngày hiện tại nhưng có endpoint/fuel/tanker state khác nhau; khi mô phỏng ngày kế tiếp, trạng thái tốt hơn tạo ra Q tương lai cao hơn. Heuristic `end_value` hiện tại chưa phân biệt đủ hai trạng thái này.

Ngoài ra, khi `search_seconds=None`, thời điểm kết thúc tìm kiếm và seed có thể làm thay đổi nghiệm cuối. Đây là lý do cùng một map và cùng L/D vẫn có thể dao động Q.

## Hướng cải tiến tiếp theo: tối ưu Q nhưng khóa L/D

### Bước 1: Constraint firewall

Tạo một hàm kiểm tra dùng chung cho mọi bước rescue, ALNS, dense search và lookahead:

```text
reject nếu result không hợp lệ
reject nếu L_candidate < L_incumbent
reject nếu D_candidate < D_incumbent
chỉ so sánh Q khi L_candidate == L_incumbent và D_candidate == D_incumbent
```

Nếu ứng viên không vượt qua firewall, giữ nguyên incumbent. Cuối mỗi ngày cần log hoặc assertion:

```text
L_before <= L_after
D_before <= D_after
```

### Bước 2: Pareto archive cho trạng thái cuối ngày

Không chỉ giữ một nghiệm có score cao nhất. Giữ một archive nhỏ, khoảng 4–8 nghiệm, cùng đạt L/D nhưng khác:

- vị trí kết thúc của patrol;
- vị trí và fuel của tanker;
- điểm rendezvous;
- lượng road/stay gây ra;
- khả năng tiếp cận brand ở ngày kế tiếp.

Archive này chỉ chứa nghiệm đã qua firewall nên không thể làm giảm L/D.

### Bước 3: Lookahead 1 ngày có giới hạn

Với các nghiệm trong archive, mô phỏng ngày kế tiếp bằng 10–20% ngân sách thời gian còn lại. Mở rộng candidate ngoài parking suffix hiện tại:

- đổi endpoint của patrol;
- đổi endpoint tanker;
- đổi rendezvous cuối ngày;
- đổi thứ tự một cụm spot;
- đổi suffix chờ/đỗ;
- giữ nguyên toàn bộ collection đã đạt.

Chọn nghiệm theo thứ tự:

```text
(L_hôm_nay, D_hôm_nay, robust_Q_hôm_nay + Q_dự_phóng_ngày_mai)
```

Trong đó `robust_Q` nên dùng median hoặc min của 2–3 seed để giảm nghiệm may mắn.

### Bước 4: Phân bổ ngân sách

Đề xuất ban đầu:

- 70% thời gian: bảo đảm và tối ưu L/D;
- 20% thời gian: tạo các trạng thái cuối ngày khác nhau;
- 10% thời gian: lookahead và xác nhận Q.

Nếu lookahead hết thời gian hoặc projection không hoàn tất, không thay incumbent.

## Tiêu chí chấp nhận bản cải tiến

Một bản thay đổi chỉ được đưa vào chiến thuật mặc định khi thỏa tất cả điều kiện sau:

1. Không có replay nào giảm `L`.
2. Không có replay nào giảm `D`.
3. Q trung bình không giảm trên tập replay cố định.
4. Q thấp nhất không giảm đáng kể.
5. Kết quả giữa nhiều seed ổn định hơn hoặc ít nhất không xấu hơn.
6. Full test và benchmark regression đều đạt.

## Kết luận

Hướng ưu tiên không phải là tăng trọng số thu thập một cách đơn giản. Với các trường hợp như Q05 đã có `L=15, D=150`, lợi ích lớn nhất đến từ việc giữ nhiều trạng thái cuối ngày và chọn trạng thái có tiềm năng ngày sau tốt hơn. Pareto archive + lookahead có kiểm soát là hướng tiếp theo phù hợp nhất, đồng thời constraint firewall bảo đảm không đánh đổi L/D để lấy Q.
