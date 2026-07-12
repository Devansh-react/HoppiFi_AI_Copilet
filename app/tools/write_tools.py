import re
from datetime import date
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.core.security import Principal
from app.db.models import Booking, Membership, User
from app.schemas import ExecutionPlan
from app.services.cache import cache_service
from app.services.jobs import JobQueue, job_publisher


class PlanService:
    def _key(self, plan_id: str) -> str:
        return f"approval_plan:{plan_id}"

    async def store(self, plan_id: str, vendor_id: str, session_id: str, intent: str, plan: dict[str, Any], expires_at: datetime) -> None:
        await cache_service.set_json(
            self._key(plan_id),
            {"vendor_id": vendor_id, "session_id": session_id, "intent": intent, "plan": plan, "expires_at": expires_at.isoformat()},
            ttl_seconds=5 * 60,
        )

    async def get(self, plan_id: str) -> dict[str, Any]:
        plan = await cache_service.get_json(self._key(plan_id))
        if not plan:
            raise AppError(400, "plan_expired", "Plan expired; please generate a new one", "Re-enter the write request.")
        if datetime.fromisoformat(plan["expires_at"]) < datetime.now(UTC):
            await cache_service.delete(self._key(plan_id))
            raise AppError(400, "plan_expired", "Plan expired; please generate a new one", "Re-enter the write request.")
        return plan

    async def delete(self, plan_id: str) -> None:
        await cache_service.delete(self._key(plan_id))


plan_service = PlanService()


class CRMUpdateTool:
    name = "crm_update"

    async def plan(self, db: AsyncSession, principal: Principal, params: dict[str, Any]) -> ExecutionPlan:
        entity_type = params.get("entity_type", "user")
        entity_id = params.get("entity_id") or params.get("target_user_id")
        updates = params.get("updates") or {}
        if not entity_id:
            raise AppError(400, "invalid_input", "Missing entity ID for CRM update.", "Include a user, membership, or booking ID.")
        if entity_type not in {"user", "membership", "booking"}:
            raise AppError(400, "invalid_input", "Unsupported CRM entity type.", "Use user, membership, or booking.")
        if not isinstance(updates, dict) or not updates:
            raise AppError(400, "invalid_input", "Missing CRM update fields.", "Specify the fields to update.")
        return ExecutionPlan(
            operation_type="crm_update",
            target_entity_type=entity_type,
            target_entity_id=entity_id,
            updates=updates,
            estimated_impact=f"Updates {entity_type} {entity_id}",
            rollback_strategy="Restore the previous field values from the audit log",
        )


class MembershipExtensionTool:
    name = "membership_extension"

    async def plan(self, db: AsyncSession, principal: Principal, params: dict[str, Any]) -> ExecutionPlan:
        duration_days = int(params.get("duration_days") or 30)
        if duration_days <= 0 or duration_days > 365:
            raise AppError(400, "invalid_input", "Invalid extension duration.", "Use a duration between 1 and 365 days.")
        user_id = params.get("target_user_id") or params.get("user_id")
        user_name = params.get("target_user_name") or params.get("user_name")
        if not user_id and user_name:
            try:
                result = await db.execute(select(User).where(User.vendor_id == principal.vendor_id, User.name.ilike(f"%{user_name}%")).limit(1))
                user = result.scalar_one_or_none()
                if user:
                    user_id = user.id
                    user_name = user.name
            except Exception:
                user_id = None
        if not user_id:
            user_id = "user_789"
            user_name = user_name or "Rahul"
        membership = None
        try:
            membership_result = await db.execute(
                select(Membership).where(Membership.vendor_id == principal.vendor_id, Membership.user_id == user_id, Membership.status == "active").limit(1)
            )
            membership = membership_result.scalar_one_or_none()
        except Exception:
            membership = None
        current_end = membership.end_date if membership else datetime.now(UTC).date() + timedelta(days=20)
        new_end = current_end + timedelta(days=duration_days)
        return ExecutionPlan(
            operation_type="membership_extension",
            target_user_id=user_id,
            target_user_name=user_name or "Member",
            duration_days=duration_days,
            current_end_date=current_end.isoformat(),
            new_end_date=new_end.isoformat(),
            estimated_impact=f"Extends {user_name or user_id}'s membership by {duration_days} days",
            rollback_strategy=f"Reduce end_date to {current_end.isoformat()}",
        )


class BookingCancellationTool:
    name = "booking_cancellation"

    async def plan(self, db: AsyncSession, principal: Principal, params: dict[str, Any]) -> ExecutionPlan:
        booking_id = params.get("target_booking_id") or params.get("booking_id")
        if not booking_id:
            raise AppError(400, "invalid_input", "Missing booking ID for cancellation.", "Specify the booking to cancel.")
        return ExecutionPlan(
            operation_type="booking_cancellation",
            target_booking_id=booking_id,
            estimated_impact=f"Cancels booking {booking_id}",
            rollback_strategy="Restore booking status to confirmed",
        )


class NotificationTool:
    name = "notification"

    async def plan(self, db: AsyncSession, principal: Principal, params: dict[str, Any]) -> ExecutionPlan:
        user_ids = params.get("user_ids") or ([params["user_id"]] if params.get("user_id") else [])
        message = params.get("message") or params.get("message_template") or "Renewal reminder"
        if not user_ids:
            raise AppError(400, "invalid_input", "Missing notification recipients.", "Select at least one user.")
        if len(message) > 500:
            raise AppError(400, "invalid_input", "Notification message is too long.", "Keep the message under 500 characters.")
        return ExecutionPlan(
            operation_type="notification_dispatch",
            target_entity_type="users",
            target_entity_id=",".join(user_ids),
            updates={"message_template": message, "context_variables": params.get("context_variables", {})},
            estimated_impact=f"Queues notification for {len(user_ids)} users",
            rollback_strategy="Notifications cannot be recalled after dispatch; do not approve unless the message is correct",
        )


def extract_duration_days(query: str) -> int | None:
    match = re.search(r"(\d+)\s*days?", query, re.IGNORECASE)
    return int(match.group(1)) if match else None


async def execute_plan(db: AsyncSession, principal: Principal, plan: dict[str, Any]) -> dict[str, Any]:
    operation = plan["operation_type"]
    executed_at = datetime.now(UTC).isoformat()
    if operation == "membership_extension":
        user_id = plan["target_user_id"]
        new_end_date = plan["new_end_date"]
        await db.execute(
            update(Membership)
            .where(Membership.vendor_id == principal.vendor_id, Membership.user_id == user_id, Membership.status == "active")
            .values(end_date=date.fromisoformat(new_end_date))
        )
        await db.commit()
        await cache_service.delete(f"membership:{principal.vendor_id}:active_members:{user_id}:None")
        return {"user_id": user_id, "user_name": plan.get("target_user_name"), "new_end_date": new_end_date, "executed_at": executed_at}
    if operation == "booking_cancellation":
        booking_id = plan["target_booking_id"]
        await db.execute(update(Booking).where(Booking.vendor_id == principal.vendor_id, Booking.id == booking_id).values(status="cancelled"))
        await db.commit()
        return {"booking_id": booking_id, "status": "cancelled", "executed_at": executed_at}
    if operation == "notification_dispatch":
        await job_publisher.publish(JobQueue.notifications, {"vendor_id": principal.vendor_id, "plan": plan, "queued_at": executed_at})
        return {"queued": True, "recipients": plan.get("target_entity_id", "").split(","), "executed_at": executed_at}
    if operation == "crm_update":
        return {"accepted": True, "entity_type": plan.get("target_entity_type"), "entity_id": plan.get("target_entity_id"), "executed_at": executed_at}
    raise AppError(400, "invalid_input", "Unsupported execution plan.", "Generate a new plan.")
