"""
Cost guard (tiêu chí 8).

Yêu cầu:
  • Cộng dồn chi phí LLM (tính theo token) vào Redis
  • Tổng chi phí vượt DAILY_BUDGET_USD (hoặc MONTHLY_BUDGET_USD) → HTTP 402

Cách làm: hai bộ đếm trong Redis, dùng chung cho mọi worker/instance:
    cost:daily:YYYY-MM-DD   (hết hạn sau 2 ngày)
    cost:monthly:YYYY-MM    (hết hạn sau 32 ngày)
Ngày/tháng tính theo UTC. Mỗi request cộng chi phí bằng INCRBYFLOAT (atomic).
"""
from datetime import datetime, timezone

from fastapi import HTTPException, status

from app.config import settings
from app.redis_client import r

# Giá USD / 1K tokens (tham khảo gpt-4o-mini)
PRICE_INPUT_PER_1K = 0.00015
PRICE_OUTPUT_PER_1K = 0.0006

DAILY_TTL_SECONDS = 2 * 24 * 3600
MONTHLY_TTL_SECONDS = 32 * 24 * 3600


def estimate_tokens(text: str) -> int:
    """Ước lượng thô ~4 ký tự / token (mock LLM không trả usage thật)."""
    return max(1, len(text) // 4)


def _keys() -> tuple:
    now = datetime.now(timezone.utc)
    return f"cost:daily:{now:%Y-%m-%d}", f"cost:monthly:{now:%Y-%m}"


def check_budget() -> None:
    """Gọi TRƯỚC khi gọi LLM. Hết budget → raise HTTPException(status_code=402)."""
    daily_key, monthly_key = _keys()
    daily_raw, monthly_raw = r.mget(daily_key, monthly_key)
    daily, monthly = float(daily_raw or 0), float(monthly_raw or 0)

    if daily >= settings.daily_budget_usd:
        raise HTTPException(
            status_code=status.HTTP_402_PAYMENT_REQUIRED,
            detail=f"Daily budget exceeded (${settings.daily_budget_usd:.2f}). Try again tomorrow (UTC).",
        )
    if monthly >= settings.monthly_budget_usd:
        raise HTTPException(
            status_code=status.HTTP_402_PAYMENT_REQUIRED,
            detail=f"Monthly budget exceeded (${settings.monthly_budget_usd:.2f}).",
        )


def record_cost(input_tokens: int, output_tokens: int) -> float:
    """Gọi SAU khi gọi LLM. Cộng chi phí của request vào tổng, trả về chi phí request."""
    cost = input_tokens / 1000 * PRICE_INPUT_PER_1K + output_tokens / 1000 * PRICE_OUTPUT_PER_1K
    daily_key, monthly_key = _keys()
    pipe = r.pipeline(transaction=True)
    pipe.incrbyfloat(daily_key, cost)
    pipe.expire(daily_key, DAILY_TTL_SECONDS)
    pipe.incrbyfloat(monthly_key, cost)
    pipe.expire(monthly_key, MONTHLY_TTL_SECONDS)
    pipe.execute()
    return cost
