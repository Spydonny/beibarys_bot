"""Green API: отправка сообщений, телефоны, разбор входящего вебхука.

Групповые чаты в Green API имеют chatId, оканчивающийся на «@g.us» (личные — на
«@c.us»). Бот их игнорирует (см. is_group_chat и обработчик в main.py).
"""
import re
from typing import Any, Optional

import requests

from config import GREEN_API_URL, GREEN_API_ID, GREEN_API_TOKEN
from common.settings_repo import get_settings


def digits_only(phone: str) -> str:
    """Оставляет только цифры номера: '+7 776-294-90-09' -> '77762949009'."""
    return re.sub(r"\D", "", phone or "")


def to_chat_id(phone: str) -> str:
    """Номер -> chatId Green API ('7776...@c.us'); готовый chatId не трогаем."""
    return phone if "@" in phone else f"{digits_only(phone)}@c.us"


def is_group_chat(chat_id: str) -> bool:
    """Групповой чат Green API: chatId оканчивается на '@g.us'."""
    return bool(chat_id) and chat_id.endswith("@g.us")


def is_owner_phone(chat_id: str) -> bool:
    """Владелец определяется ТОЛЬКО номером телефона из настроек (не из текста)."""
    owner = digits_only(get_settings().get("owner_phone", ""))
    return bool(owner) and digits_only(chat_id.split("@")[0]) == owner


def send_message_to_whatsapp(chat_id: str, text: str):
    url = f"{GREEN_API_URL}/waInstance{GREEN_API_ID}/sendMessage/{GREEN_API_TOKEN}"
    payload = {"chatId": chat_id, "message": text}
    print(f"DEBUG: Отправляю ответ в {chat_id}...")
    response = requests.post(url, json=payload)
    print(f"DEBUG: Статус Green API: {response.status_code}")
    if response.status_code != 200:
        print(f"Green API error: {response.text}")
    return response


def notify_owner(info: str):
    """Уведомление владельцу (номер из настроек)."""
    owner = get_settings().get("owner_phone", "")
    if owner:
        send_message_to_whatsapp(to_chat_id(owner), info)


def extract_incoming_text(data: dict[str, Any]) -> Optional[str]:
    message_data = data.get("messageData") or {}
    msg_type = message_data.get("typeMessage", "")

    if msg_type == "textMessage":
        return message_data.get("textMessageData", {}).get("textMessage")
    if msg_type == "extendedTextMessage":
        return message_data.get("extendedTextMessageData", {}).get("text")
    if msg_type == "quotedMessage":
        quoted = message_data.get("quotedMessage", {})
        return quoted.get("textMessage") or quoted.get("extendedTextMessage", {}).get("text")

    print(f"DEBUG: неподдерживаемый тип сообщения: {msg_type}")
    return None
