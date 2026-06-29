"""Общая конфигурация: переменные окружения, время Казахстана, MongoDB.

Значения берутся из .env (через python-dotenv). И бот, и API читают одни и те же
имена переменных, поэтому база у них общая.
"""
import os
from datetime import datetime, timedelta, timezone

from dotenv import load_dotenv

load_dotenv()

# ─── Время ──────────────────────────────────────────────────────
# Астана/Нур-Султан работает по времени Казахстана (UTC+5, без перехода на лето).
KZ_TZ = timezone(timedelta(hours=5))


def now_kz() -> datetime:
    """Текущие дата и время в часовом поясе Beibarys (UTC+5)."""
    return datetime.now(KZ_TZ)


# ─── MongoDB ────────────────────────────────────────────────────
MONGODB_URI = (
    os.environ.get("MONGODB_URL")
    or os.environ.get("MONGODB_URI")
    or "mongodb://localhost:27017"
)
MONGODB_DB = (
    os.environ.get("MONGODB_DB_NAME")
    or os.environ.get("MONGODB_DB")
    or "beibarys"
)

# ─── Аутентификация дашборда ────────────────────────────────────
JWT_SECRET = os.environ.get("JWT_SECRET", "change-me-in-prod")
JWT_ALG = "HS256"
JWT_TTL_HOURS = int(os.environ.get("JWT_TTL_HOURS", "12"))
