from datetime import UTC, datetime
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.supervisor import supervisor_agent
from app.api.deps import assert_vendor_matches, enforce_kb_limit, enforce_standard_limits
from app.core.errors import AppError
from app.core.security import Principal, get_principal, reject_prompt_injection, require_write_role
from app.db.session import get_db_session
from app.schemas import (
    ApprovePlanRequest,
    ApprovePlanResponse,
    HistoryItem,
    HistoryResponse,
    QueryRequest,
    QueryResponse,
    WriteQueryRequest,
    WriteQueryResponse,
)
from app.services.audit import audit_service
from app.services.cache import cache_service
from app.services.memory import memory_service
from app.tools.write_tools import execute_plan, plan_service

router = APIRouter()


@router.post("/query", response_model=QueryResponse, openapi_extra={"security": [{"bearerAuth": []}]})
async def query(
    payload: QueryRequest,
    request: Request,
    principal: Annotated[Principal, Depends(get_principal)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> QueryResponse:
    assert_vendor_matches(principal, payload.vendor_id)
    reject_prompt_injection(payload.query)
    await enforce_standard_limits(payload.vendor_id, payload.session_id)
    if any(term in payload.query.lower() for term in ("help", "faq", "how", "best practice")):
        await enforce_kb_limit(payload.vendor_id)
    lock_key = f"lock:session:{payload.vendor_id}:{payload.session_id}"
    if not await cache_service.acquire_lock(lock_key, 30):
        raise AppError(409, "conflict", "Request in progress; please wait", "Retry after the current request completes.")
    try:
        return await supervisor_agent.handle_read(
            db=db,
            principal=principal,
            query=payload.query,
            session_id=payload.session_id,
            request_id=request.state.request_id,
            use_context=payload.conversation_context,
        )
    finally:
        await cache_service.release_lock(lock_key)


@router.post("/write_query", response_model=WriteQueryResponse, openapi_extra={"security": [{"bearerAuth": []}]})
async def write_query(
    payload: WriteQueryRequest,
    request: Request,
    principal: Annotated[Principal, Depends(get_principal)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> WriteQueryResponse:
    assert_vendor_matches(principal, payload.vendor_id)
    require_write_role(principal)
    reject_prompt_injection(payload.query)
    await enforce_standard_limits(payload.vendor_id, payload.session_id)
    lock_key = f"lock:session:{payload.vendor_id}:{payload.session_id}"
    if not await cache_service.acquire_lock(lock_key, 30):
        raise AppError(409, "conflict", "Request in progress; please wait", "Retry after the current request completes.")
    try:
        response = await supervisor_agent.handle_write(
            db=db,
            principal=principal,
            query=payload.query,
            session_id=payload.session_id,
            request_id=request.state.request_id,
        )
        await audit_service.log(
            db=None,
            principal=principal,
            operation_type=response.execution_plan["operation_type"],
            entity_ids={"plan_id": response.plan_id},
            execution_plan=response.execution_plan,
            approval_decision="pending",
            execution_result={"status": "plan_generated"},
        )
        return response
    finally:
        await cache_service.release_lock(lock_key)


@router.post("/approve_plan", response_model=ApprovePlanResponse, openapi_extra={"security": [{"bearerAuth": []}]})
async def approve_plan(
    payload: ApprovePlanRequest,
    request: Request,
    principal: Annotated[Principal, Depends(get_principal)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> ApprovePlanResponse:
    assert_vendor_matches(principal, payload.vendor_id)
    require_write_role(principal)
    await enforce_standard_limits(payload.vendor_id, payload.session_id)
    stored = await plan_service.get(payload.plan_id)
    if stored["vendor_id"] != payload.vendor_id or stored["session_id"] != payload.session_id:
        raise AppError(403, "forbidden", "Approval must come from the same vendor and session.", "Regenerate the plan in this session.")
    plan = stored["plan"]
    if payload.action == "reject":
        await plan_service.delete(payload.plan_id)
        audit_id = await audit_service.log(
            db=db,
            principal=principal,
            operation_type=plan["operation_type"],
            entity_ids={"plan_id": payload.plan_id},
            execution_plan=plan,
            approval_decision="reject",
            execution_result={"status": "rejected"},
        )
        return ApprovePlanResponse(
            request_id=request.state.request_id,
            status="success",
            action="reject",
            message="Execution plan rejected",
            execution_details={"plan_id": payload.plan_id, "rejected_at": datetime.now(UTC).isoformat()},
            audit_id=audit_id,
        )
    execution_details = await execute_plan(db, principal, plan)
    await plan_service.delete(payload.plan_id)
    audit_id = await audit_service.log(
        db=db,
        principal=principal,
        operation_type=plan["operation_type"],
        entity_ids={"plan_id": payload.plan_id},
        execution_plan=plan,
        approval_decision="approve",
        execution_result=execution_details,
    )
    message = "Membership extended successfully" if plan["operation_type"] == "membership_extension" else "Operation executed successfully"
    return ApprovePlanResponse(
        request_id=request.state.request_id,
        status="success",
        action="approve",
        message=message,
        execution_details=execution_details,
        audit_id=audit_id,
    )


@router.get("/history", response_model=HistoryResponse, openapi_extra={"security": [{"bearerAuth": []}]})
async def history(
    principal: Annotated[Principal, Depends(get_principal)],
    session_id: str = Query(...),
    vendor_id: str = Query(...),
    limit: int = Query(default=10, ge=1, le=100),
) -> HistoryResponse:
    assert_vendor_matches(principal, vendor_id)
    await enforce_standard_limits(vendor_id, session_id)
    items = await memory_service.get_history(vendor_id, session_id, limit)
    return HistoryResponse(
        queries=[
            HistoryItem(
                query=item["query"],
                intent=item["intent"],
                timestamp=datetime.fromisoformat(item["timestamp"]),
                response_summary=item.get("response_summary", ""),
            )
            for item in items
        ]
    )
