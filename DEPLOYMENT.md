# Deployment Information

## Public URL

https://day14-agent-production-c479bab3.up.railway.app

## Platform

Railway — project `day14-agent`, environment `production`, region US West, 1 replica.

| Service | Loại | Ghi chú |
|---|---|---|
| `day14-agent` | Docker (build từ `06-lab-complete/Dockerfile`, cấu hình `06-lab-complete/railway.toml`) | Agent Part 6 |
| `Redis` | Railway Redis database (có volume) | State của rate limiter và cost guard |

## Test Commands

Đặt `BASE` là URL public và `AGENT_API_KEY` là key đã đặt trên Railway. Mỗi lệnh chỉ in mã HTTP.

```bash
BASE=https://day14-agent-production-c479bab3.up.railway.app

curl -sS -o /dev/null -w '%{http_code}\n' "$BASE/health"     # 200
curl -sS -o /dev/null -w '%{http_code}\n' "$BASE/ready"      # 200
curl -sS -o /dev/null -w '%{http_code}\n' -X POST "$BASE/ask" \
  -H 'Content-Type: application/json' -d '{"question":"Hello"}'                                  # 401
curl -sS -o /dev/null -w '%{http_code}\n' -X POST "$BASE/ask" \
  -H 'Content-Type: application/json' -H "X-API-Key: $AGENT_API_KEY" -d '{"question":"Hello"}'  # 200
```

Kết quả khi kiểm tra: `200`, `200`, `401`, `200` (ảnh: [screenshots/test.png](screenshots/test.png)).

### Health check

```bash
curl https://day14-agent-production-c479bab3.up.railway.app/health
# {"status":"ok","environment":"production","uptime_seconds":...}
```

### API test (with authentication)

```bash
curl -X POST https://day14-agent-production-c479bab3.up.railway.app/ask \
  -H "X-API-Key: YOUR_KEY" \
  -H "Content-Type: application/json" \
  -d '{"user_id": "test", "question": "Hello"}'
```

## Environment Variables Set

Đặt trên Railway (tab **Variables** của service `day14-agent`), không ghi trong code hay trong repo:

| Biến | Giá trị |
|---|---|
| `AGENT_API_KEY` | secret ngẫu nhiên (`openssl rand -hex 24`) |
| `REDIS_URL` | `${{Redis.REDIS_URL}}` — reference tới service Redis trong project |
| `ENVIRONMENT` | `production` |
| `PORT` | Railway tự cấp; app đọc qua `${PORT:-8000}` trong `CMD` của Dockerfile |

`RATE_LIMIT_PER_MINUTE` (10), `DAILY_BUDGET_USD` (1.0), `MONTHLY_BUDGET_USD` (10.0), `LOG_LEVEL` (INFO) dùng giá trị mặc định trong `app/config.py`; đổi được bằng cách đặt biến cùng tên trên Railway.

## Screenshots

- [Deployment dashboard](screenshots/dashboard.png)
- [Service running](screenshots/running.png)
- [Test results](screenshots/test.png)

## Redeploy

Chạy từ `06-lab-complete/` trong WSL2. Railway CLI build lỗi (`header key "exclude-patterns" contains value with non-printable ASCII characters`) khi upload trực tiếp từ ổ Windows (`/mnt/c/...`), nên copy sang ổ Linux của WSL rồi mới upload:

```bash
rm -rf ~/day14-deploy && cp -r . ~/day14-deploy
railway up ~/day14-deploy --path-as-root --service day14-agent
```
