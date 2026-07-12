from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from app.core.config import get_settings


class QueryRequest(BaseModel):
    query: str
    session_id: str
    vendor_id: str
    conversation_context: bool = True

    @field_validator("query")
    @classmethod
    def validate_query(cls, value: str) -> str:
        value = value.strip()
        max_query_length = get_settings().max_query_length
        if not value:
            raise ValueError("Query cannot be empty")
        if len(value) > max_query_length:
            raise ValueError(f"Query is too long (max {max_query_length} characters)")
        return value


class QueryResponse(BaseModel):
    request_id: str
    status: Literal["success", "clarification_required"]
    intent: str
    data: dict[str, Any]
    response_text: str
    execution_time_ms: int
    cached: bool


class WriteQueryRequest(BaseModel):
    query: str
    session_id: str
    vendor_id: str

    @field_validator("query")
    @classmethod
    def validate_query(cls, value: str) -> str:
        value = value.strip()
        max_query_length = get_settings().max_query_length
        if not value:
            raise ValueError("Query cannot be empty")
        if len(value) > max_query_length:
            raise ValueError(f"Query is too long (max {max_query_length} characters)")
        return value


class ExecutionPlan(BaseModel):
    operation_type: str
    target_user_id: str | None = None
    target_user_name: str | None = None
    target_booking_id: str | None = None
    target_entity_type: str | None = None
    target_entity_id: str | None = None
    duration_days: int | None = None
    current_end_date: str | None = None
    new_end_date: str | None = None
    updates: dict[str, Any] | None = None
    estimated_impact: str
    rollback_strategy: str


class WriteQueryResponse(BaseModel):
    request_id: str
    status: Literal["plan_generated"]
    plan_id: str
    intent: str
    execution_plan: dict[str, Any]
    plan_expires_at: datetime
    requires_approval: bool = True
    explanation: str


class ApprovePlanRequest(BaseModel):
    plan_id: str
    vendor_id: str
    session_id: str
    action: Literal["approve", "reject"]


class ApprovePlanResponse(BaseModel):
    request_id: str
    status: Literal["success"]
    action: Literal["approve", "reject"]
    message: str
    execution_details: dict[str, Any]
    audit_id: str


class HistoryItem(BaseModel):
    query: str
    intent: str
    timestamp: datetime
    response_summary: str


class HistoryResponse(BaseModel):
    queries: list[HistoryItem]


class IntentResult(BaseModel):
    intent: str
    operation_type: Literal["read", "write", "meta", "ambiguous"]
    confidence: float = Field(ge=0, le=1)
    parameters: dict[str, Any] = {}
    requires_approval: bool = False
