from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.core.security import Principal, require_write_role
from app.retrieval.pipeline import knowledge_pipeline
from app.schemas import ExecutionPlan
from app.tools.base import ToolResult
from app.tools.read_tools import AnalyticsTool, AttendanceTool, BookingTool, MembershipTool, RevenueTool
from app.tools.write_tools import BookingCancellationTool, CRMUpdateTool, MembershipExtensionTool, NotificationTool


class ToolRouter:
    def __init__(self) -> None:
        self.read_tools = {
            "revenue_query": RevenueTool(),
            "membership_query": MembershipTool(),
            "booking_query": BookingTool(),
            "analytics_query": AnalyticsTool(),
            "attendance_query": AttendanceTool(),
        }
        self.write_tools = {
            "crm_update": CRMUpdateTool(),
            "membership_extension": MembershipExtensionTool(),
            "booking_cancellation": BookingCancellationTool(),
            "notification_dispatch": NotificationTool(),
        }

    async def run_read(self, intent: str, db: AsyncSession, principal: Principal, params: dict) -> ToolResult:
        if intent == "knowledge_base_query":
            result = await knowledge_pipeline.search(params.get("question") or params.get("query") or "", principal.vendor_id)
            return ToolResult(result.data, "Knowledge base results found", cached=result.cached)
        tool = self.read_tools.get(intent)
        if not tool:
            raise AppError(400, "invalid_input", "Unsupported read intent.", "Try a revenue, membership, booking, analytics, attendance, or help query.")
        return await tool.run(db, principal, params)

    async def plan_write(self, intent: str, db: AsyncSession, principal: Principal, params: dict) -> ExecutionPlan:
        require_write_role(principal)
        tool = self.write_tools.get(intent)
        if not tool:
            raise AppError(400, "invalid_input", "Unsupported write intent.", "Try a CRM update, membership extension, booking cancellation, or notification request.")
        return await tool.plan(db, principal, params)


tool_router = ToolRouter()
