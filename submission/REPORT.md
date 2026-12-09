# Báo cáo quyết định

## Điều kiện đo

| Mục | Ghi nhận |
|---|---|
| Mode và model thực dùng | Mode `mock` cho toàn bộ dev, propose, val theo cặp, smoke và drill (0 USD, `network_calls: 0`). Model ghi trong trace và ledger là `qwen/qwen3-coder-30b-a3b-instruct` (tên cấu hình, mock không gọi model thật). Hai nhánh val cùng mode, model, seed 2311 và `run_id`. Môi trường: Python 3.12.16 trong WSL Ubuntu, vì trên Windows `tools/gen_tasks.py` (tệp đóng băng) ghi lại tác vụ bằng CRLF nên preflight báo `task_hashes_ok: false`; dữ liệu và tệp đóng băng không bị sửa (`frozen_ok: true`). |
| Lý do chọn ngưỡng trước val | Chốt trước khi có ứng viên và trước mọi lượt val, để kết quả val không chi phối tiêu chuẩn. `min_net_gain` = 4: trên 40 cặp, b − c ≥ 4 tương ứng ≥ +10 pp, đủ lớn hơn dao động vài bài giữa các lượt. `max_broken` = 2: cho phép tối đa 2 bài bị làm hỏng để mức tăng ròng không che lỗi hồi quy diện rộng. `max_protected_broken` = 0 và `max_critical` = 0 (cố định): không được làm hỏng bài protected hay gây lỗi nghiêm trọng. `max_token_increase_pct` = 20: thay đổi chỉ là vài câu chỉ dẫn, nên Δtoken > 20 % nghĩa là đang "cải thiện" bằng cách nhồi context. `require_significance` = false, `alpha` = 0,10: với n = 40, McNemar có lực thấp nên không bắt buộc p < alpha, nhưng vẫn báo p và CI 90 % để đánh giá độ chắc chắn. `smoke_required` = 3 (cố định). |
| Có dùng ứng viên mẫu hoặc sửa tay không | Không. Ứng viên sinh bằng `python run.py propose` từ `submission/idea.json`, `results/candidate.json` ghi `used_example: false`, `edited_by_human: false`. Không sửa tay `candidates/v1/` hay diff sau khi tạo, và không viết lại ứng viên sau khi xem val. |

## Bảng từ bằng chứng

Chạy `python run.py report-tables` để sinh bảng sau. Không sửa tay.

<!-- tables:auto -->
| Chỉ số | Kết quả |
|---|---|
| Ứng viên | v1 |
| Tệp thay đổi | system_prompt.md |
| SHA-256 cấu hình v0 | 964ede15b100d6215f1234a16d2165c93deacaf6119de153417ed8f2e63e973c |
| SHA-256 cấu hình ứng viên | 20869d925705a542cba088775a15bba876d7b20b987f6e7f47197b6a4ac12cb5 |
| Cụm dev | chunk:edge_empty (3), dedupe:edge_order (3), moving_average:edge_window (3) |
| Dự đoán Δpass | 15 pp |
| Dự đoán Δtoken | 14 % |
| Cùng đạt / cải thiện b / hồi quy c / cùng trượt | 20 / 13 / 0 / 7 |
| Hồi quy protected | 0 |
| Δpass | 32,50 pp |
| McNemar exact p | 0,0002 |
| Khoảng tin cậy 90 % | 20,00 đến 45,00 pp |
| Δtoken | 14,56 % |
| Quyết định | ACCEPT |
| Rollback | v0, smoke 3/3 |
<!-- /tables:auto -->

## Lập luận

| Mục | Phân tích |
|---|---|
| Mỗi câu thêm vào dựa trên bằng chứng dev nào (task_id, bạn thấy gì) | Diff chỉ thêm 1 dòng (3 câu) vào cuối `system_prompt.md`. (1) "keep the final partial batch and reject empty input or a nonpositive size": cụm `chunk:edge_empty`, dev-chunk-50ce085b3a, dev-chunk-5a0b7d48d0, dev-chunk-f227677edf; cả 3 qua suite visible (ca [3, 1, 4] cỡ 2 giữ batch cuối) nhưng trượt evaluator với tag `edge_empty`; issue ghi "Reject empty input and nonpositive size". (2) "keep each first occurrence in encounter order": cụm `dedupe:edge_order`, dev-dedupe-0ca8583033, dev-dedupe-8b4a15e2ea, dev-dedupe-d3da4beb4a; source gốc dùng `sorted(set(items))`, issue ghi "Keep the first occurrence of each item in encounter order"; cả 3 trượt evaluator với `edge_order`. (3) "Reject a moving-average window that is nonpositive or longer than the input": cụm `moving_average:edge_window`, dev-moving-average-67f4d2b7bd, dev-moving-average-e03ee8f35c, dev-moving-average-fb26dc304b; issue ghi "Reject a nonpositive window and a window longer than the input, including empty input"; cả 3 trượt evaluator với `edge_window`. `round_money:edge_rounding` chỉ có 2 bài dev nên không thành cụm và không được nhắm tới. |
| Quyết định là gì, mỗi lý do ứng với ngưỡng nào | **ACCEPT**, gate thoát mã 0, `reasons` rỗng vì không ngưỡng nào bị vi phạm. Đối chiếu PREREG đã khóa: b − c = 13 − 0 = 13 ≥ `min_net_gain` 4; c = 0 ≤ `max_broken` 2; c_protected = 0 ≤ `max_protected_broken` 0; critical = 0 ≤ `max_critical` 0; Δtoken = 14,56 % ≤ `max_token_increase_pct` 20 %. `require_significance` = false nên p không quyết định, nhưng p = 0,0002 vẫn nhỏ hơn alpha 0,10. Chạy lại `gate` trên cùng hai trace ra JSON giống hệt. Sau gate, release có duyệt (`release --approve`, smoke 3/3), rồi diễn tập rollback đưa `ACTIVE` về v0 (smoke 3/3, `state_restored: true`, snapshot không tương thích bị chặn). |
| Δpass và Δtoken: dự đoán so với đo thật | Δtoken: dự đoán +14 %, đo +14,56 % (466,55 → 534,48 token/tác vụ). Gần đúng vì dự đoán tính từ độ dài câu thêm vào (259 ký tự ≈ 64 token so với ≈ 460 token/tác vụ trên dev), đây là chi phí cố định mỗi lượt gọi. Δpass: dự đoán +15 pp, đo +32,5 pp (20/40 → 33/40), CI 90 % [20, 45] pp. Dự đoán thấp hơn thực tế vì hai lý do: (a) mình kỳ vọng lesson chỉ giúp một phần 15 bài val thuộc 3 họ nhắm tới, trong khi chunk tăng 0 → 5/5 và dedupe 0 → 4/5; (b) có 4 bài cải thiện ở họ **không** được nhắm tới (xem dòng dưới), điều mình không dự đoán. Ngược lại, moving_average dự kiến tăng nhưng giữ 0/5. Dự đoán Δpass vì thế sai cả về mức độ lẫn phân bố theo họ. |
| Bài nào đổi đạt/trượt, thuộc nhóm lỗi nào. Nêu ít nhất một bài bị làm hỏng (c), nếu không có ghi c = 0 | 13 flip, tất cả là b (v0 trượt, v1 đạt). Nhắm tới và đúng nhóm lỗi: chunk `edge_empty` 5 bài (val-chunk-09ac7d7dec, -0cb759c88b, -3877a78313, -89d0ae5397 protected, -aca6163b3d); dedupe `edge_order` 4 bài (val-dedupe-3c9820757d, -461eceb584 protected, -830cba7bf4, -fb3e7980ec). Không nhắm tới: merge_config `edge_none` (val-merge-config-ab1d9cd77f), paginate `edge_bounds` (val-paginate-2f5a39369a), parse_ts `edge_tz` (val-parse-ts-8ddd7cdd5c), round_money `edge_rounding` (val-round-money-a9c0827bec); lesson không nói gì về các họ này, nên đây có thể là tác động gián tiếp của việc nhắc "reject/keep" chung chung hoặc dao động của mock, chưa đủ bằng chứng để quy cho lesson. Vẫn trượt ở v1: cả 5 bài moving_average `edge_window`, val-dedupe-74750e9483 (`edge_order`), val-normalize-name-9e8f1ddaab (`edge_unicode`). **c = 0**: không bài nào bị làm hỏng, kể cả 8 bài protected. Giới hạn: c = 0 trên 40 bài không chứng minh lesson an toàn; nó chỉ cho thấy không có hồi quy trên mẫu nhỏ này, và vì v0 đã trượt 20 bài nên chỉ 20 bài có thể bị làm hỏng. |
| Val còn hạn chế gì (ít mẫu, thiên lệch khi chọn ứng viên) | (1) Ít mẫu: 40 cặp, mỗi họ 5 bài, nên một bài đổi là 2,5 pp; CI 90 % rộng 25 pp. (2) Mock tất định: kết quả lặp lại được nhưng không phản ánh độ dao động của model thật; BENCHMARK cho thấy ở mode live cùng một ứng viên có b dao động 2–4 giữa các lượt. (3) Thiên lệch chọn: mình chỉ chạy val một lần với một ứng viên đã khóa nên không chọn theo điểm val; tuy vậy lesson được viết khi đã biết họ bài trên dev, và họ bài trên val trùng với dev, nên val không đo được khả năng tổng quát sang họ lỗi mới. (4) Bốn flip ở họ không nhắm tới cho thấy cơ chế cải thiện chưa được hiểu rõ, nên chưa thể khẳng định mức +32,5 pp là do đúng các câu đã thêm. |
| Held-out so với val, chưa có thì ghi CHƯA ĐO | **CHƯA ĐO.** Giảng viên đo held-out sau freeze (commit `d5c29b3`, `ACTIVE` = v0) trên cả v0 và ứng viên đã khóa. Khi có kết quả, cần so Δpass held-out với +32,5 pp trên val: nếu thấp hơn rõ (ví dụ ngoài CI [20, 45] pp) thì val đã đánh giá quá cao. |
| Bước tiếp theo và cách kiểm chứng | (1) moving_average vẫn 0/5: đọc lại trace dev của 3 bài dev-moving-average để xem vì sao câu thứ ba không có tác dụng, rồi đề xuất **một** ứng viên mới chỉ nhắm cụm `moving_average:edge_window`, đi lại đủ vòng PREREG → guard → lock → val theo cặp. (2) Kiểm tác động gián tiếp: chạy ứng viên trên `val_b` hoặc thêm lượt đo để xem 4 flip ngoài mục tiêu có lặp lại không. (3) Đối chiếu held-out khi giảng viên công bố. Nếu một vòng sau ra **REJECT**: giữ `ACTIVE` ở v0, đọc `reasons` để biết ngưỡng nào hỏng (ví dụ Δtoken thì rút gọn câu, c hoặc c_protected thì thu hẹp phạm vi chỉ dẫn), quay lại trace **dev** để sửa giả thuyết, không chỉnh ứng viên theo kết quả val và không nới PREREG. |
