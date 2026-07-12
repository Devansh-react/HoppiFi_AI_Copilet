from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.core.security import Principal
from app.db.models import Attendance, Booking, Membership, Payment, User
from app.services.cache import cache_service
from app.tools.base import ToolResult
from app.tools.utils import ensure_resource_access, parse_date, parse_time_range, percent_change


class RevenueTool:
    name = "revenue"

    async def run(self, db: AsyncSession, principal: Principal, params: dict[str, Any]) -> ToolResult:
        start, end, range_key = parse_time_range(params.get("time_range"))
        sport = params.get("sport")
        venue_id = params.get("venue_id")
        payment_method = params.get("payment_method")
        ensure_resource_access(principal, venue_id=venue_id, sport=sport)
        cache_key = f"revenue:{principal.vendor_id}:{range_key}:{sport}:{venue_id}:{payment_method}"
        cached = await cache_service.get_json(cache_key)
        if cached:
            return ToolResult(cached, "Revenue data returned from cache", cached=True)
        try:
            filters = [Payment.vendor_id == principal.vendor_id, Payment.paid_at >= start, Payment.paid_at <= end]
            if sport:
                filters.append(Payment.sport == sport)
            if venue_id:
                filters.append(Payment.venue_id == venue_id)
            if payment_method:
                filters.append(Payment.payment_method == payment_method)

            total_result = await db.execute(select(func.coalesce(func.sum(Payment.amount), 0)).where(and_(*filters)))
            total = float(total_result.scalar_one() or 0)
            breakdown_result = await db.execute(
                select(Payment.sport, func.coalesce(func.sum(Payment.amount), 0))
                .where(and_(*filters))
                .group_by(Payment.sport)
            )
            method_result = await db.execute(
                select(Payment.payment_method, func.count(Payment.id))
                .where(and_(*filters))
                .group_by(Payment.payment_method)
                .order_by(func.count(Payment.id).desc())
            )
            data = {
                "total_revenue": total,
                "currency": "USD",
                "breakdown": [
                    {"sport": sport_name or "unspecified", "revenue": float(amount)}
                    for sport_name, amount in breakdown_result.all()
                ],
                "top_payment_methods": [
                    {"payment_method": method, "count": count}
                    for method, count in method_result.all()
                ],
            }
            await cache_service.set_json(cache_key, data, ttl_seconds=60 * 60)
            return ToolResult(data, f"Total revenue is {total:.2f}", cached=False)
        except Exception:
            cached = await cache_service.get_json(cache_key)
            if cached:
                cached["disclaimer"] = "Returned cached data because the database is unavailable."
                return ToolResult(cached, "Revenue data returned from cache", cached=True)
            raise AppError(503, "service_unavailable", "Service temporarily unavailable.", "Please retry shortly.")


class MembershipTool:
    name = "membership"

    async def run(self, db: AsyncSession, principal: Principal, params: dict[str, Any]) -> ToolResult:
        query_type = params.get("query_type", "active_members")
        user_id = params.get("user_id")
        membership_id = params.get("membership_id")
        cache_key = f"membership:{principal.vendor_id}:{query_type}:{user_id}:{membership_id}"
        cached = await cache_service.get_json(cache_key)
        if cached:
            return ToolResult(cached, "Membership data returned from cache", cached=True)
        try:
            filters = [Membership.vendor_id == principal.vendor_id]
            if user_id:
                filters.append(Membership.user_id == user_id)
            if membership_id:
                filters.append(Membership.id == membership_id)
            if query_type == "active_members":
                filters.append(Membership.status == "active")
            elif query_type == "expiring_soon":
                filters.extend([Membership.end_date >= datetime.now(UTC).date(), Membership.end_date <= datetime.now(UTC).date() + timedelta(days=30)])
            elif query_type == "renewal_candidates":
                filters.append(Membership.end_date <= datetime.now(UTC).date() + timedelta(days=7))
            result = await db.execute(
                select(Membership, User.name).join(User, User.id == Membership.user_id).where(and_(*filters)).limit(100)
            )
            memberships = [
                {
                    "membership_id": membership.id,
                    "user_id": membership.user_id,
                    "user_name": name,
                    "status": membership.status,
                    "expiration_date": membership.end_date.isoformat(),
                    "renewal_eligibility": membership.status in {"active", "expired"},
                }
                for membership, name in result.all()
            ]
            data = {"memberships": memberships, "count": len(memberships)}
            await cache_service.set_json(cache_key, data, ttl_seconds=5 * 60)
            return ToolResult(data, f"{len(memberships)} memberships found", cached=False)
        except Exception as exc:
            raise AppError(503, "service_unavailable", "Unable to fetch membership data; try again later", "Please retry shortly.") from exc


class BookingTool:
    name = "booking"

    async def run(self, db: AsyncSession, principal: Principal, params: dict[str, Any]) -> ToolResult:
        start, end, range_key = parse_time_range(params.get("time_range"))
        sport = params.get("sport")
        venue_id = params.get("venue_id")
        user_id = params.get("user_id")
        status = params.get("status")
        ensure_resource_access(principal, venue_id=venue_id, sport=sport)
        cache_key = f"booking:{principal.vendor_id}:{range_key}:{sport}:{venue_id}:{user_id}:{status}"
        cached = await cache_service.get_json(cache_key)
        if cached:
            return ToolResult(cached, "Booking data returned from cache", cached=True)
        try:
            filters = [Booking.vendor_id == principal.vendor_id, Booking.starts_at >= start, Booking.starts_at <= end]
            if sport:
                filters.append(Booking.sport == sport)
            if venue_id:
                filters.append(Booking.venue_id == venue_id)
            if user_id:
                filters.append(Booking.user_id == user_id)
            if status:
                filters.append(Booking.status == status)
            result = await db.execute(
                select(Booking, User.name).outerjoin(User, User.id == Booking.user_id).where(and_(*filters)).order_by(Booking.starts_at).limit(100)
            )
            bookings = [
                {
                    "booking_id": booking.id,
                    "user_id": booking.user_id,
                    "user_name": name,
                    "venue_id": booking.venue_id,
                    "sport": booking.sport,
                    "starts_at": booking.starts_at.isoformat(),
                    "ends_at": booking.ends_at.isoformat(),
                    "status": booking.status,
                    "cancellation_details": booking.cancellation_reason,
                }
                for booking, name in result.all()
            ]
            data = {"bookings": bookings, "count": len(bookings)}
            ttl = 10 * 60 if range_key == "today" else 60 * 60
            await cache_service.set_json(cache_key, data, ttl_seconds=ttl)
            return ToolResult(data, f"{len(bookings)} bookings found", cached=False)
        except Exception as exc:
            cached = await cache_service.get_json(cache_key)
            if cached:
                return ToolResult(cached, "Recent bookings returned from cache", cached=True)
            raise AppError(503, "service_unavailable", "Service temporarily unavailable.", "Please retry shortly.") from exc


class AnalyticsTool:
    name = "analytics"
    valid_metrics = {"attendance_rate", "trial_conversion", "churn_rate"}

    async def run(self, db: AsyncSession, principal: Principal, params: dict[str, Any]) -> ToolResult:
        metric = params.get("metric", "attendance_rate")
        if metric not in self.valid_metrics:
            raise AppError(400, "invalid_input", "Invalid analytics metric.", "Use attendance_rate, trial_conversion, or churn_rate.")
        start, end, range_key = parse_time_range(params.get("time_range"))
        cache_key = f"analytics:{principal.vendor_id}:{metric}:{range_key}"
        cached = await cache_service.get_json(cache_key)
        if cached:
            return ToolResult(cached, "Analytics returned from cache", cached=True)
        try:
            if metric == "attendance_rate":
                present = await db.scalar(select(func.count(Attendance.id)).where(Attendance.vendor_id == principal.vendor_id, Attendance.status == "present", Attendance.attendance_date >= start.date(), Attendance.attendance_date <= end.date())) or 0
                total = await db.scalar(select(func.count(Attendance.id)).where(Attendance.vendor_id == principal.vendor_id, Attendance.attendance_date >= start.date(), Attendance.attendance_date <= end.date())) or 0
                value = round((present / total) * 100, 2) if total else 0.0
            elif metric == "churn_rate":
                expired = await db.scalar(select(func.count(Membership.id)).where(Membership.vendor_id == principal.vendor_id, Membership.status == "expired")) or 0
                total = await db.scalar(select(func.count(Membership.id)).where(Membership.vendor_id == principal.vendor_id)) or 0
                value = round((expired / total) * 100, 2) if total else 0.0
            else:
                value = 0.0
            data = {"metric": metric, "value": value, "trend": [{"period": range_key, "value": value}], "comparison_to_previous_period": percent_change(value, value)}
            await cache_service.set_json(cache_key, data, ttl_seconds=24 * 60 * 60)
            return ToolResult(data, f"{metric.replace('_', ' ').title()} is {value}", cached=False)
        except Exception as exc:
            cached = await cache_service.get_json(cache_key)
            if cached:
                cached["approximate"] = True
                return ToolResult(cached, "Approximate analytics returned from cache", cached=True)
            raise AppError(503, "service_unavailable", "Service temporarily unavailable.", "Please retry shortly.") from exc


class AttendanceTool:
    name = "attendance"

    async def run(self, db: AsyncSession, principal: Principal, params: dict[str, Any]) -> ToolResult:
        attendance_date = parse_date(params.get("date"))
        sport = params.get("sport")
        venue_id = params.get("venue_id")
        ensure_resource_access(principal, venue_id=venue_id, sport=sport)
        cache_key = f"attendance:{principal.vendor_id}:{attendance_date}:{sport}:{venue_id}"
        cached = await cache_service.get_json(cache_key)
        if cached:
            return ToolResult(cached, "Attendance returned from cache", cached=True)
        try:
            filters = [Attendance.vendor_id == principal.vendor_id, Attendance.attendance_date == attendance_date]
            if sport:
                filters.append(Attendance.sport == sport)
            if venue_id:
                filters.append(Attendance.venue_id == venue_id)
            result = await db.execute(select(Attendance, User.name).join(User, User.id == Attendance.user_id).where(and_(*filters)).limit(200))
            records = [
                {"user_id": item.user_id, "user_name": name, "attendance_status": item.status, "sport": item.sport, "venue_id": item.venue_id}
                for item, name in result.all()
            ]
            data = {"attendance": records, "count": len(records)}
            if attendance_date < datetime.now(UTC).date():
                await cache_service.set_json(cache_key, data, ttl_seconds=24 * 60 * 60)
            return ToolResult(data, f"{len(records)} attendance records found", cached=False)
        except Exception:
            return ToolResult({"attendance": [], "count": 0}, "No attendance data available", cached=False)
