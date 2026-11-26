"""
Production AI Agent — Part 6 Final Project

Kiểm tra:
    python check_production_ready.py

Luồng xử lý POST /ask:
    X-API-Key (401) → rate limit theo key (429) → cost guard (402) → LLM → ghi chi phí
"""
import json
import logging
import sys
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Optional

from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from redis.exceptions import RedisError

from app.auth import verify_api_key
from app.config import settings
from app.cost_guard import check_budget, estimate_tokens, record_cost
from app.rate_limiter import check_rate_limit
from app.redis_client import r, redis_healthy
from utils.mock_llm import ask as llm_ask


# ─────────────────────────────────────────────────────────
# Structured logging: mỗi dòng log là 1 JSON object
# ─────────────────────────────────────────────────────────
class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "lvl": record.levelname,
            "logger": record.name,
            "event": record.getMessage(),
        }
        payload.update(getattr(record, "fields", None) or {})
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False, default=str)


def _setup_logging() -> logging.Logger:
    # Logger riêng "agent" (propagate=False) để không lẫn với format log của uvicorn.
    log = logging.getLogger("agent")
    log.handlers.clear()
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    log.addHandler(handler)
    log.setLevel(settings.log_level)
    log.propagate = False
    return log


logger = _setup_logging()


def log_event(event: str, level: int = logging.INFO, **fields) -> None:
    logger.log(level, event, extra={"fields": fields})


# ─────────────────────────────────────────────────────────
# Lifespan: startup + graceful shutdown
# ─────────────────────────────────────────────────────────
START_TIME = time.time()


@asynccontextmanager
async def lifespan(_: FastAPI):
    log_event(
        "startup",
        environment=settings.environment,
        port=settings.port,
        rate_limit_per_minute=settings.rate_limit_per_minute,
        daily_budget_usd=settings.daily_budget_usd,
        monthly_budget_usd=settings.monthly_budget_usd,
        api_key_configured=bool(settings.agent_api_key),
        redis_ok=redis_healthy(),
    )
    if not settings.agent_api_key:
        log_event("api_key_missing", logging.WARNING,
                  detail="AGENT_API_KEY chưa đặt: mọi request /ask sẽ bị 401")
    yield
    # Uvicorn đã xử lý SIGTERM: ngừng nhận kết nối mới và chờ request đang chạy
    # xong rồi mới tới đây. Việc còn lại là dọn tài nguyên.
    log_event("shutdown", uptime_seconds=round(time.time() - START_TIME, 1))
    try:
        r.close()
    except RedisError:
        pass


app = FastAPI(title="Production AI Agent", lifespan=lifespan)


# ─────────────────────────────────────────────────────────
# Middleware + error handling (không lộ stack trace ra client)
# ─────────────────────────────────────────────────────────
@app.middleware("http")
async def log_requests(request: Request, call_next):
    started = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        ms = round((time.perf_counter() - started) * 1000, 1)
        logger.exception("unhandled_error",
                         extra={"fields": {"path": request.url.path, "method": request.method, "ms": ms}})
        return JSONResponse(status_code=500, content={"detail": "Internal server error"})
    ms = round((time.perf_counter() - started) * 1000, 1)
    log_event("request", method=request.method, path=request.url.path,
              status=response.status_code, ms=ms)
    return response


@app.exception_handler(RedisError)
async def redis_error_handler(request: Request, exc: RedisError):
    log_event("redis_error", logging.ERROR, path=request.url.path, error=type(exc).__name__)
    return JSONResponse(status_code=503, content={"detail": "Service temporarily unavailable"})


# ─────────────────────────────────────────────────────────
# Endpoints
# ─────────────────────────────────────────────────────────
class AskRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=2000)
    user_id: Optional[str] = Field(default=None, max_length=128)


@app.get("/health")
def health():
    """Liveness: process còn sống là 200, không phụ thuộc Redis."""
    return {
        "status": "ok",
        "environment": settings.environment,
        "uptime_seconds": round(time.time() - START_TIME, 1),
    }


@app.get("/ready")
def ready():
    """Readiness: chỉ nhận traffic khi Redis kết nối được."""
    if not redis_healthy():
        return JSONResponse(status_code=503, content={"status": "not_ready", "redis": "unreachable"})
    return {"status": "ready", "redis": "ok"}


@app.post("/ask")
def ask(body: AskRequest, api_key: str = Depends(verify_api_key)):
    check_rate_limit(api_key)
    check_budget()

    started = time.perf_counter()
    answer = llm_ask(body.question)
    llm_ms = round((time.perf_counter() - started) * 1000, 1)

    input_tokens, output_tokens = estimate_tokens(body.question), estimate_tokens(answer)
    cost = record_cost(input_tokens, output_tokens)
    log_event("llm_call", user_id=body.user_id, input_tokens=input_tokens,
              output_tokens=output_tokens, cost_usd=round(cost, 8), llm_ms=llm_ms)
    return {"question": body.question, "answer": answer}
