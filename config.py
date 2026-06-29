"""Конфигурация бота: DeepSeek, Green API, параметры модели.

Делает common-пакет импортируемым независимо от рабочей директории (локально
бот запускают из bot/, в Docker — common лежит рядом).
"""
import os
import sys

# ─── Делаем пакет `common` и плоские модули бота импортируемыми ──
# `common` вендорится внутрь сервиса (bot/common), поэтому добавляем директорию
# сервиса в sys.path — работает независимо от рабочей директории.
_SERVICE_DIR = os.path.dirname(os.path.abspath(__file__))
if _SERVICE_DIR not in sys.path:
    sys.path.insert(0, _SERVICE_DIR)

from common.config import now_kz  # noqa: E402  (после правки sys.path)

# ─── DeepSeek (через OpenAI SDK) ────────────────────────────────
DEEPSEEK_API_KEY = os.environ.get("DEEPSEEK_API_KEY")
DEEPSEEK_BASE_URL = os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
DEEPSEEK_MODEL = os.environ.get("DEEPSEEK_MODEL", "deepseek-chat")
print(f"DEBUG: DEEPSEEK_API_KEY {'задан' if DEEPSEEK_API_KEY else 'НЕ задан'}")

MAX_TOKENS = int(os.environ.get("MAX_TOKENS", "600"))
TEMPERATURE = float(os.environ.get("TEMPERATURE", "0.1"))
MAX_HISTORY = int(os.environ.get("MAX_HISTORY", "40"))
HISTORY_TTL_HOURS = int(os.environ.get("HISTORY_TTL_HOURS", "12"))

# ─── Green API (WhatsApp-шлюз) ──────────────────────────────────
VERIFY_TOKEN = os.environ.get("VERIFY_TOKEN", "beibarys_verify")
GREEN_API_URL = os.environ.get("GREEN_API_URL", "https://api.greenapi.com").rstrip('"').rstrip("/")
GREEN_API_ID = os.environ.get("GREEN_API_ID_INSTANCE", "").strip('"')
GREEN_API_TOKEN = os.environ.get("GREEN_API_TOKEN_INSTANCE", "")
