from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from app.core.errors import AppError
from app.core.security import Principal, Role


def ensure_vendor_access(principal: Principal, vendor_id: str) -> None:
    if principal.vendor_id != vendor_id:
        raise AppError(403, "forbidden", "You do not have access to this vendor account.", "Switch accounts and retry.")


def ensure_resource_access(principal: Principal, venue_id: str | None = None, sport: str | None = None) -> None:
    if principal.role == Role.vendor_owner:
        return
    if venue_id and principal.assigned_venues and venue_id not in principal.assigned_venues:
        raise AppError(403, "forbidden", "You don't have permission to view this venue.", "Ask an owner for access.")
    if sport and principal.assigned_sports and sport not in principal.assigned_sports:
        raise AppError(403, "forbidden", "You don't have permission to view this sport.", "Ask an owner for access.")


def parse_time_range(value: str | None) -> tuple[datetime, datetime, str]:
    now = datetime.now(UTC)
    key = (value or "today").lower().strip()
    if key in {"today", "todays", "today's"}:
        start = datetime.combine(now.date(), time.min, tzinfo=UTC)
        return start, now, "today"
    if key in {"this week", "week"}:
        start_date = now.date() - timedelta(days=now.weekday())
        return datetime.combine(start_date, time.min, tzinfo=UTC), now, "this_week"
    if key in {"this month", "month"}:
        return datetime(now.year, now.month, 1, tzinfo=UTC), now, "this_month"
    if key in {"yesterday"}:
        target = now.date() - timedelta(days=1)
        return datetime.combine(target, time.min, tzinfo=UTC), datetime.combine(target, time.max, tzinfo=UTC), "yesterday"
    raise AppError(400, "invalid_input", "Invalid time range.", "Use today, this week, this month, yesterday, or a custom range.")


def parse_date(value: str | None) -> date:
    if not value:
        return datetime.now(UTC).date()
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise AppError(400, "invalid_input", "Invalid date.", "Use YYYY-MM-DD format.") from exc


def percent_change(current: float, previous: float) -> float:
    if previous == 0:
        return 0.0 if current == 0 else 100.0
    return round(((current - previous) / previous) * 100, 2)
