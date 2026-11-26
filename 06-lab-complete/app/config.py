"""
Config — 12-Factor: mọi cấu hình đọc từ biến môi trường.

Biến môi trường (liệt kê đủ trong .env.example):
    PORT, ENVIRONMENT, AGENT_API_KEY, REDIS_URL, RATE_LIMIT_PER_MINUTE,
    DAILY_BUDGET_USD, MONTHLY_BUDGET_USD, LOG_LEVEL

Không có secret nào được ghi cứng ở đây: AGENT_API_KEY mặc định là chuỗi rỗng,
khi đó mọi request /ask đều bị từ chối (401). Ở ENVIRONMENT=production mà thiếu
AGENT_API_KEY thì app dừng ngay lúc khởi động (fail fast).
"""
import os
from dataclasses import dataclass, field

from dotenv import load_dotenv

# Đọc .env khi chạy local (nếu có). Không ghi đè biến đã đặt sẵn trong môi trường,
# nên biến do platform (Railway/Render/Docker) cấp luôn được ưu tiên.
load_dotenv(override=False)


def _env_str(name: str, default: str) -> str:
    return os.getenv(name, default).strip()


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        return int(raw)
    except ValueError as e:
        raise RuntimeError(f"Biến môi trường {name} phải là số nguyên, nhận được {raw!r}") from e


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        return float(raw)
    except ValueError as e:
        raise RuntimeError(f"Biến môi trường {name} phải là số, nhận được {raw!r}") from e


@dataclass(frozen=True)
class Settings:
    port: int = field(default_factory=lambda: _env_int("PORT", 8000))
    environment: str = field(default_factory=lambda: _env_str("ENVIRONMENT", "development"))
    agent_api_key: str = field(default_factory=lambda: _env_str("AGENT_API_KEY", ""))
    redis_url: str = field(default_factory=lambda: _env_str("REDIS_URL", "redis://localhost:6379/0"))
    rate_limit_per_minute: int = field(default_factory=lambda: _env_int("RATE_LIMIT_PER_MINUTE", 10))
    daily_budget_usd: float = field(default_factory=lambda: _env_float("DAILY_BUDGET_USD", 1.0))
    monthly_budget_usd: float = field(default_factory=lambda: _env_float("MONTHLY_BUDGET_USD", 10.0))
    log_level: str = field(default_factory=lambda: _env_str("LOG_LEVEL", "INFO").upper())

    def validate(self) -> None:
        if self.rate_limit_per_minute < 1:
            raise RuntimeError("RATE_LIMIT_PER_MINUTE phải >= 1")
        if self.daily_budget_usd <= 0 or self.monthly_budget_usd <= 0:
            raise RuntimeError("DAILY_BUDGET_USD / MONTHLY_BUDGET_USD phải > 0")
        if self.environment == "production" and not self.agent_api_key:
            raise RuntimeError("ENVIRONMENT=production nhưng chưa đặt AGENT_API_KEY")


settings = Settings()
settings.validate()
