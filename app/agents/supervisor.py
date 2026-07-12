import time
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.intent import IntentDetector
from app.agents.response import response_generator
from app.agents.router import tool_router
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.security import Principal
from app.schemas import QueryResponse, WriteQueryResponse
from app.services.memory import memory_service
from app.tools.write_tools import plan_service


class SupervisorAgent:
    def __init__(self) -> None:
        self.intent_detector = IntentDetector()
        self._graph = self._build_graph()

    def _build_graph(self) -> Any | None:
        try:
            from langgraph.graph import END, StateGraph

            graph = StateGraph(dict)
            graph.add_node("detect_intent", lambda state: state)
            graph.add_node("route_tool", lambda state: state)
            graph.add_node("generate_response", lambda state: state)
            graph.set_entry_point("detect_intent")
            graph.add_edge("detect_intent", "route_tool")
            graph.add_edge("route_tool", "generate_response")
            graph.add_edge("generate_response", END)
            return graph.compile()
        except Exception:
            return None

    async def handle_read(
        self,
        db: AsyncSession,
        principal: Principal,
        query: str,
        session_id: str,
        request_id: str,
        use_context: bool,
    ) -> QueryResponse:
        start = time.perf_counter()
        intent = await self.intent_detector.detect(query, write_mode=False)
        if intent.confidence < self.intent_detector.threshold or intent.operation_type == "ambiguous":
            return QueryResponse(
                request_id=request_id,
                status="clarification_required",
                intent="ambiguous",
                data={"confidence": intent.confidence},
                response_text="I need a little more detail before I can run that safely.",
                execution_time_ms=int((time.perf_counter() - start) * 1000),
                cached=False,
            )
        if intent.operation_type == "write":
            raise AppError(400, "invalid_input", "Write operations must use /write_query.", "Submit this request to the write query endpoint.")
        params = {**intent.parameters, "query": query}
        result = await tool_router.run_read(intent.intent, db, principal, params)
        response_text = response_generator.format_read(intent.intent, result.data, result.response_summary)
        await memory_service.append_turn(
            principal.vendor_id,
            session_id,
            {"query": query, "intent": intent.intent, "response_summary": result.response_summary, "data": result.data if use_context else {}},
        )
        return QueryResponse(
            request_id=request_id,
            status="success",
            intent=intent.intent,
            data=result.data,
            response_text=response_text,
            execution_time_ms=int((time.perf_counter() - start) * 1000),
            cached=result.cached,
        )

    async def handle_write(
        self,
        db: AsyncSession,
        principal: Principal,
        query: str,
        session_id: str,
        request_id: str,
    ) -> WriteQueryResponse:
        intent = await self.intent_detector.detect(query, write_mode=True)
        if intent.confidence < self.intent_detector.threshold or intent.operation_type != "write":
            raise AppError(400, "invalid_input", "Could not confidently identify a write operation.", "Clarify the entity and change you want to make.")
        plan = await tool_router.plan_write(intent.intent, db, principal, intent.parameters)
        plan_id = f"plan_{uuid4().hex[:12]}"
        expires_at = datetime.now(UTC) + timedelta(seconds=get_settings().plan_ttl_seconds)
        plan_data = plan.model_dump(exclude_none=True)
        await plan_service.store(plan_id, principal.vendor_id, session_id, intent.intent, plan_data, expires_at)
        await memory_service.append_turn(
            principal.vendor_id,
            session_id,
            {"query": query, "intent": intent.intent, "response_summary": "Execution plan generated", "plan_id": plan_id},
        )
        return WriteQueryResponse(
            request_id=request_id,
            status="plan_generated",
            plan_id=plan_id,
            intent=intent.intent,
            execution_plan=plan_data,
            plan_expires_at=expires_at,
            requires_approval=True,
            explanation=response_generator.explain_plan(intent.intent, plan_data),
        )


supervisor_agent = SupervisorAgent()
