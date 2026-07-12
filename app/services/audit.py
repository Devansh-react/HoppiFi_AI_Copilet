from datetime import UTC, datetime
from typing import Any
from uuid import uuid4
import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import Principal, mask_pii
from app.db.models import AuditLog
from app.services.jobs import JobQueue, job_publisher

logger = logging.getLogger(__name__)


class AuditService:
    async def log(
        self,
        db: AsyncSession | None,
        principal: Principal,
        operation_type: str,
        entity_ids: dict[str, Any],
        execution_plan: dict[str, Any] | None = None,
        approval_decision: str | None = None,
        execution_result: dict[str, Any] | None = None,
        before_values: dict[str, Any] | None = None,
        after_values: dict[str, Any] | None = None,
        error_message: str | None = None,
    ) -> str:
        audit_id = f"audit_{uuid4().hex[:12]}"
        payload = {
            "id": audit_id,
            "timestamp": datetime.now(UTC).isoformat(),
            "vendor_id": principal.vendor_id,
            "role": principal.role.value,
            "operation_type": operation_type,
            "entity_ids": entity_ids,
            "before_values": self._mask_map(before_values),
            "after_values": self._mask_map(after_values),
            "execution_plan": execution_plan,
            "approval_decision": approval_decision,
            "execution_result": execution_result,
            "error_message": error_message,
        }
        await job_publisher.publish(JobQueue.audit, payload)
        if db is not None:
            try:
                db.add(AuditLog(**payload))
                await db.commit()
            except Exception as exc:
                await db.rollback()
                logger.info("Audit DB persistence deferred/unavailable: %s", exc)
        return audit_id

    def _mask_map(self, value: dict[str, Any] | None) -> dict[str, Any] | None:
        if value is None:
            return None
        return {key: mask_pii(val) for key, val in value.items()}


audit_service = AuditService()
