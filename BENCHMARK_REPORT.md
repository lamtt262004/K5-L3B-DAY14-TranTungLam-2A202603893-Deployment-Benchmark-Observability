# Benchmark & Observability Report — Day 14

**Họ tên:** Tran Tung Lam
**Ngày chạy:** 2026-11-26
**Môi trường:** Laptop Windows 11, AMD Ryzen 5 5600H, 13.9 GB RAM. Load test và eval Bước 1 chạy bằng Python 3.12 trong WSL2 (Ubuntu 24.04). Stack Bước 2 chạy trên Docker Desktop 29.9.3 (VM 12 CPU / 6.7 GB RAM), mỗi container agent giới hạn 0.5 CPU / 256 MB như trong `docker-compose.yml`.

File số liệu: `reports/*.json` (load test, eval), `benchmark-results/scale_*_stats.csv` (Locust), ảnh trong `screenshots/`.

---

## 1. SLO của agent

| SLI | SLO | Lý do chọn ngưỡng này |
|---|---|---|
| p95 latency `/ask` | < 500 ms | Mock LLM trả lời trong khoảng 150–220 ms, cộng retrieval khoảng 20 ms. 500 ms còn dư hơn 2 lần cho người dùng chat mà không thấy chờ lâu. Đặt theo p95 nên nhóm khoảng 3% request LLM chậm (khoảng 1.7 s) không làm vỡ SLO, nhưng nếu nhóm chậm vượt 5% thì sẽ vỡ ngay (xem 2.2). |
| Error rate `/ask` | < 2 % | Mock LLM có khoảng 1% lỗi upstream (`MOCK_ERROR_RATE=0.01`). 2% chừa ra một error budget nhỏ trên mức nền đó. |
| Accuracy trên golden dataset | ≥ 80 % (merge), 100 % (release) | 80% là mức gate mặc định của `run_eval.py` để chặn bản tệ hẳn. Bản phát hành phải đạt 23/23 và không có regression so với bản trước. |

Các alert trong Prometheus (`p95 > 1s` trong 2 phút, `error > 5%` trong 1 phút) đặt lỏng hơn SLO. Alert dùng để báo động khi hỏng nặng. SLO là mục tiêu theo dõi theo thời gian.

---

## 2. Benchmark hiệu năng (develop, `load_test.py`)

### 2.1 Concurrency vs latency (agent v2)

`python load_test.py --url http://localhost:8002 --requests 300 --concurrency <c> --out reports/load_v2_c<c>.json`

| Concurrency | RPS | p50 (ms) | p95 (ms) | p99 (ms) | Error rate | SLO |
|---|---|---|---|---|---|---|
| 1 | 4.41 | 187.2 | 217.3 | 1691.3 | 1.67% | ✅ PASS |
| 10 | 47.35 | 187.9 | 218.2 | 1675.2 | 2.33% | ❌ FAIL (error rate) |
| 50 | 107.31 | 197.1 | 262.2 | 1705.9 | 2.00% | ✅ PASS |
| 100 | 95.91 | 308.5 | 2518.4 | 2777.7 | 1.00% | ❌ FAIL (p95) |

**Nhận xét:**
- **RPS chỉ tăng tuyến tính ở mức thấp.** Theo định luật Little, RPS ≈ concurrency / latency trung bình. Ở c=1 là 1 / 0.229 s ≈ 4.4, ở c=10 là 10 / 0.209 s ≈ 48, đúng như số đo. Từ c=50, RPS chỉ còn 107 (lý thuyết khoảng 205). Ở c=100, RPS giảm xuống 95.9 trong khi p50 tăng lên 308 ms và p95 lên 2518 ms.
- **Nguyên nhân:** agent chạy một process uvicorn (một event loop). Khi số request đồng thời vượt khả năng xử lý của loop đó (serialize JSON, metrics, tạo response), request phải xếp hàng. Thời gian xếp hàng cộng thẳng vào latency, nên RPS chững lại và latency tăng vọt. Muốn tăng tiếp thì phải thêm worker hoặc instance.
- **c=10 FAIL vì error rate 2.33% là do ngẫu nhiên, không phải do tải.** Lỗi đến từ `MOCK_ERROR_RATE` ngẫu nhiên khoảng 1%. Với 300 request, 7 lỗi đã vượt ngưỡng 2%. Cần chạy nhiều request hơn (hoặc `--duration`) để kết luận về error rate.

### 2.2 Tail latency

`MOCK_SLOW_RATE=<x>` cho agent v2, rồi `python load_test.py --url http://localhost:8002 --requests 300 --concurrency 20 --out reports/load_v2_slow_<x>.json`

| `MOCK_SLOW_RATE` | avg (ms) | p95 (ms) | p99 (ms) |
|---|---|---|---|
| 0 | 187.2 | 215.9 | 227.8 |
| 0.03 (mặc định) | 234.0 | 219.6 | 1693.7 |
| 0.1 | 322.8 | 1697.2 | 1712.3 |

**Nhận xét:**
- **Với 3% request chậm:** avg chỉ tăng 25% (187 → 234 ms) và p95 gần như không đổi, nhưng **p99 tăng 7.4 lần** (228 → 1694 ms).
- **Với 10% request chậm** (vượt mức 5%): **p95 nhảy từ 216 lên 1697 ms**, trong khi avg mới tăng 72%.
- **Percentile nhạy nhất với request chậm.** Avg pha loãng nhóm chậm vào số đông, nên dashboard chỉ nhìn avg (322 ms) vẫn thấy "ổn" trong khi cứ 10 người dùng có 1 người phải chờ 1.7 s. Vì vậy SLO đặt theo p95/p99: nó trả lời câu hỏi "người dùng tệ nhất trải nghiệm thế nào", điều mà avg che mất.

---

## 3. Benchmark chất lượng (develop, `eval/run_eval.py`)

| Chỉ số | Agent v1 | Agent v2 | Agent v2 (sau khi sửa KB) |
|---|---|---|---|
| Accuracy | 4.3% (1/23) | 91.3% (21/23) | 100.0% (23/23) |
| Avg tokens / câu | 58.3 | 108.8 | 116.8 |
| Tổng cost (USD) | 0.000420 | 0.000758 | 0.000818 |
| Cost / câu đúng (USD) | 0.00042015 | 0.00003607 | 0.00003556 |
| Quality gate | FAIL | PASS | PASS (`--min-accuracy 1.0`, 0 regression so với `eval_v2.json`) |

File: `reports/eval_v1.json`, `reports/eval_v2.json`, `reports/eval_v2_fixed.json`.

**Những câu v2 trả lời sai ban đầu và cách sửa:**

| ID | Keyword bị thiếu | Đã sửa gì |
|---|---|---|
| `security-02` (JWT khác gì API key?) | `token`, `hết hạn`, `chữ ký` (score 0.00) | KB không có tài liệu nào được kích hoạt bởi "jwt" hay "api key", nên agent trả lời chung chung. Thêm entry trigger `["jwt", "api key", "xác thực"]`, nội dung nói JWT là token tự chứa thông tin, có thời điểm hết hạn (`exp`) và chữ ký số. |
| `scaling-03` (Kubernetes HPA scale theo chỉ số nào?) | `cpu`, `memory`, `custom metrics` (score 0.00) | Thêm entry trigger `["hpa", "kubernetes", "autoscal"]`, nội dung nói HPA scale theo CPU, memory hoặc custom metrics. |

Trước khi thêm, đã kiểm tra các trigger mới chỉ khớp đúng 2 câu này trong `golden_dataset.jsonl`, để không "cướp" retrieval của câu khác. Kết quả eval cuối: 2 câu cải thiện, 0 regression. Sửa trong `develop/utils/mock_llm.py` và chép y hệt sang `production/utils/mock_llm.py`. Không sửa `golden_dataset.jsonl`.

**Trade-off chất lượng / chi phí / latency giữa v1 và v2:**
- **Chi phí:** v2 tốn gần gấp đôi token mỗi câu (58.3 → 108.8) vì prompt có thêm context từ retrieval, tổng cost tăng 80%.
- **Chất lượng:** đổi lại accuracy tăng từ 4.3% lên 91.3%. **Cost cho mỗi câu trả lời đúng rẻ hơn khoảng 11.6 lần** (0.000420 → 0.0000361 USD). Chỉ số "cost / câu đúng" mới cho thấy v2 thực ra rẻ hơn, vì câu trả lời sai thì có rẻ cũng vô ích.
- **Latency:** p50 tăng nhẹ (174 → 201 ms), chủ yếu do bước retrieval khoảng 20 ms. p95 1536 ms của lần eval v2 đầu là do vài câu dính request LLM chậm ngẫu nhiên (`scaling-01`, `scaling-02` khoảng 1.7 s), không phải do bản chất v2. Lần eval sau khi sửa, p95 chỉ còn 218 ms.
- **Sau khi sửa KB:** thêm 8 token mỗi câu (108.8 → 116.8), cost / câu đúng còn giảm thêm.

**Quality gate trong CI:**

Chạy eval v1 với baseline là v2 (`python eval/run_eval.py --url http://localhost:8001 --baseline reports/eval_v2.json`) cho kết quả accuracy 4.3%, **20 câu regression**, `Quality gate ❌ FAIL`, **exit code 1**. Bản v2 sau khi sửa trả **exit code 0**. CI chỉ cần chạy lệnh này: exit code khác 0 thì job fail, và branch protection ("require status checks to pass") sẽ chặn merge.

```yaml
# .github/workflows/eval.yml
name: eval-quality-gate
on: [pull_request]
jobs:
  eval:
    runs-on: ubuntu-latest
    defaults:
      run:
        working-directory: 06-lab-complete/benchmark-observability/develop
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with: { python-version: "3.11" }
      - run: pip install -r requirements.txt
      - name: Start agent v2
        run: |
          AGENT_VERSION=v2 MOCK_ERROR_RATE=0 PORT=8002 python app.py &
          sleep 3
      - name: Quality gate (fail = block merge)
        run: python eval/run_eval.py --url http://localhost:8002 --min-accuracy 1.0 --baseline reports/eval_v2_fixed.json
```

---

## 4. Observability stack (production)

Stack chạy bằng `docker compose -p k5-day14-observability up -d --build`. Tải nền: Locust headless 30 user (`-u 30 -r 5`).

> Ghi chú: `production/Dockerfile` ban đầu không chạy được (container agent restart liên tục với `ModuleNotFoundError: No module named 'uvicorn'`). Nguyên nhân: thư viện được copy vào `/home/agent/.local` nhưng user `agent` được tạo với `useradd -d /app`, nên Python tìm thư viện `--user` ở `/app/.local`. Đã thêm `ENV PYTHONUSERBASE=/home/agent/.local`.

### 4.1 Screenshot

- [x] Dashboard Grafana khi đang có tải: [screenshots/grafana-dashboard.png](screenshots/grafana-dashboard.png)
- [x] Một trace chậm trong Jaeger: [screenshots/jaeger-slow-trace.png](screenshots/jaeger-slow-trace.png)
- [x] Một trace lỗi trong Jaeger (có event `exception`): [screenshots/jaeger-error-trace.png](screenshots/jaeger-error-trace.png)
- [x] Trang Alerts của Prometheus với 2 alert đang **firing**: [screenshots/prometheus-alert-firing.png](screenshots/prometheus-alert-firing.png)

Ảnh chụp bằng Chromium headless (Playwright) chạy trong Docker cùng network với stack.

**Exercise 7.4: đọc dashboard** (số lấy từ Prometheus API sau khoảng 90 giây tải 30 user, 2 instance):

1. **p95 ≈ 291 ms, avg ≈ 222 ms, p99 ≈ 1774 ms.** p95 và avg gần nhau vì phần lớn request nhanh như nhau. Khoảng cách thật nằm ở p99: khoảng 1% request (nhóm `MOCK_SLOW_RATE` 3%) chậm gấp 8 lần avg. Tail latency như vậy avg không thể hiện ra.
2. **Nginx chia đều.** Requests/s theo instance là 9.12 và 9.01 req/s (round-robin).
3. **Input tokens/s (1408) lớn hơn output tokens/s (744)** vì agent v2 nhét tài liệu tìm được và system prompt vào prompt. Mỗi câu hỏi ngắn thành một prompt dài, còn câu trả lời thì ngắn.
4. **`curl http://localhost:8080/metrics` trả `404`.** Nginx chỉ proxy các route của API ra ngoài. `/metrics` để Prometheus scrape trực tiếp từng instance trong network nội bộ. Nếu public ra ngoài, ai cũng đọc được thông tin vận hành (route, số lỗi, chi phí, version), đồng thời mở thêm bề mặt tấn công.

Phát hiện thêm: ngay ở tải nền 30 user, `LLMCostBurnRateHigh` **đã firing** vì chi phí ước tính khoảng **$3.90/giờ**, vượt ngưỡng $2/giờ của rule. Ngưỡng này thấp hơn mức chi tiêu bình thường của chính tải lab, nên alert sẽ kêu liên tục và mất tác dụng. Production cần đặt ngưỡng theo budget thật và theo baseline tải.

### 4.2 Thí nghiệm "phá hệ thống"

Cách đo: đổi biến môi trường rồi `docker compose up -d --no-deps --scale agent=2 agent` để tạo lại agent. Mốc 0 là lúc lệnh hoàn tất. Prometheus được hỏi mỗi 5 giây (`evaluation_interval: 5s`), nên sai số khoảng ±5 giây. A và B được áp dụng **cùng lúc**.

| # | Thay đổi | Alert nào firing | Thời gian từ lúc đổi → firing | Panel nào phản ánh rõ nhất |
|---|---|---|---|---|
| A | `MOCK_ERROR_RATE=0.2` | `AgentHighErrorRate` (giá trị 0.197 = 19.7%) | pending +27 s, **firing +92 s** | Error rate (Golden Signals), Requests/s theo status code (503 tăng) |
| B | `MOCK_SLOW_RATE=0.3` | `AgentHighLatencyP95` (p95 1.89 s) | pending +27 s, **firing +146 s** | Latency p50/p95/p99. p95/p99 vọt lên khoảng 1.9 s, avg tăng ít hơn |
| C | `LLM_MODEL=mock-llm-large` | `LLMCostBurnRateHigh` | pending +25 s, **firing +145 s** | Cost burn rate: $1.67/giờ → $33.77/giờ (rate 1 phút), khoảng 20 lần. LLM latency p95: 198 → 494 ms |
| D | `docker pause k5-day14-observability-agent-2` | `AgentInstanceDown` | pending +15 s, **firing +45 s** | Instances up: 2 → 1. Error rate của agent vẫn 1.17% (xanh) |
| E | `AGENT_VERSION=v1` | **Không có** alert SLO nào trong 150 s | — | Retrieval hit ratio: 100% → không còn dữ liệu, Tokens/s (input 1173 → 646), bảng "Phiên bản đang chạy" → v1 |

Ghi chú:
- **Thời gian A, B, C khớp với cấu hình rule:** điều kiện đúng (cần cửa sổ `rate[1m]`/`[5m]` gom đủ dữ liệu xấu) cộng thời gian `for` (1 phút / 2 phút / 2 phút). D nhanh nhất vì `up == 0` đúng ngay lần scrape hỏng đầu tiên, và `for` chỉ 30 giây.
- **D: lỗi phía client không hiện trên metric agent.** Trong lúc pause, log Nginx có **28 response 504** (10:11:30–10:12:00), nhưng panel Error rate vẫn xanh. Request bị kẹt ở instance bị pause chưa bao giờ được agent xử lý xong, nên metric của agent không đếm. Cần giám sát thêm ở tầng load balancer hoặc synthetic check từ bên ngoài.
- **E: alert cost là phần sót lại từ C.** `LLMCostBurnRateHigh` vẫn firing trong lúc chạy E, nhưng đó là chi phí cao của C còn nằm trong cửa sổ `rate[5m]`. Đổi sang v1 không gây ra alert mới.
- **Alert rules đã có unit test:** `promtool test rules /p/alert_rules_test.yml` → `SUCCESS`.

**Thí nghiệm E không làm alert nào firing. Phát hiện loại sự cố này trong production bằng cách nào?**

v1 vẫn "khoẻ" về hạ tầng (error 1.19%, p95 198 ms) nhưng trả lời sai gần hết, nên metric hạ tầng không bắt được. Cần giám sát **chất lượng**:
- **Trước khi deploy:** chạy eval golden dataset làm quality gate trong CI (mục 3). Bản v1 bị chặn với exit code 1, 20 regression.
- **Khi đang chạy:**
  - Alert trên metric ứng dụng phản ánh chất lượng, ví dụ retrieval hit ratio giảm hoặc mất dữ liệu, tokens/s giảm đột ngột, `agent_info` đổi `version` ngoài lịch deploy.
  - Online eval: lấy mẫu một phần traffic thật, chấm bằng keyword hoặc LLM-as-judge, rồi đẩy accuracy thành metric có alert.
  - Theo dõi tín hiệu người dùng: tỉ lệ thumbs-down, hỏi lại.
  - Canary: so sánh chất lượng bản mới với bản cũ trước khi chuyển hết traffic.

### 4.3 Debug bằng trace

Trace chậm nhất trong lúc tải ổn định (chọn trong số trace mà thời lượng span khớp với log, xem ghi chú bên dưới):

- `trace_id`: `6fe9b63429fe390ddf1db7ac4255c3b3`
- Tổng thời gian: **1719.0 ms** (`POST /ask`, HTTP 200)
- Span chiếm nhiều thời gian nhất: **`chat mock-llm-small` (1693.3 ms, 98.5%)**. `agent.retrieve_context` chỉ 22.4 ms (1.3%). Chậm là do LLM provider, không phải code của agent. Span ghi `gen_ai.usage.input_tokens = 74`, `output_tokens = 37`.
- Dòng log tương ứng (`docker compose -p k5-day14-observability logs agent | grep 6fe9b634...`):

```json
{"ts": "2026-11-26T09:45:52.615449+00:00", "level": "INFO", "service": "observable-agent", "instance": "2d3ee87ca8a7", "event": "llm_call", "trace_id": "6fe9b63429fe390ddf1db7ac4255c3b3", "span_id": "50f99befbd21a6cc", "request_id": "478d8b34de89", "model": "mock-llm-small", "agent_version": "v2", "input_tokens": 74, "output_tokens": 37, "cost_usd": 3.3e-05, "llm_ms": 1693.4}
{"ts": "2026-11-26T09:45:52.616147+00:00", "level": "INFO", "service": "observable-agent", "instance": "2d3ee87ca8a7", "event": "http_request", "trace_id": "6fe9b63429fe390ddf1db7ac4255c3b3", "span_id": "50f99befbd21a6cc", "request_id": "478d8b34de89", "method": "POST", "route": "/ask", "status": 200, "ms": 1718.3}
```

Trace lỗi: `9c068fad4d7dd3e89f720ea395252db0` (99.9 ms, HTTP 503). Span `chat mock-llm-small` có `error.type = upstream_unavailable` và event `exception`: `utils.mock_llm.LLMError: Upstream LLM error: 503 Service Unavailable (mock)`. Log tương ứng:

```json
{"ts": "2026-11-26T09:43:27.115164+00:00", "level": "INFO", "service": "observable-agent", "instance": "2d3ee87ca8a7", "event": "llm_error", "trace_id": "9c068fad4d7dd3e89f720ea395252db0", "span_id": "65978622c0a16a90", "request_id": "3871ff04c0ae", "error": "Upstream LLM error: 503 Service Unavailable (mock)"}
{"ts": "2026-11-26T09:43:27.115649+00:00", "level": "INFO", "service": "observable-agent", "instance": "2d3ee87ca8a7", "event": "http_request", "trace_id": "9c068fad4d7dd3e89f720ea395252db0", "span_id": "65978622c0a16a90", "request_id": "3871ff04c0ae", "method": "POST", "route": "/ask", "status": 503, "ms": 99.1}
```

**Ghi chú về độ tin cậy của span:**
- Khi sắp xếp "Longest First", Jaeger hiện một số trace dài khoảng **138 giây** với thời lượng gần như giống hệt nhau, ở nhiều thời điểm và trên cả 3 instance. Trong khi đó Locust đo từ phía client thấy request lâu nhất chỉ khoảng 2.3 s.
- Đối chiếu từng trace với dòng log `http_request` cùng `trace_id`: 33/1337 trace có thời lượng span lệch log hơn 5%. Ví dụ trace `76180ba2…` có span 2809 ms nhưng log ghi 1679.9 ms.
- Span của OpenTelemetry tính bằng giờ hệ thống, còn log dùng đồng hồ đơn điệu. Vì vậy khả năng cao là giờ của máy ảo Docker Desktop bị chỉnh nhảy trong lúc request đang chạy.
- Bài học: trước khi tin "trace chậm nhất", nên đối chiếu với nguồn đo thứ hai (log, metric, client).

---

## 5. Benchmark scaling (production, Locust headless, 100 users, 2 phút)

`docker compose -p k5-day14-observability up -d --scale agent=<n>`, rồi `docker compose -p k5-day14-observability run --rm --no-deps locust ... --headless -u 100 -r 10 -t 2m --csv /mnt/results/scale_<n>`. Số liệu là hàng `POST /ask` trong `benchmark-results/scale_<n>_stats.csv`.

| Số instance | RPS | p50 (ms) | p95 (ms) | p99 (ms) | Failures |
|---|---|---|---|---|---|
| 1 | 57.83 | 200 | 330 | 1700 | 70 / 7122 (0.98%, đều là 503 của mock LLM) |
| 3 | 58.29 | 190 | 240 | 1700 | 75 / 7124 (1.05%, đều là 503 của mock LLM) |

Số instance thật trong lúc đo được kiểm tra bằng Prometheus `count(up{job="agent"}==1)`: 1 suốt lần `scale_1`, 3 suốt lần `scale_3`.

> Lần đo đầu tiên bị loại: lệnh `docker compose run` (không có `--no-deps`) tự đưa số agent về `replicas: 2` khai báo trong compose. Lần `scale_1` thực ra chạy 2 instance, lần `scale_3` cũng bị giảm về 2. Đo lại với `--no-deps` và xác nhận bằng Prometheus như trên.

**Giải thích kết quả:**
- **RPS gần như không đổi vì nút thắt nằm ở phía tạo tải.** Mỗi user Locust nghỉ `between(0.5, 2)` giây giữa các request. 100 user / (1.25 s nghỉ trung bình + khoảng 0.23 s phản hồi) ≈ 67 req/s tổng, và Locust đo được 63.6 req/s tổng (57.8 cho `/ask`). Đây là tải "vòng kín": server nhanh hơn cũng không làm user gửi nhiều hơn.
- **1 instance chưa quá tải.** Trong lúc đo `scale_1`, process agent dùng khoảng 0.21 core trên giới hạn 0.5. Với 3 instance, mỗi cái khoảng 0.09 core.
- **p95 cải thiện nhẹ (330 → 240 ms)** vì mỗi instance phải xếp hàng ít request đồng thời hơn.
- **p99 giữ nguyên 1700 ms ở cả hai lần.** Đó là nhóm khoảng 3% lời gọi LLM chậm (`MOCK_SLOW_RATE`). Panel LLM latency cho thấy thời gian nằm ở LLM provider, không phải ở agent. Thêm instance không làm LLM nhanh hơn, nên **nút thắt của tail latency là LLM**. Muốn giảm phải đặt timeout + retry/hedging, cache câu trả lời, hoặc chọn model/provider nhanh hơn.
- Muốn thấy lợi ích của scale ngang thì phải tăng tải tới khi 1 instance bão hoà, ví dụ nhiều user hơn hoặc `wait_time` ngắn hơn.

---

## 6. Kết luận

- 3 điều học được về benchmark & observability:
  1. **Average nói dối, percentile thì không.** Chỉ 3% request chậm đã đẩy p99 lên 7 lần trong khi avg tăng 25%. SLO, alert và dashboard phải dựa trên p95/p99.
  2. **Metric hạ tầng xanh không có nghĩa là người dùng ổn.** Thí nghiệm E (v1 trả lời sai gần hết) không làm alert nào kêu. Thí nghiệm D có 28 lỗi 504 ở Nginx mà panel error của agent vẫn xanh. Cần eval chất lượng trong CI và giám sát ở nhiều tầng (LB, synthetic, chất lượng câu trả lời).
  3. **Số đo phải được kiểm tra chéo.** Lần benchmark scaling đầu đo sai số instance vì `docker compose run`. Trace "chậm nhất" 138 giây là do đồng hồ VM nhảy. Cả hai chỉ lộ ra khi đối chiếu với nguồn thứ hai (Prometheus `up`, log có `trace_id`, số đo của client).
- Nếu đưa agent này lên production thật, sẽ thêm:
  - **Metric chất lượng:** accuracy của online eval, tỉ lệ thumbs-down, retrieval hit ratio. Alert khi hit ratio giảm hoặc `agent_info{version}` đổi ngoài lịch deploy.
  - **Giám sát ngoài agent:** error rate và p95 ở tầng Nginx (504/502), synthetic check từ bên ngoài gọi `/ask` định kỳ.
  - **Cost:** alert theo budget thật (ngưỡng hiện tại $2/giờ thấp hơn cả tải nền), kèm cost theo model và theo tenant (label ít giá trị).
  - **LLM:** timeout, tỉ lệ retry, p99 latency theo model. Alert error-budget burn rate nhiều cửa sổ (1h/6h) thay cho ngưỡng cố định.
