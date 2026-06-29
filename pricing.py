"""Расчёт стоимости брони. Вся арифметика — здесь (в коде), не в модели.

Цена и единица измерения берутся из услуги (настройки дашборда):
- unit="night": проживание = кол-во ночей × цена (минимум 1 ночь);
- unit="hour":  активность = кол-во часов × цена (начатый час округляем вверх);
- unit="event": фиксированная цена за событие/аренду.
"""
from datetime import date
from math import ceil
from typing import Optional


def nights_between(check_in: str, check_out: str) -> int:
    """Кол-во ночей между датами (минимум 1)."""
    try:
        d1 = date.fromisoformat(check_in)
        d2 = date.fromisoformat(check_out)
    except (TypeError, ValueError):
        return 1
    return max(1, (d2 - d1).days)


def hours_between(minutes: int) -> int:
    return max(1, ceil(minutes / 60))


def booking_amount(
    service: dict,
    *,
    minutes: Optional[int] = None,
    check_in: Optional[str] = None,
    check_out: Optional[str] = None,
) -> int:
    """Стоимость брони в тенге по услуге и длительности."""
    price = int(service.get("price", 0))
    unit = service.get("unit", "event")

    if unit == "night":
        return nights_between(check_in or "", check_out or "") * price
    if unit == "hour":
        return hours_between(minutes or 0) * price
    # event — фиксированная цена.
    return price
