"""Точка входа бота: FastAPI, вебхук Green API, игнор групповых чатов."""
import os
import sys
import traceback
from contextlib import asynccontextmanager
from typing import Any, Optional

# Делаем `common` (вендорится в bot/common) и плоские модули импортируемыми.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import uvicorn
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse

from config import VERIFY_TOKEN, DEEPSEEK_MODEL
from common.db import init_db
from common.settings_repo import get_settings
from ai import get_ai_reply
from whatsapp import (
    send_message_to_whatsapp, is_owner_phone, is_group_chat, extract_incoming_text,
)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    get_settings(force=True)  # создаёт документ настроек по умолчанию, если его нет
    port = int(os.environ.get("PORT", 8080))
    print(f"Beibarys Bot запущен на порту {port}")
    yield


app = FastAPI(title="Beibarys Bot", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def process_incoming_webhook(data: dict[str, Any]) -> None:
    webhook_type = data.get("typeWebhook", "unknown")
    print(f"DEBUG WEBHOOK: type={webhook_type}")

    if webhook_type == "quotaExceeded":
        quota = data.get("quotaData", {})
        print("!!! ЛИМИТ GREEN API ИСЧЕРПАН !!!", quota)
        return

    if webhook_type != "incomingMessageReceived":
        return

    sender_data = data.get("senderData") or {}
    chat_id = sender_data.get("chatId")
    if not chat_id:
        print("DEBUG: в вебхуке нет senderData.chatId")
        return

    # Игнорируем групповые чаты (если включено в настройках).
    if is_group_chat(chat_id) and get_settings().get("ignore_groups", True):
        print(f"DEBUG: групповой чат {chat_id} проигнорирован")
        return

    user_message = extract_incoming_text(data)
    print(f"DEBUG: сообщение от {chat_id}: {user_message!r}")

    if not user_message or not user_message.strip():
        send_message_to_whatsapp(
            chat_id,
            "Не удалось прочитать сообщение. Отправьте, пожалуйста, обычный текст ещё раз.",
        )
        return

    ai_reply = get_ai_reply(chat_id, user_message, is_owner_phone(chat_id))
    send_message_to_whatsapp(chat_id, ai_reply)


def _verify_green_api_token(authorization: Optional[str]) -> None:
    """Проверяет токен вебхука Green API (webhookUrlToken).

    Green API, если в настройках инстанса задан webhookUrlToken, присылает его в
    заголовке `Authorization: Bearer <token>`. Сверяем с VERIFY_TOKEN. Если
    VERIFY_TOKEN не задан — проверку пропускаем (но тогда задайте его в проде).
    """
    if not VERIFY_TOKEN:
        return
    if authorization != f"Bearer {VERIFY_TOKEN}":
        raise HTTPException(status_code=403, detail="Forbidden")


@app.get("/webhook")
def webhook_liveness():
    """Простая проверка доступности URL (Green API не делает GET-верификацию)."""
    return PlainTextResponse("OK")


@app.post("/webhook")
async def webhook(request: Request, authorization: Optional[str] = Header(None)):
    _verify_green_api_token(authorization)
    try:
        data = await request.json()
    except Exception:
        data = {}
    try:
        process_incoming_webhook(data or {})
    except Exception as e:
        print(f"WEBHOOK ERROR: {e}")
        traceback.print_exc()
    # Green API ждёт 200; иначе будет ретраить доставку этого же вебхука.
    return PlainTextResponse("OK")


@app.get("/")
def health():
    return {"status": "running", "service": "beibarys-bot", "model": DEEPSEEK_MODEL}


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8080))
    uvicorn.run("main:app", host="0.0.0.0", port=port, reload=False)
