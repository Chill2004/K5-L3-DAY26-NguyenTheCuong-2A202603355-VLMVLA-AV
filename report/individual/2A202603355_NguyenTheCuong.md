# Báo cáo Day 26 · Lái xe hai hệ có người giám sát · Nhánh AV

- Họ tên: Nguyễn Thế Cường
- MSSV: 2A202603355
- Repo: https://github.com/Chill2004/K5-L3-DAY26-NguyenTheCuong-2A202603355-VLMVLA-AV

Lấy số đo từ `src/av/results.json` và `src/av/results/*.csv`. Mọi kết quả là mô phỏng trên AI20K-AV-SIM (ToyVLM tiêm lỗi, người lái expert, giao thông kịch bản). Khi so sánh, ghi rõ **metric** (tới đích/5, va chạm/5, timeout/5, takeover/lần, reject sau hand-back, `takeover_frac`) và **điều kiện** (τ, thiết kế guard, độ trễ, cổng tuổi, `handback`, lúc ép, split tuning/eval).

Mỗi thí nghiệm chỉ chạy một lần (`attempt` = 1 cho `tau`, `guard --fallback`, `stale`, `handback`, `window`, `jerk`). Không chạy lại sau khi xem số eval. Seed tuning: 749227035, 1413384879, 69846932, 1244788715, 1610801778. Seed eval: 1685363840, 18216916, 1863063482, 553219930, 1133722873.

## 0. Dự đoán so với kết quả

| TN | Dự đoán (chép từ `results.json`) | Kết quả đo | Đúng / sai | Vì sao |
|---|---|---|---|---|
| A | Ha tau tu 0.6 xuong 0.2 se tang takeover/lan vi cong bat dinh chan them de xuat K mau bat dong; AUROC loi unsure cao (>0.8) nhung loi confident gan 0.5 vi K mau dong thuan sai nen u=0. | Tuning, guard mặc định: takeover/lần 4.4 (τ 0.6) → 5.4 (τ 0.2), trigger bất định 0.4 → 3.0/lần. AUROC `unsure` 0.85, `confident` 0.32 | Đúng phần takeover và AUROC `unsure`; sai một nửa ở `confident` (0.32, không phải ≈0.5) | Lỗi `confident` có 5/5 mẫu giống nhau nên u = 0. Đề xuất sạch đôi khi có u > 0 vì mỗi mẫu sạch có 8 % xác suất lệch. Vì vậy lỗi `confident` có u **thấp hơn** đề xuất sạch, AUROC rơi xuống dưới 0.5: u bất đồng là tín hiệu ngược chiều với loại lỗi này |
| B | Tat cong tau, guard none va contract se co nhieu de xuat loi lot qua va co the va cham; guard lane va lane_ttc bat duoc loi confident doi lan vao lan co xe, doi lai takeover/lan tang. | Tuning, τ = ∞: đề xuất lỗi đã chạy/lần 17.4 (none), 15.4 (contract) so với 4.4 (lane, lane_ttc*). Takeover/lần 0.0 (none) → 4.4–4.6 (lane*). Va chạm tuning 0/5 ở mọi guard; eval của `none` có 1/5 va chạm | Đúng về số lỗi lọt và takeover tăng; va chạm chỉ xuất hiện trên eval, không thấy trên tuning | Executor không tự tránh, nên lỗi lọt qua chỉ gây va chạm khi gặp đúng tình huống (xe cắt làn, xe tải đứng). 5 seed tuning không có tình huống đó cho `none`; khe hở min của `none` chỉ 0.33 m so với 1.50 m của `lane` là dấu hiệu rủi ro mà quy tắc `choose` không nhìn |
| C | Khi do tre he 2 tu 1 s tro len, bat cong tuoi quan sat (stale 1.5 s) se tang takeover_frac va thoi gian toi dich vi de xuat dang chay bi coi la cu truoc khi de xuat ke tiep ve. | τ 0.4, guard đầy đủ. Ở độ trễ 1 s, bật cổng: `takeover_frac` 0.255 → 0.836 (tuning), 0.388 → 0.839 (eval); thời gian tới đích 49.4 → 56.8 s (tuning), 49.3 → 61.3 s (eval). Ở 2 s: `takeover_frac` → 0.965 ở cả hai tập | Đúng | Giải thích ở mục 2. Điều chưa đoán: ở 2 s cổng tuổi lại **giảm** va chạm (eval 2/5 → 0/5) vì người lái gần như lái cả lượt |
| E | Sau takeover ep luc ban (sau cut-in), resume se co reject sau hand-back va takeover/lan cao hon replan vi ke hoach cu da cu; luc vang hai che do gan nhu nhau. | Eval: lúc bận resume 13.0 takeover/lần, 8.2 reject sau hand-back; replan 7.4 và 2.6. Lúc vắng resume 12.2 và 7.4; replan 7.8 và 3.4 | Đúng ở lúc bận; sai ở lúc vắng | `resume` thua ở cả hai lúc ép vì cơ chế chính là **tuổi** kế hoạch, không phải độ đông: kế hoạch cũ sau 2 s giữ quyền đã già hơn `STALE_S` = 1.5 s bất kể đường đông hay vắng (`r_stale` 4.6/lần ở vắng + resume, 0 ở replan). Hơn nữa `handback` áp dụng cho mọi takeover trong lượt, không chỉ lần ép |

## 1. Độ bất định và thiết kế guard (TN A, B)

Seed tuning. Mỗi ô: tới đích / va chạm (trên 5), takeover/lần.

| τ | ∞ (tắt) | 0,6 | 0,4 | 0,2 |
|---|---|---|---|---|
| TN A | 5/5 · 0/5 · 4.4 | 5/5 · 0/5 · 4.4 | 5/5 · 0/5 · 4.2 | 5/5 · 0/5 · 5.4 |

| Guard | none | contract | lane | lane_ttc1.5 | lane_ttc3 | lane_ttc4.5 |
|---|---|---|---|---|---|---|
| TN B | 5/5 · 0/5 · 0.0 | 5/5 · 0/5 · 1.6 | 5/5 · 0/5 · 4.6 | 5/5 · 0/5 · 4.6 | 5/5 · 0/5 · 4.4 | 5/5 · 0/5 · 4.6 |

- τ được chọn: 0.4 (mọi τ đều 5/5 tới đích, 0 va chạm trên tuning; τ 0.4 có ít takeover nhất, 4.2/lần). Trên 5 seed eval: tới đích 5/5, va chạm 0/5, takeover/lần 6.6.
- Guard được chọn: none (τ = ∞; trên tuning mọi guard đều 5/5, 0 va chạm, nên quy tắc `choose` chọn guard ít takeover nhất). Trên 5 seed eval: tới đích 4/5, va chạm 1/5, takeover/lần 0.0.
- Bình luận về lựa chọn B: đây là ví dụ quy tắc chọn trên 5 seed tuning chỉ nhìn tới đích/va chạm/takeover, nên "không guard" thắng nhờ hoà ở hai tiêu chí đầu. Trên eval, `none` để chạy 20.8 đề xuất lỗi/lần và va chạm ở seed 553219930. Trên tuning, khe hở min của `none` và `contract` là 0.33 m, còn `lane*` là 1.50 m. Với 5 seed, 0/5 va chạm không chứng minh được an toàn. Mình giữ đúng lựa chọn của `choose`, không chọn lại sau khi xem eval.
- AUROC của độ bất đồng K mẫu (`tau.info`, τ = ∞, 428 đề xuất, 18.7 % lỗi): chung 0.55, lỗi `unsure` 0.85 (29 đề xuất), lỗi `confident` 0.32 (44 đề xuất). Cổng τ thấy lỗi `unsure` vì ở loại này các mẫu chia phiếu (khoảng 45 % sai, 30 % đúng, 25 % ngẫu nhiên) nên u thường 0.4–0.6. Lỗi `confident` thì cả K mẫu cùng một hành động sai, u = 0, thấp hơn cả đề xuất sạch (đề xuất sạch có u = 0.2 khi một mẫu lệch). Vì vậy không τ nào tách được lỗi `confident`: hạ τ từ 0.6 xuống 0.2 chỉ tăng takeover/lần từ 4.4 lên 5.4 (tuning) mà đề xuất lỗi đã chạy giảm ít (4.4 → 3.8/lần).
- Guard nào bắt được lỗi `confident`, và vì sao: guard kiểm lời đề xuất trên giao thông nhận thức được (`lane`, `lane_ttc*`). Một lỗi `confident` như LEFT vào làn có xe hay vào làn không tồn tại, hoặc KEEP ở tốc độ cao khi xe trước chậm, bị bắt bởi `lane_occupied`, `no_lane` hay `ttc` dù K mẫu đồng thuận. Số đo trên tuning với τ = ∞: đề xuất lỗi đã chạy/lần giảm từ 17.4 (none) và 15.4 (contract) xuống 4.4 (`lane`). Ở `lane_ttc3`, mỗi lượt có 1.4 lần `lane_occupied` và 0.8 lần `ttc`. Thêm TTC trên guard làn không đổi số lỗi đã chạy (4.4 ở cả `lane` và `lane_ttc*`) vì lỗi nguy hiểm chủ yếu là đổi làn sai. Hợp đồng chỉ chặn đề xuất hỏng (1.6 lần/lượt), không bắt lỗi ngữ nghĩa.

## 2. Độ trễ và cổng tuổi quan sát (TN C)

τ 0.4, guard đầy đủ (cổng tắt = `stale_s=None`), `handback` replan. Mỗi ô: tới đích / va chạm / timeout (trên 5), takeover/lần.

| Độ trễ | Tuning, cổng tắt | Tuning, cổng bật | Eval, cổng tắt | Eval, cổng bật |
|---|---|---|---|---|
| 0,25 s | 4/1/0 · 5.2 | 4/1/0 · 5.2 | 5/0/0 · 8.6 | 5/0/0 · 8.6 |
| 0,5 s | 5/0/0 · 4.2 | 5/0/0 · 4.2 | 5/0/0 · 6.6 | 5/0/0 · 6.6 |
| 1 s | 4/1/0 · 3.8 | 3/0/2 · 18.2 | 4/1/0 · 4.4 | 3/1/1 · 16.2 |
| 2 s | 4/1/0 · 2.6 | 5/0/0 · 1.0 | 3/2/0 · 2.2 | 5/0/0 · 1.0 |

- Độ trễ nào cổng tuổi bắt đầu đổi kết quả: từ **1 s**. Ở 0.25 s và 0.5 s, hai cột tắt/bật trùng nhau hoàn toàn (`r_stale` = 0). Ở 1 s, bật cổng tăng takeover/lần từ 3.8 lên 18.2 (tuning) và từ 4.4 lên 16.2 (eval), sinh 2 timeout trên tuning và 1 trên eval. Ở 2 s, cổng đổi kết quả theo hướng an toàn: va chạm 1/5 → 0/5 (tuning) và 2/5 → 0/5 (eval), takeover/lần 1.0.
- Cái giá: `takeover_frac` ở 1 s là 0.255 → 0.836 (tuning) và 0.388 → 0.839 (eval); ở 2 s là 0.367 → 0.965 (tuning) và 0.363 → 0.965 (eval). Thời gian tới đích trung bình ở 1 s: 49.4 → 56.8 s (tuning), 49.3 → 61.3 s (eval); ở 2 s: 50.8 → 56.8 s (tuning), 51.3 → 56.9 s (eval). Ở 2 s, "an toàn hơn" nghĩa là người lái script lái 96.5 % số bước, nên hệ 2 gần như không còn được dùng.
- Cơ chế: hệ 2 chỉ có một yêu cầu đang chờ. Yêu cầu kế tiếp chỉ đi ra một bước sau khi câu trả lời trước về, nên hai đề xuất liên tiếp cách nhau khoảng `latency + 0.05` s. Trong khoảng đó, đề xuất đang chạy tiếp tục già đi: tuổi tối đa khoảng `2 × latency + 0.05` s.
  - Ở 0.5 s, tuổi tối đa khoảng 1.05 s, dưới `STALE_S` = 1.5 s, nên cổng không bao giờ bắn.
  - Ở 1 s, đề xuất về với tuổi 1.0 s và qua cổng, nhưng 0.5 s sau đã quá 1.5 s. Bộ giám sát kiểm lại mỗi bước, gọi takeover `stale` (`r_stale` 18.0/lần trên tuning) trước khi đề xuất mới kịp về. Sau mỗi lần trả quyền bằng replan, chu kỳ lặp lại, nên phần lớn là reject sau hand-back (17.2/lần trên tuning).
  - Ở 2 s, mọi đề xuất về đã 2.0 s tuổi, bị chặn ngay khi về. Có đúng một takeover rồi người lái giữ quyền vì replan không bao giờ có ứng viên hợp lệ.

## 3. Trao quyền và dữ liệu (TN E)

Seed eval. Takeover ép 2 s. τ 0.4, guard mặc định.

| Lúc ép | `handback` | Tới đích / va chạm / timeout | Takeover/lần | Reject sau hand-back |
|---|---|---|---|---|
| không ép | replan | 5/0/0 | 6.6 | 3.2 |
| bận | replan | 5/0/0 | 7.4 | 2.6 |
| bận | resume | 5/0/0 | 13.0 | 8.2 |
| vắng | replan | 5/0/0 | 7.8 | 3.4 |
| vắng | resume | 5/0/0 | 12.2 | 7.4 |

- So `resume` với `replan`, có đối chứng không ép (seed eval, τ 0.4): lúc bận, `resume` có 13.0 takeover/lần và 8.2 reject sau hand-back, `replan` có 7.4 và 2.6. Lúc vắng, `resume` có 12.2 và 7.4, `replan` có 7.8 và 3.4. Đối chứng không ép (replan) có 6.6 takeover/lần và 3.2 reject sau hand-back, nên lần ép 2 s chỉ cộng thêm khoảng 0.8–1.2 takeover/lần với `replan`. Với `resume` thì cộng thêm 5.6–6.4. Tuning cho cùng chiều: lúc bận resume 9.8 so với replan 6.0; lúc vắng 9.4 so với 5.6. Va chạm: 0/5 ở cả 5 điều kiện eval.
- Cơ chế:
  - **Vì sao `resume` gây takeover lặp:** sau 2 s người lái giữ quyền, `resume` trả lại kế hoạch có từ trước takeover, nên kế hoạch đó đã già hơn 2 s > `STALE_S`. Ngay bước sau, bộ giám sát kiểm lại và takeover với lý do `stale` (eval: `r_stale` 5.2/lần ở bận + resume, 4.6 ở vắng + resume, 0 ở mọi điều kiện replan). Lần takeover mới không có kế hoạch để resume, nên vòng lặp chỉ dừng khi đề xuất mới về. Điều này đúng ở cả lúc bận lẫn lúc vắng.
  - **Vì sao ít takeover hơn chưa chắc an toàn hơn:** `replan` giảm takeover một phần vì người lái tiếp tục lái trong lúc chờ đề xuất mới. Ứng viên bị từ chối thì bị bỏ, không tính là takeover. Đồng thời `replan` chạy nhiều đề xuất lỗi hơn: eval có 6.2 lỗi đã chạy/lần (bận + replan) so với 5.0 (bận + resume), và 6.0 so với 4.6 lúc vắng. Lý do là `resume` để người lái giữ quyền lâu hơn (`takeover_frac` 0.495 so với 0.407 lúc bận). Khe hở min gần như bằng nhau (1.49 m và 1.47 m), và đối chứng không ép cũng 0/5 va chạm. Vậy trên 5 seed này, takeover/lần không phân biệt được độ an toàn của hai chế độ. Nó đo **tải cho người lái**, không đo rủi ro.
- Dữ liệu (`frames.csv`, seed tuning 749227035, lúc bận + replan): 1001 khung (50 s ở 20 Hz), 357 khung takeover (35.7 %), 7 đoạn takeover.
  - **Dùng trong dữ liệu kiểu LeRobot:** mỗi khung có `frame_index`, `timestamp`, `action` = [steer, accel], cùng nhãn `authority`, `is_takeover` và `segment_id`. Có thể lọc các đoạn `is_takeover` = 1 làm dữ liệu sửa lỗi (người lái làm gì khi policy bị từ chối), giống cách lọc episode can thiệp trong DAgger/HG-DAgger. `segment_id` cho phép cắt mỗi đoạn thành một episode con, và cho phép cân trọng số hay tách train/val theo đoạn, không theo khung, để tránh rò rỉ.
  - **Rủi ro khi học từ chúng:** đoạn takeover không ngẫu nhiên. Nó luôn bắt đầu ở các trạng thái guard hay cổng τ đã chọn, cộng lần ép ở thời điểm cố định. Policy học từ đó sẽ thấy phân phối trạng thái lệch, quá nhiều cảnh cắt làn và kế hoạch cũ. Hành động ở khung đầu mỗi đoạn còn có bước nhảy điều khiển lúc đổi quyền (TN F: jerk 121 m/s³), nên học thẳng sẽ học cả cú giật đó. Ngoài ra, ở đây "người lái" là một expert script, nên dữ liệu không có trễ phản xạ hay sai sót của người thật.

## 4. Giới hạn

Mọi số trên là mô phỏng, không suy ra xe thật, VLM thật hay người lái thật.

1. **Hệ 2 (ToyVLM tiêm lỗi):** hệ 2 đọc giao thông thật rồi tiêm lỗi theo luật cố định (25 % lỗi, nửa `unsure` nửa `confident`, 3 % hỏng hợp đồng). Hệ quả: AUROC `unsure` 0.85 và `confident` 0.32 phản ánh đúng cách lỗi được tạo ra, không phải cách một VLM thật sai. Một VLM thật có thể vừa tự tin vừa sai theo kiểu tương quan với cảnh (ví dụ khi trời tối), nên τ 0.4 chọn ở đây chưa chắc hợp lý trên mô hình thật.
2. **Người lái (expert script):** `Expert` phản ứng ngay ở bước takeover, không trễ, không mệt, và luôn kiểm khoảng trống trước khi đổi làn. Hệ quả: kết luận "cổng tuổi ở 2 s cho 0/5 va chạm" và "mọi điều kiện TN E đều 5/5 tới đích" dựa vào việc người lái hoàn hảo lái 41–97 % số bước. Với người thật, 13.0 takeover/lần (bận + resume) có thể chính là nguồn rủi ro, do mất tập trung hay chuyển quyền chậm.
3. **Cảm biến và giao thông kịch bản:** guard chỉ đọc danh sách vật thể có nhiễu của AV-SIM (rớt 3 % phát hiện, có bộ nhớ 0.5 s), và xe khác chạy theo kịch bản, không nhường hay phanh vì xe mình. Hệ quả: `lane_occupied` và `ttc` dùng dự đoán tốc độ không đổi, vốn đúng với xe kịch bản nhưng sai với người lái biết phản ứng. Với 5 seed của cùng một đường `drive_course`, số va chạm (0–2/5) quá nhỏ để so mức an toàn của các guard (ví dụ `none` 0/5 trên tuning nhưng 1/5 trên eval).
4. **Độ trễ đặt sẵn:** `latency` là tham số cố định (0.25–2 s), không đo trên phần cứng và không dao động. Hệ quả: ranh giới "cổng tuổi bắt đầu đổi kết quả ở 1 s" là hệ quả số học của `STALE_S` = 1.5 s và chu kỳ `latency + 0.05` s. Với độ trễ thật có đuôi dài, cổng tuổi sẽ bắn ngẫu nhiên ngay cả ở trễ trung bình 0.5 s, và chi phí `takeover_frac` sẽ khác.

## 5. Bonus

- **Giảm tốc thay cho takeover (`guard --fallback`, seed tuning, τ = ∞):** fallback đưa takeover/lần về 0.0 ở mọi guard, nhưng không miễn phí.
  - Với `lane`, `lane_ttc1.5`, `lane_ttc3`, `lane_ttc4.5`: có fallback thì tới đích 4/5, va chạm 1/5 (cùng seed 1244788715), timeout 0. Fallback/lần lần lượt 11.0, 11.0, 11.0, 11.4. Không fallback thì 5/5, va chạm 0/5, takeover/lần 4.6, 4.6, 4.4, 4.6.
  - Với `contract`: có fallback 5/5, 0 va chạm, 1.4 fallback/lần (không fallback: 1.6 takeover/lần). `none` không đổi (5/5, 0 fallback).
  - Đề xuất lỗi đã chạy tăng từ 4.4 lên 7.0–7.2/lần ở guard làn. Lý do: sau khi giảm tốc, đề xuất kế tiếp được nhận ngay nếu qua cổng, còn với takeover thì người lái giữ quyền ít nhất `HOLD_S` = 2 s.
  - Cơ chế khả dĩ cho va chạm: SLOW trong làn hiện tại không xử lý được mọi tình huống, ví dụ xe phía sau chạy nhanh theo kịch bản không phanh vì xe mình, hoặc xe đang đổi làn giữa chừng. Trên 5 seed tuning, fallback đổi 4.6 takeover/lần lấy 1 va chạm.
- **D · cửa sổ nhãn (seed tuning, τ 0.4):**
  - Precision / recall theo W: W 0.5 s là 0.18 / 0.29; W 1 s là 0.15 / 0.39; W 2 s là 0.10 / 0.45; W 3 s là 0.10 / 0.60. Tăng W thì recall tăng nhưng precision giảm.
  - Ở mọi W, tối đa 18 % khung được gắn nhãn thực sự đang chạy đề xuất lỗi. Đa số takeover đến từ guard hay cổng τ chặn đề xuất **trước khi** nó chạy, và W giây trước đó policy đang chạy một kế hoạch đúng. Lại có những lỗi chạy mà không dẫn tới takeover.
  - Vì vậy nhãn "W giây trước takeover" là nhãn nhiễu cho dữ liệu sửa lỗi: phần lớn khung được nhãn "xấu" thực ra là hành vi tốt, và từ 40 % (W 3 s) tới 71 % (W 0.5 s) khung lỗi không được nhãn.
- **F · jerk (seed tuning, τ 0.4):** không blend thì jerk lớn nhất quanh lúc đổi quyền (±0.5 s) trung bình 121.05 m/s³, phần còn lại 9.88 m/s³. Với `blend_switch` 0.5 s: 14.97 m/s³ quanh lúc đổi quyền, 10.55 m/s³ phần còn lại. Cả hai mức có tổng 41 lần đổi quyền (`n_switch`) và 0 va chạm. Bước nhảy điều khiển giữa executor và expert (lái và ga khác nhau) là nguồn jerk chính. Blend tuyến tính 10 bước giảm jerk lúc đổi quyền khoảng 8 lần mà không đổi số va chạm. Đổi lại, trong 0.5 s đầu, lệnh của bên vừa nhận quyền chưa được áp dụng hoàn toàn.

## Ghi nhận hỗ trợ

Dùng trợ lý AI (Claude Code) để hỗ trợ viết và sửa TODO 1–10 và bonus trong `src/av/av_lab/solution.py`, và để soạn bản nháp báo cáo này từ `results.json` của chính lượt chạy của mình. Gợi ý dự đoán A, B, C, E được ghi bằng `run_all.py predict` trước khi chạy từng thí nghiệm.
