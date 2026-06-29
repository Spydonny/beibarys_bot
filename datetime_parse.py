"""Серверный разбор русской даты/времени из текста клиента.

Модель (LLM) ненадёжно считает «завтра» и читает «22:00», поэтому конкретные
числа извлекаем здесь детерминированно и накладываем поверх блоков брони.

Для проживания дополнительно разбираем диапазон дат («с 5 по 7 июля»,
«5–7.07», «заезд 5.07 выезд 7.07») → check_in / check_out.
"""
import re
from datetime import date, datetime, timedelta
from typing import Optional, TypedDict

_MONTHS = {
    "январ": 1, "феврал": 2, "март": 3, "апрел": 4, "ма": 5, "май": 5,
    "июн": 6, "июл": 7, "август": 8, "сентябр": 9, "октябр": 10,
    "ноябр": 11, "декабр": 12,
}
_WEEKDAYS = {
    "понедельник": 0, "вторник": 1, "сред": 2, "четверг": 3,
    "пятниц": 4, "суббот": 5, "воскресень": 6,
}


class ParsedDateTime(TypedDict, total=False):
    date: str        # YYYY-MM-DD
    time_from: str   # HH:MM
    time_to: str     # HH:MM
    check_in: str    # YYYY-MM-DD
    check_out: str   # YYYY-MM-DD


def _fmt_date(d: date) -> str:
    return d.strftime("%Y-%m-%d")


def _fmt_time(h: int, mi: int) -> str:
    return f"{h:02d}:{mi:02d}"


def _safe_date(year: int, month: int, day: int) -> Optional[date]:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _month_from_word(word: str) -> Optional[int]:
    for stem, month in _MONTHS.items():
        if word.startswith(stem):
            return month
    return None


def _parse_date(text: str, today: date) -> Optional[str]:
    """Достаёт одиночную дату из текста. Возвращает YYYY-MM-DD или None."""
    t = text.lower()

    if "послезавтра" in t:
        return _fmt_date(today + timedelta(days=2))
    if "завтра" in t:
        return _fmt_date(today + timedelta(days=1))
    if "сегодня" in t or "сейчас" in t or "вечером" in t:
        return _fmt_date(today)

    m = re.search(r"\b(\d{1,2})[./](\d{1,2})(?:[./](\d{2,4}))?\b", t)
    if m:
        day, month = int(m.group(1)), int(m.group(2))
        year = today.year
        if m.group(3):
            year = int(m.group(3))
            if year < 100:
                year += 2000
        d = _safe_date(year, month, day)
        if d:
            if not m.group(3) and d < today:
                d = _safe_date(year + 1, month, day) or d
            return _fmt_date(d)

    m = re.search(r"\b(\d{1,2})\s+([а-я]+)", t)
    if m:
        day = int(m.group(1))
        month = _month_from_word(m.group(2))
        if month:
            d = _safe_date(today.year, month, day)
            if d:
                if d < today:
                    d = _safe_date(today.year + 1, month, day) or d
                return _fmt_date(d)

    for stem, wd in _WEEKDAYS.items():
        if stem in t:
            days_ahead = (wd - today.weekday()) % 7
            return _fmt_date(today + timedelta(days=days_ahead))

    return None


def parse_date_range(messages: list[str], today: date) -> ParsedDateTime:
    """Разбирает диапазон дат проживания из реплик клиента (от новых к старым).

    Поддерживает: «с 5 по 7 июля», «5–7 июля», «5–7.07», «с 5.07 по 7.07»,
    «заезд 5.07, выезд 7.07». Возвращает {check_in, check_out} (частично).
    """
    result: ParsedDateTime = {}
    for text in reversed(messages):
        t = text.lower()

        # «5–7 июля» / «5 по 7 июля» — один месяц на оба числа.
        m = re.search(
            r"\bс?\s*(\d{1,2})\s*(?:[-–—]|по|до)\s*(\d{1,2})\s+([а-я]+)", t
        )
        if m:
            month = _month_from_word(m.group(3))
            if month:
                d1 = _safe_date(today.year, month, int(m.group(1)))
                d2 = _safe_date(today.year, month, int(m.group(2)))
                if d1 and d2:
                    if d1 < today:
                        d1 = _safe_date(today.year + 1, month, int(m.group(1))) or d1
                        d2 = _safe_date(today.year + 1, month, int(m.group(2))) or d2
                    result.setdefault("check_in", _fmt_date(d1))
                    result.setdefault("check_out", _fmt_date(d2))
                    return result

        # «с 5.07 по 7.07» / «5.07–7.07».
        m = re.search(
            r"\bс?\s*(\d{1,2})[./](\d{1,2})\s*(?:[-–—]|по|до)\s*(\d{1,2})[./](\d{1,2})", t
        )
        if m:
            d1 = _safe_date(today.year, int(m.group(2)), int(m.group(1)))
            d2 = _safe_date(today.year, int(m.group(4)), int(m.group(3)))
            if d1 and d2:
                if d1 < today:
                    d1 = _safe_date(today.year + 1, int(m.group(2)), int(m.group(1))) or d1
                    d2 = _safe_date(today.year + 1, int(m.group(4)), int(m.group(3))) or d2
                result.setdefault("check_in", _fmt_date(d1))
                result.setdefault("check_out", _fmt_date(d2))
                return result

        # «заезд ... выезд ...» — два отдельных слова-якоря.
        m_in = re.search(r"(?:заезд|заселени\w*|с)\s+(\d{1,2})[./](\d{1,2})", t)
        m_out = re.search(r"(?:выезд|выселени\w*|по|до)\s+(\d{1,2})[./](\d{1,2})", t)
        if m_in and "check_in" not in result:
            d = _safe_date(today.year, int(m_in.group(2)), int(m_in.group(1)))
            if d:
                result["check_in"] = _fmt_date(d if d >= today else _safe_date(today.year + 1, int(m_in.group(2)), int(m_in.group(1))) or d)
        if m_out and "check_out" not in result:
            d = _safe_date(today.year, int(m_out.group(2)), int(m_out.group(1)))
            if d:
                result["check_out"] = _fmt_date(d if d >= today else _safe_date(today.year + 1, int(m_out.group(2)), int(m_out.group(1))) or d)
        if "check_in" in result and "check_out" in result:
            return result

    return result


def _parse_time(text: str) -> ParsedDateTime:
    """Достаёт время начала/конца. Ключи: time_from, time_to."""
    t = text.lower()
    result: ParsedDateTime = {}

    def hm(h: str, mi: Optional[str]) -> Optional[str]:
        hh = int(h)
        mm = int(mi) if mi else 0
        if 0 <= hh <= 23 and 0 <= mm <= 59:
            return _fmt_time(hh, mm)
        return None

    m = re.search(
        r"(?:с\s*)?(\d{1,2})(?:[:.](\d{2}))?\s*(?:до|по)\s*(\d{1,2})(?:[:.](\d{2}))?",
        t,
    )
    if not m:
        m = re.search(r"(\d{1,2}):(\d{2})\s*[-–—]\s*(\d{1,2}):(\d{2})", t)
    if m:
        tf = hm(m.group(1), m.group(2))
        tt = hm(m.group(3), m.group(4))
        if tf:
            result["time_from"] = tf
        if tt:
            result["time_to"] = tt
        if tf or tt:
            return result

    dur = None
    m = re.search(r"\bна\s+(\d{1,2})\s*час", t)
    if m:
        dur = int(m.group(1))
    elif re.search(r"\bна\s+час", t):
        dur = 1

    m = re.search(r"\b(?:в|к)\s*(\d{1,2})(?:[:.](\d{2}))?(?:\s*час)?\b", t)
    if not m:
        m = re.search(r"\b(\d{1,2}):(\d{2})\b", t)
    if m:
        tf = hm(m.group(1), m.group(2))
        if tf:
            result["time_from"] = tf
            if dur:
                start_h = int(tf[:2])
                end_h = (start_h + dur) % 24
                result["time_to"] = _fmt_time(end_h, int(tf[3:]))

    return result


def _parse_relative(text: str, now: datetime) -> ParsedDateTime:
    """Относительное смещение: «через час», «через 30 минут», «через полчаса»."""
    t = text.lower()
    delta = None
    if "через полчаса" in t:
        delta = 30
    else:
        m = re.search(r"через\s+(\d{1,3})\s*(?:час\w*|ч)\b", t)
        if m:
            delta = int(m.group(1)) * 60
        elif re.search(r"\bчерез\s+час\w*\b", t):
            delta = 60
        else:
            m = re.search(r"через\s+(\d{1,3})\s*(?:минут\w*|мин)\b", t)
            if m:
                delta = int(m.group(1))
    if delta is None:
        return {}

    target = now + timedelta(minutes=delta)
    return {"date": _fmt_date(target.date()), "time_from": _fmt_time(target.hour, target.minute)}


def parse_user_datetime(messages: list[str], now: datetime) -> ParsedDateTime:
    """Разбирает дату/время услуги из сообщений клиента (для service-броней)."""
    today = now.date()
    result: ParsedDateTime = {}
    for text in reversed(messages):
        if "time_from" not in result:
            rel = _parse_relative(text, now)
            if rel:
                result.setdefault("date", rel["date"])
                result["time_from"] = rel["time_from"]
        if "date" not in result:
            d = _parse_date(text, today)
            if d:
                result["date"] = d
        if "time_from" not in result:
            tt = _parse_time(text)
            if "time_from" in tt:
                result["time_from"] = tt["time_from"]
                if "time_to" in tt:
                    result["time_to"] = tt["time_to"]
        if "date" in result and "time_from" in result:
            break
    return result
