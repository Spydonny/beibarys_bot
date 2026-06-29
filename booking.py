"""Бронирование: разбор блоков модели, валидация, занятость, сохранение.

Два типа броней (тип выводим из услуги, а не из текста модели):
- проживание (unit="night"): диапазон дат заезд/выезд, занятость по пересечению дат;
- услуга/активность: дата + время ОТ/ДО, занятость по пересечению временных окон.

Завершение брони зависит от настройки booking_mode:
- "manager": сохраняем заявку как pending, уведомляем владельца, просим дождаться
  подтверждения менеджера;
- "auto": проверяем занятость и сразу подтверждаем (как в choka).
"""
import json
import re
from datetime import date
from typing import Any, Optional

from common.db import (
    bookings_col, save_booking, find_active_bookings, set_booking_status,
)
from common.settings_repo import get_settings, get_service
from common.config import now_kz
from pricing import booking_amount
from whatsapp import notify_owner


# ─── Услуги / зоны ──────────────────────────────────────────────
def _services() -> list[dict]:
    return [s for s in get_settings().get("services", []) if s.get("active", True)]


def normalize_service(value: str) -> Optional[dict]:
    """Сопоставляет произвольный текст услуге из настроек (по ключу или метке)."""
    if not value:
        return None
    key = value.strip().lower()
    services = _services()
    for s in services:
        if s.get("key", "").lower() == key:
            return s
    # Нестрогое совпадение по метке (label) — на случай, если модель прислала текст.
    for s in services:
        label = s.get("label", "").lower()
        if key and (key in label or label.split(" ")[0] in key):
            return s
    return None


def is_accommodation(service: dict) -> bool:
    return service.get("unit") == "night" or service.get("category") == "accommodation"


# ─── Время / даты ───────────────────────────────────────────────
def _parse_hm(value: str) -> Optional[int]:
    if not isinstance(value, str):
        return None
    m = re.match(r"^\s*(\d{1,2})[:.\-](\d{2})\s*$", value)
    if not m:
        return None
    h, mi = int(m.group(1)), int(m.group(2))
    if not (0 <= h <= 23 and 0 <= mi <= 59):
        return None
    return h * 60 + mi


def _round_to_hour(minutes: int) -> int:
    return (minutes + 30) // 60 * 60


def _hhmm(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def _intervals_overlap(a_from, a_to, b_from, b_to) -> bool:
    return a_from < b_to and b_from < a_to


def _valid_date(s: str) -> bool:
    return bool(re.match(r"^\d{4}-\d{2}-\d{2}$", s or ""))


def _today() -> str:
    return now_kz().strftime("%Y-%m-%d")


# ─── Занятость ──────────────────────────────────────────────────
def count_overlapping_service(service_key, d, t_from, t_to) -> int:
    """Сколько активных броней услуги на эту дату пересекается по времени."""
    count = 0
    cursor = bookings_col().find({
        "service_key": service_key, "date": d,
        "status": {"$nin": ["cancelled"]},
    })
    for b in cursor:
        bf = _parse_hm(b.get("time_from", ""))
        bt = _parse_hm(b.get("time_to", ""))
        if bf is None or bt is None:
            continue
        if _intervals_overlap(t_from, t_to, bf, bt):
            count += 1
    return count


def count_overlapping_accommodation(service_key, check_in, check_out) -> int:
    """Сколько активных броней проживания пересекается по диапазону дат.

    Пересечение ночей [check_in, check_out): чужой выезд = наш заезд не считается
    конфликтом (их check_out строго больше нашего check_in, и наоборот).
    """
    return bookings_col().count_documents({
        "service_key": service_key,
        "status": {"$nin": ["cancelled"]},
        "check_out": {"$gt": check_in},   # их выезд позже нашего заезда
        "check_in": {"$lt": check_out},   # их заезд раньше нашего выезда
    })


# ─── Валидация ──────────────────────────────────────────────────
def validate_booking(raw: dict[str, Any]) -> tuple[bool, str, Optional[dict]]:
    """Проверяет поля брони. Возвращает (ok, ошибка, нормализованная_бронь)."""
    service = normalize_service(str(raw.get("service", "")))
    if not service:
        names = ", ".join(s["label"] for s in _services()[:6])
        return False, f"Уточните, что бронируем? Например: {names}.", None

    try:
        persons = int(raw.get("persons", 0))
    except (TypeError, ValueError):
        persons = 0
    if persons < 1:
        return False, "Сколько человек будет? Уточните количество.", None

    name = str(raw.get("name", "")).strip() or "Гость"
    today = _today()

    if is_accommodation(service):
        check_in = str(raw.get("check_in", "")).strip()
        check_out = str(raw.get("check_out", "")).strip()
        if not _valid_date(check_in) or not _valid_date(check_out):
            return False, "На какие даты бронируем проживание? Укажите заезд и выезд (например, с 2026-07-05 по 2026-07-07).", None
        if check_in < today:
            return False, "Кажется, дата заезда уже прошла. На какие даты забронировать?", None
        if check_out <= check_in:
            return False, "Дата выезда должна быть позже заезда. Уточните, пожалуйста, даты.", None
        amount = booking_amount(service, check_in=check_in, check_out=check_out)
        normalized = {
            "type": "accommodation",
            "service_key": service["key"],
            "service_label": service["label"],
            "check_in": check_in,
            "check_out": check_out,
            "persons": persons,
            "name": name,
            "amount": amount,
        }
        return True, "", normalized

    # Услуга/активность.
    d = str(raw.get("date", "")).strip()
    if not _valid_date(d):
        return False, "Уточните, пожалуйста, дату (например, 2026-07-05).", None
    if d < today:
        return False, "Кажется, эта дата уже прошла. На какую дату забронировать?", None

    t_from = _parse_hm(str(raw.get("time_from", "")))
    t_to = _parse_hm(str(raw.get("time_to", "")))
    if t_from is None:
        return False, "С какого времени бронируем? Напишите, например: с 18:00.", None
    if service.get("unit") == "hour" and t_to is None:
        return False, "До какого времени? Напишите, например: до 20:00.", None
    if t_to is None:
        t_to = min(t_from + 60, 24 * 60)
    if t_to <= t_from:
        return False, "Время окончания должно быть позже начала. С какого и до какого времени?", None

    t_from = _round_to_hour(t_from)
    t_to = min(_round_to_hour(t_to), 24 * 60)
    if t_to <= t_from:
        t_to = t_from + 60

    minutes = t_to - t_from
    amount = booking_amount(service, minutes=minutes)
    normalized = {
        "type": "service",
        "service_key": service["key"],
        "service_label": service["label"],
        "date": d,
        "time_from": _hhmm(t_from),
        "time_to": _hhmm(t_to),
        "_t_from": t_from,
        "_t_to": t_to,
        "persons": persons,
        "name": name,
        "amount": amount,
    }
    return True, "", normalized


# ─── Создание брони ─────────────────────────────────────────────
def _availability_free(service: dict, b: dict) -> tuple[bool, int, int]:
    """(есть_место, занято, вместимость) для нормализованной брони."""
    capacity = int(service.get("capacity", 1))
    if b["type"] == "accommodation":
        busy = count_overlapping_accommodation(b["service_key"], b["check_in"], b["check_out"])
    else:
        busy = count_overlapping_service(b["service_key"], b["date"], b["_t_from"], b["_t_to"])
    return busy < capacity, busy, capacity


def _when_text(b: dict) -> str:
    if b["type"] == "accommodation":
        return f"{b['check_in']} — {b['check_out']}"
    return f"{b['date']}, с {b['time_from']} до {b['time_to']}"


def try_create_booking(chat_id: str, raw: dict[str, Any]) -> str:
    """Валидирует и сохраняет бронь. Текст ответа зависит от booking_mode."""
    ok, err, b = validate_booking(raw)
    if not ok:
        return err

    service = get_service(b["service_key"]) or {}
    mode = get_settings().get("booking_mode", "manager")
    label = b["service_label"]
    phone = chat_id.split("@")[0]

    free, busy, capacity = _availability_free(service, b)

    # В авто-режиме занятость — стоп-фактор. В режиме менеджера заявку принимаем
    # всегда, а решение о занятости остаётся за менеджером.
    if mode == "auto" and not free:
        return (
            f"К сожалению, на {_when_text(b)} «{label}» уже занято "
            f"(все {capacity} мест). Подскажите другое время или дату — подберём."
        )

    status = "confirmed" if mode == "auto" else "pending"
    doc = save_booking({
        "type": b["type"],
        "service_key": b["service_key"],
        "service_label": label,
        "phone": phone,
        "name": b["name"],
        "persons": b["persons"],
        "amount": b["amount"],
        "status": status,
        "source": "bot",
        **({"check_in": b["check_in"], "check_out": b["check_out"]}
           if b["type"] == "accommodation"
           else {"date": b["date"], "time_from": b["time_from"], "time_to": b["time_to"]}),
    })
    print(f"DEBUG: бронь сохранена ({status}): {doc.get('_id')}")

    notify_owner(
        f"{'Новая бронь' if status == 'confirmed' else 'НОВАЯ ЗАЯВКА (ожидает подтверждения)'}:\n"
        f"Услуга: {label}\n"
        f"Когда: {_when_text(b)}\n"
        f"Человек: {b['persons']}\n"
        f"Сумма: {b['amount']} ₸\n"
        f"Имя: {b['name']}\n"
        f"Телефон: {phone}"
    )

    if status == "confirmed":
        return (
            f"Бронь принята! {label}, {_when_text(b)}, {b['persons']} чел. "
            f"Стоимость: {b['amount']} ₸. Ждём вас! Если что-то изменится — напишите нам."
        )
    return (
        f"Заявка принята: {label}, {_when_text(b)}, {b['persons']} чел. "
        f"Ориентировочная стоимость: {b['amount']} ₸. "
        f"Менеджер свяжется с вами для подтверждения. Спасибо!"
    )


def check_availability(raw: dict[str, Any]) -> str:
    """Достоверный ответ о наличии: смотрит занятость в базе, а не «из головы»."""
    service = normalize_service(str(raw.get("service", "")))
    if not service:
        return "Уточните, по какой услуге проверить наличие?"
    label = service["label"]
    capacity = int(service.get("capacity", 1))
    today = _today()

    if is_accommodation(service):
        check_in = str(raw.get("check_in", "")).strip()
        check_out = str(raw.get("check_out", "")).strip()
        if not _valid_date(check_in) or not _valid_date(check_out):
            return "На какие даты проверить проживание? Укажите заезд и выезд."
        if check_in < today:
            return "Эти даты уже прошли. На какие даты проверить?"
        if check_out <= check_in:
            check_out = None
        busy = count_overlapping_accommodation(service["key"], check_in, check_out or check_in)
        free = capacity - busy
        when = f"{check_in} — {check_out}" if check_out else f"с {check_in}"
        if free <= 0:
            return f"На {when} «{label}» занято (все {capacity}). Подскажите другие даты — подберём."
        return f"На {when} «{label}» есть места ({free} из {capacity}). Бронируем? Подскажите имя и кол-во человек."

    d = str(raw.get("date", "")).strip()
    if not _valid_date(d):
        return "Подскажите дату — на какой день проверить наличие?"
    if d < today:
        return "Эта дата уже прошла. На какую дату проверить?"
    t_from = _parse_hm(str(raw.get("time_from", "")))
    if t_from is None:
        return "На какое время проверить? Напишите, например: на 20:00."
    t_to = _parse_hm(str(raw.get("time_to", "")))
    if t_to is None or t_to <= t_from:
        t_to = min(t_from + 60, 24 * 60)
    busy = count_overlapping_service(service["key"], d, t_from, t_to)
    free = capacity - busy
    if free <= 0:
        return f"На {d} с {_hhmm(t_from)} «{label}» занято (все {capacity}). Подскажите другое время."
    return f"На {d} с {_hhmm(t_from)} «{label}» есть места ({free} из {capacity}). Бронируем? Имя и кол-во человек?"


# ─── Просмотр / отмена своих броней ─────────────────────────────
def _format_booking(b: dict) -> str:
    label = b.get("service_label") or b.get("service_key", "?")
    when = (f"{b.get('check_in')} — {b.get('check_out')}"
            if b.get("type") == "accommodation"
            else f"{b.get('date', '?')}, с {b.get('time_from', '?')} до {b.get('time_to', '?')}")
    return f"{label}, {when}, {b.get('persons', '?')} чел. [{b.get('status', '?')}]"


def list_bookings(chat_id: str) -> str:
    phone = chat_id.split("@")[0]
    active = find_active_bookings(phone)
    if not active:
        return "У вас нет активных броней."
    lines = "\n".join(f"{i}. {_format_booking(b)}" for i, b in enumerate(active, 1))
    return f"Ваши активные брони:\n{lines}\nЧтобы отменить — напишите, какую именно."


def cancel_booking(chat_id: str, raw: dict[str, Any]) -> str:
    """Отменяет бронь клиента по его телефону (только свои)."""
    phone = chat_id.split("@")[0]
    active = find_active_bookings(phone)
    if not active:
        return "У вас нет активных броней для отмены."

    matches = active
    service = normalize_service(str(raw.get("service", "")))
    if service:
        matches = [b for b in matches if b.get("service_key") == service["key"]]
    d = str(raw.get("date", "")).strip()
    if _valid_date(d):
        matches = [b for b in matches if b.get("date") == d or b.get("check_in") == d]

    if len(matches) == 0:
        lst = "\n".join(f"- {_format_booking(b)}" for b in active)
        return f"Не нашёл такую бронь. Вот ваши активные брони:\n{lst}\nКакую отменить?"
    if len(matches) > 1:
        lst = "\n".join(f"- {_format_booking(b)}" for b in matches)
        return f"Подходит несколько броней:\n{lst}\nУточните дату/услугу — какую отменить?"

    b = matches[0]
    if not set_booking_status(b["_id"], "cancelled"):
        return "Эта бронь уже отменена."
    notify_owner(f"ОТМЕНА брони:\n{_format_booking(b)}\nТелефон: {phone}")
    return f"Бронь отменена: {_format_booking(b)} Если передумаете — напишите нам."


# ─── Разбор управляющих блоков из ответа модели ─────────────────
def _extract_block(reply: str, tag: str, lenient: bool = False) -> tuple[str, Optional[dict]]:
    """Достаёт [[TAG]]{...}[[/TAG]] из ответа модели."""
    match = re.search(rf"\[\[{tag}\]\](.*?)\[\[/{tag}\]\]", reply, re.DOTALL)
    if not match:
        return reply, None
    visible = (reply[: match.start()] + reply[match.end():]).strip()
    payload = match.group(1).strip()
    try:
        data = json.loads(payload) if payload else {}
        if not isinstance(data, dict):
            data = {} if lenient else None
    except json.JSONDecodeError:
        print(f"DEBUG: не удалось распарсить блок {tag}: {payload!r}")
        data = {} if lenient else None
    return visible, data


def extract_booking_block(reply: str):
    return _extract_block(reply, "BOOKING")


def extract_check_block(reply: str):
    return _extract_block(reply, "CHECK")


def extract_cancel_block(reply: str):
    return _extract_block(reply, "CANCEL", lenient=True)


def extract_mybookings_block(reply: str):
    return _extract_block(reply, "MYBOOKINGS", lenient=True)
