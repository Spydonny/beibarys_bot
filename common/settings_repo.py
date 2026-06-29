"""Единый документ настроек: услуги/цены, инфо о базе, режим брони, игнор групп.

Бот читает настройки на каждый запрос, но с коротким кэшем (TTL), чтобы не
ходить в базу на каждое сообщение. Дашборд пишет настройки через update_settings —
кэш сбрасывается у того процесса, который пишет; бот подхватит изменения по TTL.
"""
import time
from typing import Any, Optional

from common.db import settings_col

SETTINGS_ID = "main"
_CACHE_TTL_SECONDS = 30

_cache: Optional[dict] = None
_cache_ts: float = 0.0


def default_settings() -> dict:
    """Стартовые настройки Beibarys. Цены — плейсхолдеры (правятся в дашборде).

    Данные о базе взяты из BEIBARYS_transcription.md; точный прайс в транскрипции
    нечитаем, поэтому суммы здесь ориентировочные и редактируются на вкладке
    «Настройки».
    """
    return {
        "_id": SETTINGS_ID,
        "business": {
            "name": "Beibarys",
            "address": "г. Нур-Султан, село Жибек Жолы (Александровка)",
            "phones": ["+7 777 77 555 77", "+7 777 199 49 49"],
            "checkin_time": "14:00",
            "checkout_time": "12:00",
            "working_hours": "круглосуточно",
            "rules": (
                "Заселение — 14:00, выезд — 12:00. Ранний заезд и поздний выезд "
                "оплачиваются согласно правилам. За вещи без присмотра администрация "
                "ответственности не несёт."
            ),
        },
        "booking_mode": "manager",   # "manager" | "auto"
        "ignore_groups": True,
        "owner_phone": "",
        "services": [
            # key, label, category, unit, capacity, price (₸), active
            {"key": "cottage", "label": "Домик/коттедж (проживание)",
             "category": "accommodation", "unit": "night", "capacity": 10,
             "price": 40000, "active": True},
            {"key": "room", "label": "Гостиничный номер",
             "category": "accommodation", "unit": "night", "capacity": 15,
             "price": 25000, "active": True},
            {"key": "banquet", "label": "Банкетный зал",
             "category": "venue", "unit": "event", "capacity": 2,
             "price": 150000, "active": True},
            {"key": "vip", "label": "VIP-зал",
             "category": "venue", "unit": "event", "capacity": 1,
             "price": 80000, "active": True},
            {"key": "conference", "label": "Конференц-зал",
             "category": "venue", "unit": "event", "capacity": 1,
             "price": 60000, "active": True},
            {"key": "gazebo", "label": "Беседка",
             "category": "venue", "unit": "event", "capacity": 8,
             "price": 15000, "active": True},
            {"key": "sauna", "label": "Баня / сауна",
             "category": "activity", "unit": "hour", "capacity": 2,
             "price": 8000, "active": True},
            {"key": "hammam", "label": "Хаммам",
             "category": "activity", "unit": "hour", "capacity": 1,
             "price": 7000, "active": True},
            {"key": "pool", "label": "Бассейн",
             "category": "activity", "unit": "hour", "capacity": 30,
             "price": 3000, "active": True},
            {"key": "paintball", "label": "Пейнтбол",
             "category": "activity", "unit": "event", "capacity": 2,
             "price": 5000, "active": True},
            {"key": "shooting", "label": "Тир / стрельба",
             "category": "activity", "unit": "event", "capacity": 2,
             "price": 4000, "active": True},
            {"key": "archery", "label": "Стрельба из лука",
             "category": "activity", "unit": "event", "capacity": 2,
             "price": 3000, "active": True},
            {"key": "football", "label": "Футбольное поле",
             "category": "activity", "unit": "hour", "capacity": 1,
             "price": 10000, "active": True},
            {"key": "playstation", "label": "PlayStation",
             "category": "activity", "unit": "hour", "capacity": 4,
             "price": 2000, "active": True},
            {"key": "karaoke", "label": "Караоке",
             "category": "activity", "unit": "hour", "capacity": 1,
             "price": 6000, "active": True},
        ],
        "knowledge": (
            "Beibarys — зона отдыха возле Астаны. На территории: проживание "
            "(номера и коттеджи), банкетный и VIP-залы, конференц-зал, беседки, "
            "баня, сауна, хаммам, бассейн, пейнтбол, тир, стрельба из лука, "
            "футбольное поле, PlayStation, караоке, ресторан и бар, мангалы. "
            "Подходит для семейного отдыха, корпоративов, тимбилдинга, банкетов "
            "и праздников."
        ),
    }


def _ensure_doc() -> dict:
    col = settings_col()
    doc = col.find_one({"_id": SETTINGS_ID})
    if doc is None:
        doc = default_settings()
        col.insert_one(doc)
    return doc


def get_settings(force: bool = False) -> dict:
    """Возвращает настройки. Кэшируется на _CACHE_TTL_SECONDS секунд."""
    global _cache, _cache_ts
    now = time.time()
    if not force and _cache is not None and (now - _cache_ts) < _CACHE_TTL_SECONDS:
        return _cache
    _cache = _ensure_doc()
    _cache_ts = now
    return _cache


def update_settings(patch: dict[str, Any]) -> dict:
    """Частично обновляет настройки и сбрасывает кэш этого процесса."""
    global _cache, _cache_ts
    _ensure_doc()
    patch = {k: v for k, v in patch.items() if k != "_id"}
    settings_col().update_one({"_id": SETTINGS_ID}, {"$set": patch})
    _cache = settings_col().find_one({"_id": SETTINGS_ID})
    _cache_ts = time.time()
    return _cache


def get_service(key: str) -> Optional[dict]:
    """Услуга по ключу из настроек (или None)."""
    for s in get_settings().get("services", []):
        if s.get("key") == key:
            return s
    return None
