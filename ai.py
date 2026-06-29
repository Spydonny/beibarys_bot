"""Слой ИИ: история диалога, сборка промпта, ответ DeepSeek, обработка брони.

DeepSeek вызывается через OpenAI SDK (совместимый API). Модель deepseek-chat не
эмитит служебных <think>-блоков, поэтому никакой пост-обработки рассуждений нет —
в отличие от qwen в choka_api.
"""
from datetime import datetime

from openai import OpenAI

from config import (
    DEEPSEEK_API_KEY, DEEPSEEK_BASE_URL, DEEPSEEK_MODEL,
    MAX_TOKENS, TEMPERATURE, MAX_HISTORY, HISTORY_TTL_HOURS,
)
from common.config import now_kz
from common.db import load_history, save_session
from common.settings_repo import get_settings
from prompts import build_client_prompt, build_owner_prompt
from common.stats import get_owner_metrics
from security import sanitize_user_input, looks_like_injection
from booking import (
    extract_booking_block, extract_check_block, extract_cancel_block,
    extract_mybookings_block, try_create_booking, check_availability,
    cancel_booking, list_bookings, normalize_service, is_accommodation,
)
from datetime_parse import parse_user_datetime, parse_date_range

_client: OpenAI | None = None


def _get_client() -> OpenAI:
    """Ленивая инициализация клиента DeepSeek (не требует ключа на импорте)."""
    global _client
    if _client is None:
        _client = OpenAI(api_key=DEEPSEEK_API_KEY, base_url=DEEPSEEK_BASE_URL)
    return _client

_WEEKDAYS_RU = [
    "понедельник", "вторник", "среда", "четверг",
    "пятница", "суббота", "воскресенье",
]


def build_time_context() -> str:
    now = now_kz()
    weekday = _WEEKDAYS_RU[now.weekday()]
    day_type = "выходной" if now.weekday() >= 5 else "будний день"
    return (
        f"\n\nРЕАЛЬНОЕ ВРЕМЯ (Астана, UTC+5):\n"
        f"Сейчас {now.strftime('%H:%M')}, {now.strftime('%Y-%m-%d')}, {weekday} ({day_type}).\n"
        "Относительные даты (сегодня/завтра/в субботу) переводи в формат YYYY-MM-DD."
    )


def build_system_prompt(is_owner: bool) -> str:
    settings = get_settings()
    date_context = build_time_context()
    if not is_owner:
        return build_client_prompt(settings) + date_context

    m = get_owner_metrics()
    if m["week_delta_pct"] is None:
        week_cmp = "нет данных за прошлую неделю для сравнения"
    else:
        sign = "+" if m["week_delta"] >= 0 else ""
        week_cmp = (
            f"{sign}{m['week_delta']} тг к прошлой неделе "
            f"({sign}{m['week_delta_pct']}%, было {m['prev_week_revenue']} тг)"
        )
    stats_context = f"""
ДАННЫЕ ИЗ БАЗЫ (все цифры уже посчитаны, НЕ пересчитывай):
Сегодня: {m['today_bookings']} броней | выручка {m['today_revenue']} тг | диалогов {m['today_dialogs']}
Неделя:  {m['week_bookings']} броней | выручка {m['week_revenue']} тг | в среднем {m['revenue_per_day_week']} тг/день
Месяц:   {m['month_bookings']} броней | выручка {m['month_revenue']} тг | средний чек {m['avg_check']} тг
Ожидают подтверждения (заявки): {m['pending_bookings']}
Динамика недели: {week_cmp}
"""
    return build_owner_prompt(settings) + stats_context + date_context


def _has_broken_control_block(reply: str) -> bool:
    has_marker = any(t in reply for t in ("BOOKING", "CHECK", "CANCEL", "MYBOOKINGS"))
    parsed = (
        extract_booking_block(reply)[1] is not None
        or extract_check_block(reply)[1] is not None
        or extract_cancel_block(reply)[1] is not None
        or extract_mybookings_block(reply)[1] is not None
    )
    return has_marker and not parsed


def _apply_server_datetime(user_texts: list[str], block: dict, now: datetime) -> None:
    """Перекрывает даты/время в блоке значениями, разобранными на сервере.

    Тип брони определяем по услуге: для проживания парсим диапазон дат
    (check_in/check_out), для услуг — дату и время.
    """
    service = normalize_service(str(block.get("service", "")))
    if service and is_accommodation(service):
        rng = parse_date_range(user_texts, now.date())
        if rng.get("check_in"):
            block["check_in"] = rng["check_in"]
        if rng.get("check_out"):
            block["check_out"] = rng["check_out"]
        return

    parsed = parse_user_datetime(user_texts, now)
    if parsed.get("date"):
        block["date"] = parsed["date"]
    if parsed.get("time_from"):
        block["time_from"] = parsed["time_from"]
        block["time_to"] = parsed.get("time_to", "") or block.get("time_to", "")
    if parsed:
        print(f"DEBUG: серверный разбор даты/времени: {parsed}")


def get_ai_reply(user_id: str, user_message: str, is_owner: bool = False) -> str:
    clean_message = sanitize_user_input(user_message)
    if looks_like_injection(clean_message):
        print(f"DEBUG: подозрение на промт-инъекцию от {user_id}: {clean_message!r}")

    history = load_history(user_id, MAX_HISTORY, HISTORY_TTL_HOURS)

    try:
        response = _get_client().chat.completions.create(
            model=DEEPSEEK_MODEL,
            messages=[
                {"role": "system", "content": build_system_prompt(is_owner)},
                *history,
                {"role": "user", "content": clean_message},
            ],
            max_tokens=MAX_TOKENS,
            temperature=TEMPERATURE,
        )
        reply = (response.choices[0].message.content or "").strip()
    except Exception as e:
        print(f"DeepSeek error: {e}")
        return "Извините, техническая ошибка. Попробуйте ещё раз."

    user_texts = [m["content"] for m in history if m["role"] == "user"]
    user_texts.append(clean_message)
    now = now_kz()

    if not is_owner:
        visible, booking = extract_booking_block(reply)
        visible, check = extract_check_block(visible)
        visible, cancel = extract_cancel_block(visible)
        visible, mybookings = extract_mybookings_block(visible)

        if booking is not None:
            _apply_server_datetime(user_texts, booking, now)
            result = try_create_booking(user_id, booking)
            visible = f"{visible}\n{result}".strip() if visible else result
        elif check is not None:
            _apply_server_datetime(user_texts, check, now)
            result = check_availability(check)
            visible = f"{visible}\n{result}".strip() if visible else result
        elif cancel is not None:
            _apply_server_datetime(user_texts, cancel, now)
            result = cancel_booking(user_id, cancel)
            visible = f"{visible}\n{result}".strip() if visible else result
        elif mybookings is not None:
            result = list_bookings(user_id)
            visible = f"{visible}\n{result}".strip() if visible else result
        elif _has_broken_control_block(reply):
            visible = (
                "Кажется, я не до конца разобрал детали. Подскажите ещё раз: "
                "услуга, дата (и время), количество человек?"
            )
    else:
        visible = reply

    if not visible:
        visible = "Извините, не расслышал. Повторите, пожалуйста."

    save_session(user_id, clean_message, visible)
    return visible
