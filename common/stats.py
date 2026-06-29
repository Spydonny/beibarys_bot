"""Статистика продаж: вся арифметика тут (в коде), а не в модели/фронте.

Выручка считается только по подтверждённым/завершённым броням — заявки в
статусе pending в продажи не попадают.
"""
from datetime import timedelta

from common.config import now_kz
from common.db import bookings_col, sessions_col

# Статусы, которые считаем «состоявшейся продажей».
REVENUE_STATUSES = ["confirmed", "completed"]


def _sum_bookings(query: dict) -> tuple[int, int]:
    """(кол-во броней, сумма выручки) по фильтру (только продажи)."""
    q = {**query, "status": {"$in": REVENUE_STATUSES}}
    pipeline = [
        {"$match": q},
        {"$group": {"_id": None, "count": {"$sum": 1}, "amount": {"$sum": "$amount"}}},
    ]
    result = list(bookings_col().aggregate(pipeline))
    if result:
        return result[0]["count"], result[0]["amount"] or 0
    return 0, 0


def _period_query(period: str) -> dict:
    now = now_kz()
    if period == "today":
        return {"created_at": {"$gte": now.strftime("%Y-%m-%d")}}
    if period == "week":
        return {"created_at": {"$gte": (now - timedelta(days=7)).isoformat()}}
    if period == "month":
        return {"created_at": {"$gte": (now - timedelta(days=30)).isoformat()}}
    return {}


def get_stats(period: str = "today") -> tuple[int, int, int]:
    """(кол-во броней, выручка, диалогов за сегодня) — по KZ-времени."""
    count, revenue = _sum_bookings(_period_query(period))
    today_iso = now_kz().strftime("%Y-%m-%d")
    dialogs = sessions_col().count_documents({"created_at": {"$gte": today_iso}})
    return count, revenue, dialogs


def get_owner_metrics() -> dict:
    """Готовые цифры для дашборда/владельца — вся арифметика посчитана здесь."""
    now = now_kz()
    today_b, today_r, today_d = get_stats("today")
    week_b, week_r, _ = get_stats("week")
    month_b, month_r, _ = get_stats("month")

    prev_week_b, prev_week_r = _sum_bookings({
        "created_at": {
            "$gte": (now - timedelta(days=14)).isoformat(),
            "$lt": (now - timedelta(days=7)).isoformat(),
        }
    })

    avg_check = round(month_r / month_b) if month_b else 0
    revenue_per_day_week = round(week_r / 7)
    week_delta = week_r - prev_week_r
    week_delta_pct = round((week_r - prev_week_r) / prev_week_r * 100) if prev_week_r else None

    # Заявки, ожидающие обработки менеджером.
    pending = bookings_col().count_documents({"status": "pending"})

    return {
        "today_bookings": today_b,
        "today_revenue": today_r,
        "today_dialogs": today_d,
        "week_bookings": week_b,
        "week_revenue": week_r,
        "month_bookings": month_b,
        "month_revenue": month_r,
        "avg_check": avg_check,
        "revenue_per_day_week": revenue_per_day_week,
        "prev_week_revenue": prev_week_r,
        "week_delta": week_delta,
        "week_delta_pct": week_delta_pct,
        "pending_bookings": pending,
    }


def revenue_timeseries(days: int = 30) -> list[dict]:
    """Выручка и кол-во продаж по дням за последние `days` дней."""
    now = now_kz()
    since = (now - timedelta(days=days)).isoformat()
    pipeline = [
        {"$match": {"status": {"$in": REVENUE_STATUSES}, "created_at": {"$gte": since}}},
        {"$group": {
            "_id": {"$substr": ["$created_at", 0, 10]},  # YYYY-MM-DD
            "revenue": {"$sum": "$amount"},
            "count": {"$sum": 1},
        }},
        {"$sort": {"_id": 1}},
    ]
    rows = list(bookings_col().aggregate(pipeline))
    return [{"date": r["_id"], "revenue": r["revenue"] or 0, "count": r["count"]} for r in rows]


def revenue_by_service(days: int = 30) -> list[dict]:
    """Разбивка продаж по услугам за последние `days` дней."""
    now = now_kz()
    since = (now - timedelta(days=days)).isoformat()
    pipeline = [
        {"$match": {"status": {"$in": REVENUE_STATUSES}, "created_at": {"$gte": since}}},
        {"$group": {
            "_id": {"key": "$service_key", "label": "$service_label"},
            "revenue": {"$sum": "$amount"},
            "count": {"$sum": 1},
        }},
        {"$sort": {"revenue": -1}},
    ]
    rows = list(bookings_col().aggregate(pipeline))
    return [
        {
            "service_key": r["_id"].get("key"),
            "service_label": r["_id"].get("label") or r["_id"].get("key"),
            "revenue": r["revenue"] or 0,
            "count": r["count"],
        }
        for r in rows
    ]
