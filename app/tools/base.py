from dataclasses import dataclass
from typing import Any, Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import Principal


@dataclass
class ToolResult:
    data: dict[str, Any]
    response_summary: str
    cached: bool = False


class Tool(Protocol):
    name: str

    async def run(self, db: AsyncSession, principal: Principal, params: dict[str, Any]) -> ToolResult:
        ...
