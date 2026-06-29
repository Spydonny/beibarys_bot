"""Доступ к MongoDB: коллекции броней, сессий (история чатов) и настроек.

Подключение ленивое: клиент создаётся при первом обращении, поэтому импорт модуля
не требует поднятой базы (удобно для тестов и для сборки образа).
"""
from datetime import timedelta
from typing import Optional

from pymongo import MongoClient
from pymongo.database import Database

from common.config import MONGODB_URI, MONGODB_DB, now_kz

_client: Optional[MongoClient] = None
_db: Optional[Database] = None


def get_db() -> Database:
    """Возвращает (создавая при первом вызове) объект базы данных."""
    global _client, _db
    if _db is None:
        _client = MongoClient(MONGODB_URI)
        _db = _client[MONGODB_DB]
    return _db


def bookings_col():
    return get_db()["bookings"]


def sessions_col():
    return get_db()["sessions"]


def settings_col():
    return get_db()["settings"]


def init_db():
    """Создаёт индексы. MongoDB сама создаёт коллекции при первой записи."""
    b = bookings_col()
    b.create_index("status")
    b.create_index("type")
    b.create_index("date")
    b.create_index("check_in")
    b.create_index("created_at")
    b.create_index("phone")

    s = sessions_col()
    s.create_index("created_at")
    # История диалога грузится по телефону за последние часы.
    s.create_index([("phone", 1), ("created_at", 1)])


# ─── Брони ──────────────────────────────────────────────────────
def save_booking(doc: dict) -> dict:
    """Сохраняет бронь. Проставляет created_at и статус по умолчанию."""
    doc.setdefault("status", "pending")
    doc.setdefault("source", "bot")
    doc["created_at"] = now_kz().isoformat()
    res = bookings_col().insert_one(doc)
    doc["_id"] = res.inserted_id
    return doc


def find_active_bookings(phone: str) -> list[dict]:
    """Активные (не отменённые, актуальные по дате) брони клиента по телефону."""
    today = now_kz().strftime("%Y-%m-%d")
    cursor = bookings_col().find({
        "phone": phone,
        "status": {"$nin": ["cancelled", "completed"]},
        "$or": [
            {"date": {"$gte": today}},        # услуги/активности
            {"check_out": {"$gte": today}},   # проживание
        ],
    }).sort([("date", 1), ("check_in", 1), ("time_from", 1)])
    return list(cursor)


def set_booking_status(booking_id, status: str) -> bool:
    """Меняет статус брони по _id, проставляя соответствующий timestamp."""
    field = {
        "confirmed": "confirmed_at",
        "cancelled": "cancelled_at",
        "completed": "completed_at",
    }.get(status)
    update = {"status": status}
    if field:
        update[field] = now_kz().isoformat()
    res = bookings_col().update_one({"_id": booking_id}, {"$set": update})
    return res.modified_count > 0


# ─── Сессии (история чатов) ─────────────────────────────────────
def save_session(phone: str, message: str, response: str, name: Optional[str] = None):
    doc = {
        "phone": phone,
        "message": message,
        "response": response,
        "created_at": now_kz().isoformat(),
    }
    if name:
        doc["name"] = name
    sessions_col().insert_one(doc)


def load_history(phone: str, max_messages: int, ttl_hours: int) -> list[dict]:
    """Контекст диалога из базы (переживает рестарт процесса).

    Возвращает список реплик [{role, content}] за окно ttl_hours,
    не длиннее max_messages. Каждая сессия = пара user/assistant.
    """
    since = (now_kz() - timedelta(hours=ttl_hours)).isoformat()
    cursor = (
        sessions_col()
        .find({"phone": phone, "created_at": {"$gte": since}})
        .sort("created_at", -1)
        .limit(max(1, max_messages // 2))
    )
    sessions = list(cursor)[::-1]  # обратно в хронологический порядок

    history: list[dict] = []
    for s in sessions:
        if s.get("message"):
            history.append({"role": "user", "content": s["message"]})
        if s.get("response"):
            history.append({"role": "assistant", "content": s["response"]})
    return history[-max_messages:]
