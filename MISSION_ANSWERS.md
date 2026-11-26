# Day 14 Lab - Mission Answers

## Part 1: Localhost vs Production

### Exercise 1.1: Anti-patterns trong `01-localhost-vs-production/develop/app.py`

1. **Hard-code secret** (dòng 17–18): `OPENAI_API_KEY = "sk-hardcoded-..."` và `DATABASE_URL` chứa mật khẩu `password123`. Push lên GitHub là lộ ngay, và muốn đổi key phải sửa code.
2. **Ghi secret ra log** (dòng 34): `print(f"[DEBUG] Using key: {OPENAI_API_KEY}")`. Khi chạy thật, log in ra nguyên key: `[DEBUG] Using key: sk-hardcoded-fake-key-never-do-this`.
3. **`print()` thay vì logging** (dòng 33, 38): không có level, không có timestamp, không parse được bằng công cụ gom log.
4. **Config cứng trong code** (dòng 21–22): `DEBUG = True`, `MAX_TOKENS = 500`, không đọc từ biến môi trường. `import os` có nhưng không dùng.
5. **Không có health check**: gọi `GET /health` trả **404**, nên platform không biết agent còn sống để restart.
6. **Bind `host="localhost"`** (dòng 51): trong container chỉ nhận kết nối từ chính container, từ ngoài không gọi vào được.
7. **Port cứng 8000** (dòng 52): bỏ qua biến `PORT` mà Railway/Render cấp.
8. **`reload=True`** (dòng 53): chế độ dev theo dõi file và tự restart, tốn tài nguyên và không ổn định khi chạy production.
9. **Không xử lý shutdown**: không có lifespan hay dọn dẹp tài nguyên khi nhận SIGTERM.
10. **Không validate input**: `question` nhận qua query string. Gửi JSON body (cách client thường gọi) thì nhận **422**.

### Exercise 1.2: Chạy bản develop

```text
$ curl -i -X POST "http://localhost:8000/ask?question=Hello"
HTTP/1.1 200 OK
{"answer":"Agent đang hoạt động tốt! (mock response) Hỏi thêm câu hỏi đi nhé."}

$ curl -i http://localhost:8000/health
HTTP/1.1 404 Not Found
{"detail":"Not Found"}

$ curl -X POST http://localhost:8000/ask -H "Content-Type: application/json" -d '{"question":"Hello"}'
HTTP 422

--- log server:
INFO:     Uvicorn running on http://localhost:8000 (Press CTRL+C to quit)
INFO:     Started reloader process [6108] using WatchFiles
[DEBUG] Got question: Hello
[DEBUG] Using key: sk-hardcoded-fake-key-never-do-this
[DEBUG] Response: Agent đang hoạt động tốt! (mock response) Hỏi thêm câu hỏi đi nhé.
```

Chạy được, nhưng chưa sẵn sàng cho production: secret lộ trong log, không có `/health`, chỉ nghe `localhost`.

### Exercise 1.3: So sánh develop và production

Bản production chạy thật:

```text
$ curl -i -X POST http://localhost:8000/ask -H "Content-Type: application/json" -d '{"question":"Hello"}'
HTTP/1.1 200 OK
{"question":"Hello","answer":"Agent đang hoạt động tốt! ...","model":"gpt-4o-mini"}
$ curl http://localhost:8000/health
{"status":"ok","uptime_seconds":0.5,"version":"1.0.0","environment":"development","timestamp":"2026-11-26T09:14:19.687774+00:00"}
$ curl http://localhost:8000/ready
{"ready":true}
$ kill -TERM <pid>
process exited after SIGTERM
INFO:     Shutting down
INFO:     Waiting for application shutdown.
INFO:     Application shutdown complete.
```

| Feature | Develop | Production | Tại sao quan trọng? |
|---------|---------|------------|---------------------|
| Config | Hard-code trong `app.py` (key, DB URL, DEBUG) | `config.py` đọc env (`PORT`, `HOST`, `DEBUG`, `AGENT_API_KEY`...), thiếu `AGENT_API_KEY` ở production thì dừng ngay | Một image chạy được ở dev/staging/prod chỉ bằng đổi biến; secret không nằm trong git |
| Secret trong log | In nguyên API key | Chỉ log độ dài câu hỏi/câu trả lời, không log secret | Log thường được gửi sang hệ thống khác và nhiều người đọc được |
| Health check | Không có (`/health` → 404) | `/health` (liveness) + `/ready` (readiness) | Platform dùng `/health` để biết khi nào restart, load balancer dùng `/ready` để biết khi nào gửi traffic |
| Logging | `print()` | `logging` với format JSON | Log có cấu trúc thì lọc, tìm, đếm được (Loki, Datadog...) |
| Host / Port | `localhost:8000` cố định | `0.0.0.0` + `PORT` từ env | Container và cloud cần nghe mọi interface và đúng port platform cấp |
| Reload | `reload=True` luôn | Chỉ khi `DEBUG=true` | Reload là tính năng dev, tốn tài nguyên ở production |
| Shutdown | Đột ngột | Lifespan dọn dẹp + uvicorn chờ request đang chạy | Không cắt ngang request khi deploy bản mới hay scale down |
| Input | Query string, JSON → 422 | Đọc JSON body, thiếu `question` → 422 có thông báo rõ | API nhất quán với client, lỗi dễ hiểu |

**Quan sát thêm khi chạy bản production:** code có `logger.info(json.dumps(...))` nhưng log thực tế **không có dòng JSON nào**, chỉ có log của uvicorn và dòng `WARNING:root:OPENAI_API_KEY not set — using mock LLM` ở format mặc định. Lý do: `config.py` gọi `logging.warning(...)` lúc import, trước `logging.basicConfig(...)` trong `app.py`. Lần gọi đó tự cấu hình root logger với format mặc định và level WARNING, nên `basicConfig` sau đó không còn tác dụng và mọi log INFO bị bỏ. Có code log JSON chưa đủ, phải chạy thử để xem log thật.

## Part 2: Docker

### Exercise 2.1: `02-docker/develop/Dockerfile`

1. **Base image:** `python:3.11`, bản Python đầy đủ (Debian + compiler + công cụ build), nên rất nặng.
2. **Working directory:** `/app`. Mọi lệnh `COPY`/`RUN`/`CMD` sau đó chạy trong thư mục này.
3. **Vì sao `COPY requirements.txt` trước `COPY app.py`:** Docker cache theo từng layer. Requirements ít đổi, code đổi thường xuyên. Copy requirements và `pip install` trước thì sửa code chỉ build lại layer cuối, không cài lại thư viện.
4. **CMD vs ENTRYPOINT:** `CMD` là lệnh mặc định, bị thay thế khi `docker run <image> <lệnh khác>`. `ENTRYPOINT` là chương trình cố định của container, tham số của `docker run` được nối vào sau. Thường dùng `ENTRYPOINT` cho chương trình chính, `CMD` cho tham số mặc định. File này dùng `CMD ["python", "app.py"]` (exec form), nên Python là PID 1 và nhận được SIGTERM.

### Exercise 2.2: Build và chạy bản develop

```text
$ docker build -f 02-docker/develop/Dockerfile -t my-agent:develop .
$ docker run -p 8000:8000 my-agent:develop
$ curl -i -X POST "http://localhost:8000/ask?question=What%20is%20Docker%3F"
HTTP/1.1 200 OK
{"answer":"Container là cách đóng gói app để chạy ở mọi nơi. Build once, run anywhere!"}
$ curl http://localhost:8000/health
{"status":"ok","uptime_seconds":0.4,"container":true}
```

### Exercise 2.3: Multi-stage build và kích thước image

- **Stage 1 (`builder`):** từ `python:3.11-slim`, cài `gcc`, `libpq-dev` để build thư viện, rồi `pip install --user` vào `/root/.local`. Stage này chỉ dùng để build, không được deploy.
- **Stage 2 (`runtime`):** lại từ `python:3.11-slim` sạch, chỉ copy `/root/.local` (thư viện đã cài) và code. Tạo user `appuser` non-root, có `HEALTHCHECK`, chạy `uvicorn --workers 2`.
- **Vì sao nhỏ hơn:** base `slim` thay vì bản full. Compiler, header và cache apt chỉ nằm ở stage builder rồi bị bỏ. `--no-cache-dir` không giữ cache pip.

```text
$ docker images my-agent
REPOSITORY   TAG        SIZE
my-agent     advanced   240MB
my-agent     develop    1.67GB
```

- Develop: **1.67 GB** (1,667,775,971 bytes)
- Production (advanced): **240 MB** (239,815,440 bytes)
- Chênh lệch: production nhỏ hơn **85.6%** (240 MB chỉ bằng 14.4% của 1.67 GB)

### Exercise 2.4: Docker Compose stack

```text
                     host :80 / :443
                            │
                    ┌───────▼────────┐
  Client ──HTTP──▶  │  nginx:alpine  │  reverse proxy, rate limit 10 r/s/IP, security headers
                    └───────┬────────┘
                            │ proxy_pass http://agent:8000
                    ┌───────▼────────┐
                    │     agent      │  build từ 02-docker/production/Dockerfile (target runtime)
                    └───┬────────┬───┘
       REDIS_URL        │        │        QDRANT_URL
   redis://redis:6379   │        │   http://qdrant:6333
              ┌─────────▼──┐  ┌──▼───────────────┐
              │   redis    │  │      qdrant      │
              │ 7-alpine   │  │     v1.9.0       │
              └────────────┘  └──────────────────┘
        (tất cả trong network bridge "internal"; chỉ nginx mở port ra host)
```

- **Các service được start:** `agent`, `redis`, `qdrant`, `nginx`.
- **Cách giao tiếp:** các service gọi nhau bằng tên service qua DNS nội bộ của network `internal`. Agent chỉ start khi redis và qdrant đã healthy (`depends_on: condition: service_healthy`). Agent không mở port ra ngoài, mọi request phải đi qua nginx.

```text
$ docker compose -p k5-day14-docker up -d --build
$ docker compose -p k5-day14-docker ps
SERVICE   STATUS                    PORTS
agent     Up 7 seconds (healthy)    8000/tcp
nginx     Up 6 seconds              0.0.0.0:80->80/tcp, 0.0.0.0:443->443/tcp
qdrant    Up 17 seconds (healthy)   6333-6334/tcp
redis     Up 17 seconds (healthy)   6379/tcp

$ curl -i http://localhost/health
HTTP/1.1 200 OK
Server: nginx
X-Frame-Options: DENY
X-Content-Type-Options: nosniff
{"status":"ok","uptime_seconds":5.0,"version":"2.0.0","timestamp":"2026-11-26T09:17:19.418770"}

$ curl -i -X POST http://localhost/ask -H "Content-Type: application/json" -d '{"question":"Explain microservices"}'
HTTP/1.1 200 OK
Server: nginx
{"answer":"Đây là câu trả lời từ AI agent (mock). Trong production, đây sẽ là response từ OpenAI/Anthropic."}
```

Header `Server: nginx` và `X-Frame-Options` cho thấy request đi qua nginx rồi mới tới agent. Hai điểm quan sát thêm:
- `main.py` nhận `REDIS_URL`, `QDRANT_URL` nhưng chưa dùng tới, nên redis và qdrant trong stack này mới chỉ là hạ tầng chờ sẵn.
- Dòng log của agent `{"time":...,"msg":"{"event": "request", "q_len": 21}"}` **không phải JSON hợp lệ**, vì JSON bị nhét vào trong một chuỗi JSON khác mà không escape dấu nháy.

## Part 3: Cloud Deployment

### Exercise 3.1: Railway deployment (deploy agent Part 6)

- URL: https://day14-agent-production-c479bab3.up.railway.app
- Chi tiết, lệnh test, biến môi trường: [DEPLOYMENT.md](DEPLOYMENT.md)
- 4 lệnh tự kiểm CP6: `/health` → 200, `/ready` → 200, `/ask` không key → 401, `/ask` có key → 200
- Screenshots: [dashboard](screenshots/dashboard.png) · [running](screenshots/running.png) · [test](screenshots/test.png)

### So sánh `railway.toml` và `render.yaml`

Hai file trong `06-lab-complete/` cùng deploy một agent, nhưng khác phạm vi:

| | `railway.toml` | `render.yaml` |
|---|---|---|
| Định dạng | TOML, cấu hình cho **một service** | YAML Blueprint, khai báo **cả stack** (IaC) |
| Redis | Không khai báo; tạo Redis trên dashboard, nối bằng biến `REDIS_URL=${{Redis.REDIS_URL}}` | Khai báo luôn service `type: keyvalue`, `REDIS_URL` lấy qua `fromService ... property: connectionString` |
| Secret | Đặt tay trên dashboard/CLI (`AGENT_API_KEY`) | `generateValue: true` để Render tự sinh key, không ghi giá trị trong file |
| Build | `builder = "DOCKERFILE"`, đường dẫn tính từ thư mục được upload (`railway up` trong `06-lab-complete/`) | `runtime: docker`, `dockerfilePath`/`dockerContext` tính từ **gốc repo** vì Render build từ GitHub |
| Health check | `healthcheckPath = "/health"` + `healthcheckTimeout` | `healthCheckPath: /health` |
| Restart | `restartPolicyType = "ON_FAILURE"`, tối đa 3 lần | Không khai báo, Render tự quản lý |
| Plan / region | Chọn trên dashboard | Ghi trong file: `plan: free`, `region: singapore` |
| Cách deploy | Đẩy code từ máy bằng CLI (`railway up`) | Render kéo code từ GitHub (New → Blueprint), tự deploy lại khi push |

**Vì sao khác:** Railway thiên về CLI + dashboard. File chỉ mô tả cách build và chạy một service, còn database và biến thì quản lý trên giao diện project. Render Blueprint là Infrastructure as Code: một file mô tả đủ service, database, liên kết giữa chúng và cách sinh secret, nên tạo lại nguyên stack chỉ bằng một lần trỏ vào repo.

### Exercise 3.3: Pipeline CI/CD Cloud Run

`cloudbuild.yaml` chạy 4 bước nối tiếp nhau (mỗi bước `waitFor` bước trước), kích hoạt khi push lên `main`:

1. **test**: trong image `python:3.11-slim`, cài `requirements.txt` + `pytest` rồi chạy `pytest tests/`. Test fail thì pipeline dừng, không build.
2. **build**: `docker build` gắn 2 tag `ai-agent:$COMMIT_SHA` và `ai-agent:latest`, dùng `--cache-from` image `latest` để tái dùng layer.
3. **push**: đẩy cả 2 tag lên Container Registry `gcr.io/$PROJECT_ID`.
4. **deploy**: `gcloud run deploy` image tag `$COMMIT_SHA` (mỗi commit một image cố định, dễ rollback) lên region `asia-southeast1`, 1–10 instance, 512Mi/1 CPU, `ENVIRONMENT=production`, secret lấy từ Secret Manager.

`service.yaml` mô tả cùng service đó dạng khai báo: mỗi instance nhận tối đa 80 request đồng thời, `minScale: 1` để tránh cold start, liveness probe `/health`, startup probe `/ready`, `AGENT_API_KEY` lấy từ Secret Manager. Hai file chưa khớp hẳn: `service.yaml` dùng tag `:latest` và có `AGENT_API_KEY`, còn bước deploy trong pipeline dùng `:$COMMIT_SHA` và chỉ truyền `OPENAI_API_KEY`.

## Part 4: API Security

### Exercise 4.1: API key (`04-api-gateway/develop`, chạy với `AGENT_API_KEY=secret-key-123`)

- **Check ở đâu:** hàm `verify_api_key` đọc header `X-API-Key` qua `APIKeyHeader(name="X-API-Key", auto_error=False)` và được gắn vào `/ask` bằng `Depends(verify_api_key)`. `/` và `/health` không cần key.
- **Sai key:** thiếu header thì **401** "Missing API key", có header nhưng sai thì **403** "Invalid API key".
- **Rotate key:** key đọc một lần từ biến `AGENT_API_KEY` lúc import, nên đổi biến trên platform rồi restart/redeploy. Để không làm gián đoạn client, nên cho phép tạm thời 2 key (cũ + mới), đổi client sang key mới, rồi mới bỏ key cũ.

```text
$ curl -i -X POST http://localhost:8000/ask -H "Content-Type: application/json" -d '{"question":"Hello"}'
HTTP/1.1 401 Unauthorized
{"detail":"Missing API key. Include header: X-API-Key: <your-key>"}

$ curl -i -X POST http://localhost:8000/ask -H "X-API-Key: wrong-key" -H "Content-Type: application/json" -d '{"question":"Hello"}'
HTTP/1.1 403 Forbidden
{"detail":"Invalid API key."}

$ curl -i -X POST http://localhost:8000/ask -H "X-API-Key: secret-key-123" -H "Content-Type: application/json" -d '{"question":"Hello"}'
HTTP/1.1 200 OK
{"question":"Hello","answer":"Agent đang hoạt động tốt! (mock response) Hỏi thêm câu hỏi đi nhé."}
```

### Exercise 4.2: JWT (`04-api-gateway/production`)

**Luồng JWT:**
1. `POST /auth/token` với username/password. `authenticate_user` kiểm tra với `DEMO_USERS`.
2. `create_token` ký token **HS256** bằng `JWT_SECRET`, payload gồm `sub` (username), `role`, `iat`, `exp` (hết hạn sau 60 phút).
3. Client gửi `Authorization: Bearer <token>`.
4. `verify_token` kiểm chữ ký và hạn, rồi lấy ra username/role. Không cần tra database mỗi request (stateless).

Lỗi: thiếu token trả 401, token hết hạn trả 401, token sai chữ ký trả 403.

```text
$ curl -i -X POST http://localhost:8000/auth/token -H "Content-Type: application/json" -d '{"username":"student","password":"demo123"}'
HTTP/1.1 200 OK
{"access_token":"<TOKEN_DA_CHE>","token_type":"bearer","expires_in_minutes":60,"hint":"Include in header: Authorization: Bearer <DA_CHE>..."}

$ curl -i -X POST http://localhost:8000/ask -H "Content-Type: application/json" -d '{"question":"Explain JWT"}'
HTTP/1.1 401 Unauthorized
{"detail":"Authentication required. Include: Authorization: Bearer <token>"}

$ curl -i -X POST http://localhost:8000/ask -H "Authorization: Bearer <TOKEN_DA_CHE>" -H "Content-Type: application/json" -d '{"question":"Explain JWT"}'
HTTP/1.1 200 OK
{"question":"Explain JWT","answer":"Tôi là AI agent được deploy lên cloud. Câu hỏi của bạn đã được nhận.","usage":{"requests_remaining":9,"budget_remaining_usd":1.9e-05}}
```

Điểm yếu trong code mẫu: `JWT_SECRET` có giá trị mặc định ghi cứng (`"super-secret-change-in-production-please"`), mật khẩu demo lưu dạng plain text. Production phải đặt secret qua env và hash mật khẩu.

### Exercise 4.3: Rate limiting

- **Thuật toán:** sliding window. Docstring ghi "Sliding Window Counter", nhưng code thực chất là **sliding window log**: mỗi user một `deque` lưu timestamp từng request, bỏ các timestamp cũ hơn 60 giây, đủ `max_requests` thì trả 429.
- **Giới hạn:** user thường (`student`) **10 request/60 giây**, admin (`teacher`) 100 request/60 giây.
- **Bypass cho admin:** `/ask` chọn `rate_limiter_admin` khi `role == "admin"`, tức admin có hạn mức riêng cao hơn chứ không bypass hẳn. Muốn bypass hoàn toàn thì bỏ qua `limiter.check()` khi role là admin.
- **Hạn chế:** state nằm trong RAM (`defaultdict(deque)`), nên mỗi worker/instance đếm riêng và mất khi restart. Agent Part 6 đã chuyển state này sang Redis.

```text
$ for i in {1..15}; do curl -i -X POST http://localhost:8000/ask -H "Authorization: Bearer <TOKEN_DA_CHE>" -H "Content-Type: application/json" -d '{"question":"Test '$i'"}'; done
req  1: HTTP/1.1 200 OK
...
req  9: HTTP/1.1 200 OK
req 10: HTTP/1.1 429 Too Many Requests
...
req 15: HTTP/1.1 429 Too Many Requests

--- response đầy đủ của request 15:
HTTP/1.1 429 Too Many Requests
x-ratelimit-limit: 10
x-ratelimit-remaining: 0
retry-after: 59
{"detail":{"error":"Rate limit exceeded","limit":10,"window_seconds":60,"retry_after_seconds":59}}
```

Token đã dùng 1 request ở bước 4.2, nên trong vòng lặp chỉ 9 request đầu qua. Tổng cộng 10 request thành công, request thứ 11 bị **429**, có header `Retry-After` báo chờ 59 giây.

**Lỗi phát hiện khi chạy:** response `/ask` báo `"budget_remaining_usd": 1.9e-05`, trong khi `GET /me/usage` báo `"budget_remaining_usd": 0.999804`. Trong `app.py`, trường này đang trả `usage.total_cost_usd` (số **đã dùng**) thay vì số còn lại.

### Exercise 4.4: Cost guard

Cài đặt theo đúng yêu cầu: mỗi user $10/tháng, lưu trong Redis, tự reset đầu tháng.

```python
import os
from datetime import datetime, timezone

import redis

r = redis.from_url(os.getenv("REDIS_URL", "redis://localhost:6379/0"), decode_responses=True)
MONTHLY_BUDGET_USD = float(os.getenv("MONTHLY_BUDGET_USD", "10"))


def check_budget(user_id: str, estimated_cost: float) -> bool:
    """True nếu còn budget (và đã giữ chỗ estimated_cost), False nếu vượt $10/tháng."""
    month_key = datetime.now(timezone.utc).strftime("%Y-%m")   # key mới mỗi tháng = tự reset
    key = f"budget:{user_id}:{month_key}"
    new_total = r.incrbyfloat(key, estimated_cost)             # cộng atomic, không race giữa instance
    r.expire(key, 32 * 24 * 3600)                              # tự xoá sau khi hết tháng
    if new_total > MONTHLY_BUDGET_USD:
        r.incrbyfloat(key, -estimated_cost)                    # hoàn lại phần vừa cộng
        return False
    return True
```

**Cách làm:**
- **Mỗi tháng một key** (`budget:<user>:YYYY-MM`, tính theo UTC). Sang tháng mới thì key mới bắt đầu từ 0, không cần cron reset. TTL 32 ngày để key cũ tự xoá.
- **Cộng trước, kiểm tra sau.** Bản Solution trong CODE_LAB đọc (`GET`) rồi mới cộng (`INCRBYFLOAT`). Khi nhiều instance cùng xử lý một user, hai request có thể cùng đọc thấy còn budget và cùng vượt. `INCRBYFLOAT` là lệnh atomic của Redis, nên cộng trước rồi so kết quả thì luôn đúng. Nếu vượt thì hoàn lại phần vừa cộng.

Chạy thử với Redis thật:

```text
alice 4 x $3.00 -> [True, True, True, False]
alice da dung   -> 9
bob   1 x $3.00 -> True (budget rieng tung user)
TTL key alice   -> 2764800 giay
```

Trong agent Part 6 (`06-lab-complete/app/cost_guard.py`), cost guard tính chi phí thật theo token sau mỗi lần gọi LLM. Cộng dồn theo ngày và theo tháng trong Redis, vượt `DAILY_BUDGET_USD` hoặc `MONTHLY_BUDGET_USD` thì trả **402**. `check_production_ready.py` đã kiểm tra tiêu chí này: "hết budget → 402".

## Part 5: Scaling & Reliability

### Exercise 5.1: Health và readiness (`05-scaling-reliability/develop`)

- **`/health` (liveness):** process còn sống không. Trả `status`, `uptime`, `version` và kiểm tra bộ nhớ bằng `psutil` (trên 90% thì `degraded`). Platform dùng để quyết định restart container.
- **`/ready` (readiness):** sẵn sàng nhận traffic chưa. Trả 503 khi `_is_ready = False`, tức lúc đang khởi động hoặc đang tắt. Load balancer dùng để quyết định có gửi request vào instance này không.

```text
$ curl http://localhost:8000/health
{"status":"ok","uptime_seconds":0.3,"version":"1.0.0","environment":"development","timestamp":"2026-11-26T09:18:46.901128+00:00","checks":{"memory":{"status":"ok","used_percent":19.2}}}  [HTTP 200]
$ curl http://localhost:8000/ready
{"ready":true,"in_flight_requests":1}  [HTTP 200]
```

Vì sao tách hai endpoint: Redis/DB chết thì instance **không nên nhận traffic** (`/ready` → 503), nhưng **không nên bị restart** (`/health` vẫn 200), vì restart không sửa được Redis. Agent Part 6 làm đúng như vậy: `/ready` ping Redis, `/health` không phụ thuộc Redis.

### Exercise 5.2: Graceful shutdown

Gửi một request rồi gửi SIGTERM ngay sau 0.05 giây:

```text
$ curl -X POST "http://localhost:8000/ask?question=Long%20task" &   # rồi ngay lập tức: kill -TERM $PID
response cua request dang chay: {"answer":"Tôi là AI agent được deploy lên cloud. Câu hỏi của bạn đã được nhận."}  [HTTP 200]
process thoat voi exit code 0 sau 3.13s
--- log server:
INFO:     Shutting down
INFO:     127.0.0.1:51740 - "POST /ask?question=Long%20task HTTP/1.1" 200 OK
INFO:     Waiting for application shutdown.
2026-11-26 16:18:50,037 INFO 🔄 Graceful shutdown initiated...
2026-11-26 16:18:50,038 INFO ✅ Shutdown complete
INFO:     Application shutdown complete.
INFO:     Finished server process [6378]
2026-11-26 16:18:50,038 INFO Received signal 15 — uvicorn will handle graceful shutdown
```

- **Request đang chạy vẫn hoàn thành (200)**, process thoát với exit code 0.
- Thứ tự trong log cho thấy cách làm: uvicorn nhận SIGTERM, ngừng nhận kết nối mới (`Shutting down`), chờ request đang chạy trả xong (`POST /ask ... 200`), rồi mới chạy phần shutdown của lifespan.
- Dòng `Received signal 15` của handler tự viết (`signal.signal(SIGTERM, handle_sigterm)`) xuất hiện **sau cùng**. Lý do: trong lúc chạy, uvicorn tạm thay handler này bằng handler của nó, và chỉ gọi lại handler cũ khi đã tắt xong. Vì vậy dọn dẹp tài nguyên nên đặt trong lifespan (agent Part 6 làm vậy), không đặt trong signal handler.

### Exercise 5.3: Stateless design (`05-scaling-reliability/production/app.py`)

- Session và lịch sử hội thoại lưu trong Redis: `save_session` dùng `SETEX session:<id>` với TTL 3600 giây, `append_to_history` đọc, thêm tin nhắn, giữ tối đa 20 tin rồi ghi lại.
- Mọi instance đọc cùng một Redis, nên request tiếp theo của user rơi vào instance nào cũng thấy đủ lịch sử. Nếu để trong RAM (`conversation_history = {}`), mỗi instance có một bản riêng và lịch sử bị mất khi request đổi instance hoặc instance restart.
- Lưu ý: khi không kết nối được Redis, code tự chuyển sang `_memory_store` trong RAM, tức quay lại đúng vấn đề stateful. Khi chạy nhiều instance, nên báo lỗi (`/ready` → 503) thay vì âm thầm chuyển sang RAM.
- Agent Part 6 cũng stateless: rate limit và chi phí lưu trong Redis. Script chấm kiểm tra bằng cách restart agent và vẫn bị 429.

### Exercise 5.4: Load balancing (3 instance sau Nginx)

```text
$ docker compose -p k5-day14-scaling up -d --build --scale agent=3
NAME                       STATUS                   PORTS
k5-day14-scaling-agent-1   Up (healthy)             8000/tcp
k5-day14-scaling-agent-2   Up (healthy)             8000/tcp
k5-day14-scaling-agent-3   Up (healthy)             8000/tcp
k5-day14-scaling-nginx-1   Up                       0.0.0.0:8080->80/tcp
k5-day14-scaling-redis-1   Up (healthy)             6379/tcp

$ for i in {1..10}; do curl -X POST http://localhost:8080/chat -H "Content-Type: application/json" -d '{"question":"Request '$i'"}'; done
req 1 -> served_by instance-fdc726 | storage redis
req 2 -> served_by instance-04fbb2 | storage redis
req 3 -> served_by instance-fdc726 | storage redis
req 4 -> served_by instance-e40f66 | storage redis
req 5 -> served_by instance-04fbb2 | storage redis
req 6 -> served_by instance-fdc726 | storage redis
req 7 -> served_by instance-e40f66 | storage redis
req 8 -> served_by instance-04fbb2 | storage redis
req 9 -> served_by instance-fdc726 | storage redis
req 10 -> served_by instance-e40f66 | storage redis
```

10 request được chia cho cả 3 instance (4 / 3 / 3). Nginx resolve tên `agent` ra địa chỉ của cả 3 container và gửi request lần lượt vào từng cái (round-robin).

### Exercise 5.5: Test stateless

```text
$ python test_stateless.py
Session ID: b622c00d-3296-42d3-84c4-159325daea78
Request 1: [instance-04fbb2]   Q: What is Docker?
Request 2: [instance-fdc726]   Q: Why do we need containers?
Request 3: [instance-e40f66]   Q: What is Kubernetes?
Request 4: [instance-04fbb2]   Q: How does load balancing work?
Request 5: [instance-fdc726]   Q: What is Redis used for?
------------------------------------------------------------
Total requests: 5
Instances used: {'instance-fdc726', 'instance-04fbb2', 'instance-e40f66'}
✅ All requests served despite different instances!
--- Conversation History ---
Total messages: 10
✅ Session history preserved across all instances via Redis!
```

5 câu của cùng một session đi qua cả 3 instance, lịch sử vẫn đủ **10 tin** (5 câu hỏi + 5 câu trả lời).

`test_stateless.py` không tự tắt instance nào, nên mình tự tắt một instance rồi gửi tiếp vào **cùng session**:

```text
$ docker stop k5-day14-scaling-agent-1
$ (6 request tiếp theo, cùng session_id)
req 1 -> instance-04fbb2 | [HTTP 200]
req 2 -> instance-fdc726 | [HTTP 200]
req 3 -> instance-04fbb2 | [HTTP 200]
req 4 -> instance-fdc726 | [HTTP 200]
req 5 -> instance-04fbb2 | [HTTP 200]
req 6 -> instance-fdc726 | [HTTP 200]
$ curl http://localhost:8080/chat/b622c00d-.../history
Total messages: 20

--- nginx log:
[error] upstream timed out (110: Operation timed out) while connecting to upstream ... request: "POST /chat HTTP/1.1"
```

- Instance `e40f66` đã tắt, 6 request đều 200 và được chia cho 2 instance còn lại.
- Log Nginx có một lần `upstream timed out` khi gọi vào instance đã tắt. Nhờ `proxy_next_upstream error timeout http_503`, Nginx tự thử sang instance khác nên client không thấy lỗi.
- Lịch sử vẫn còn sau khi mất một instance. `count = 20` vì code chỉ giữ 20 tin gần nhất (`history[-20:]`). Tổng đã có 22 tin, nên 2 tin cũ nhất bị cắt.

## Part 6: Final Project

Output `python check_production_ready.py` (chạy đầy đủ trong WSL2 Ubuntu 24.04, có Docker):

```text
✅ 1. Dockerfile (multi-stage, < 500 MB)
     ✅ Dockerfile tồn tại
     ✅ requirements.txt tồn tại
     ✅ Multi-stage build (≥ 2 lệnh FROM)
     ✅ Base image gọn (slim / alpine / distroless) — stage cuối dùng python:3.11-slim
     ✅ Chạy bằng user non-root
     ✅ Có HEALTHCHECK
     ✅ Docker: build image thành công — 3s
     ✅ Docker: image < 500 MB — 273 MB
     ✅ Docker: container chạy được, GET /health → 200

✅ 2. docker-compose.yml (agent + redis)
     ✅ docker-compose.yml tồn tại
     ✅ Có service agent (build từ Dockerfile) + redis — services: agent, redis — đọc bằng docker compose config
     ✅ Service agent kết nối redis (REDIS_URL + depends_on)

✅ 3. .dockerignore
     ✅ .dockerignore tồn tại và có nội dung
     ✅ .dockerignore loại trừ .env (secrets)
     ✅ .dockerignore loại trừ __pycache__, venv

✅ 4. Health check endpoint (GET /health)
     ✅ Code có route /health
     ✅ Khi chạy: GET /health → 200 — uvicorn --workers 2

✅ 5. Readiness endpoint (GET /ready)
     ✅ Code có route /ready
     ✅ Khi chạy: GET /ready → 200
     ✅ Khi chạy: Redis mất kết nối → /ready 503 (còn /health vẫn 200)

✅ 6. API Key authentication
     ✅ Code đọc header X-API-Key
     ✅ Khi chạy: thiếu / sai API key → 401
     ✅ Khi chạy: API key đúng → 200

✅ 7. Rate limiting
     ✅ Code trả HTTP 429 khi vượt giới hạn
     ✅ Khi chạy: vượt giới hạn → 429 — 429 sau 5 request thành công (RATE_LIMIT_PER_MINUTE=5)
     ✅ Khi chạy: state nằm trong Redis — restart agent vẫn bị 429

✅ 8. Cost guard
     ✅ Code trả HTTP 402 khi hết budget
     ✅ Khi chạy: hết budget → 402 — 402 ở request thứ 1

✅ 9. Config từ environment variables
     ✅ app/config.py đọc biến môi trường
     ✅ .env.example liệt kê đủ biến cấu hình
     ✅ .env nằm trong .gitignore
     ✅ Không hard-code secret trong code
     ✅ Khi chạy: agent dùng AGENT_API_KEY và RATE_LIMIT_PER_MINUTE từ env

✅ 10. Structured logging
     ✅ Code ghi log dạng JSON
     ✅ Khi chạy: mọi dòng log của app là JSON hợp lệ — 17 dòng JSON

✅ 11. Graceful shutdown
     ✅ Code xử lý SIGTERM / lifespan shutdown
     ✅ Khi chạy: SIGTERM lúc đang có request → request vẫn 200, process tự thoát — exit code 0
     ✅ Docker: `docker stop` tắt êm (exit code 0, < 10s) — exit code 0, 0.5s

✅ 12. Public URL ready (Railway / Render config)
     ✅ Có railway.toml hoặc render.yaml (không chỉ toàn comment)
     ✅ railway.toml: builder + healthcheckPath = "/health"
     ✅ render.yaml: web service + healthCheckPath /health
     ✅ render.yaml: secret không ghi thẳng giá trị (generateValue / sync: false)
     ✅ App lắng nghe theo biến PORT do platform cấp

================================================================
  📋 Checklist Deliverable
     ✅ Dockerfile (multi-stage, < 500 MB)
     ✅ docker-compose.yml (agent + redis)
     ✅ .dockerignore
     ✅ Health check endpoint (GET /health)
     ✅ Readiness endpoint (GET /ready)
     ✅ API Key authentication
     ✅ Rate limiting
     ✅ Cost guard
     ✅ Config từ environment variables
     ✅ Structured logging
     ✅ Graceful shutdown
     ✅ Public URL ready (Railway / Render config)
----------------------------------------------------------------
  Result: 12/12 tiêu chí đạt · 43/43 checks passed
  🎉 PASS 12/12 — PRODUCTION READY! Deploy nào!
================================================================
```

---

## AI log

| # | Dùng cho | Hỏi gì | Nhận gì | Tự sửa / tự kiểm tra thế nào |
|---|----------|--------|---------|------------------------------|
| 1 | Part 6 — toàn bộ TODO trong `06-lab-complete/` | Nhờ Claude Code (AI coding assistant) đọc `check_production_ready.py` + README Part 6 rồi hoàn thành các TODO | Code `app/config.py`, `auth.py`, `redis_client.py`, `rate_limiter.py` (sorted set + MULTI/EXEC), `cost_guard.py` (INCRBYFLOAT theo ngày/tháng), `main.py` (log JSON, /health, /ready, lifespan, xử lý lỗi không lộ stack trace); `Dockerfile` multi-stage, `docker-compose.yml`, `.dockerignore`, `.env.example`, `railway.toml`, `render.yaml` | Chạy `check_production_ready.py` trên Windows: 11/12 (Graceful ⚠️ vì Windows không gửi SIGTERM; phần `docker stop` đạt). Chạy lại trong container Linux: SIGTERM lúc đang có request → 200, exit 0. Tự chạy bản đầy đủ trong WSL2 (Ubuntu 24.04): `PASS 12/12`, image 273 MB. _(Bổ sung: phần bạn đã đọc hiểu / tự sửa)_ |
| 2 | Part 3: deploy Railway | Nhờ Claude Code tìm lỗi build `header key "exclude-patterns" contains value with non-printable ASCII characters` | Lỗi chỉ xảy ra khi `railway up` upload từ ổ Windows (`/mnt/c`); copy sang ổ Linux của WSL rồi upload thì build được | Thử nhiều lần: mọi lần upload từ `/mnt/c` đều lỗi, mọi lần từ `~/` đều build được. Kiểm tra URL bằng 4 lệnh CP6: 200/200/401/200 |
| 4 | Part 1, 2, 4, 5 | Nhờ Claude Code chạy toàn bộ ví dụ (develop/production, build image, compose stack, curl 401/403/200/429, 3 instance + `test_stateless.py`) và viết câu trả lời | Output thật của các lệnh (đã che token), số MB đo bằng `docker images`, bản nháp câu trả lời; code cost guard Exercise 4.4 chạy thử với Redis tạm | Mọi output dán trong bài lấy từ lần chạy trên máy này (WSL2 + Docker Desktop). Thêm thí nghiệm tắt 1 instance ở 5.5 vì `test_stateless.py` không tự tắt. _(Bổ sung: bạn đã đọc lại và sửa câu nào)_ |
| 5 | Part 7 | Nhờ Claude Code chạy load test, eval, sửa `KNOWLEDGE_BASE`, chạy stack observability, Locust, 5 thí nghiệm alert, chụp ảnh bằng Playwright headless, viết `BENCHMARK_REPORT.md` | `reports/*.json`, `benchmark-results/scale_*.csv`, 4 ảnh Part 7, báo cáo; sửa `production/Dockerfile` (thêm `PYTHONUSERBASE`) vì container agent không chạy được | Số trong báo cáo đọc thẳng từ JSON/CSV. Lần benchmark scaling đầu bị loại vì `docker compose run` tự đổi số replica; đo lại với `--no-deps` và xác nhận số instance bằng Prometheus. Trace chậm được đối chiếu với log cùng `trace_id`. _(Bổ sung: phần bạn đã tự kiểm tra)_ |
| 3 | Part 3: so sánh `railway.toml`/`render.yaml`, Exercise 3.3 | Nhờ Claude Code viết nháp bảng so sánh và mô tả pipeline từ `cloudbuild.yaml` + `service.yaml` | Bản nháp hai mục trong Part 3 | _(Bổ sung: bạn đã đối chiếu với file nào, sửa câu nào)_ |
