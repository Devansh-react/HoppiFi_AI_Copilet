from datetime import UTC, datetime
from typing import Any

from app.core.config import get_settings
from app.services.cache import cache_service


class MemoryService:
    def conversation_key(self, vendor_id: str, session_id: str) -> str:
        return f"session:{vendor_id}:{session_id}:conversation"

    def state_key(self, vendor_id: str, session_id: str) -> str:
        return f"session:{vendor_id}:{session_id}:state"

    async def get_conversation(self, vendor_id: str, session_id: str) -> list[dict[str, Any]]:
        return await cache_service.get_json(self.conversation_key(vendor_id, session_id)) or []

    async def append_turn(self, vendor_id: str, session_id: str, item: dict[str, Any]) -> None:
        settings = get_settings()
        history = await self.get_conversation(vendor_id, session_id)
        history.append({**item, "timestamp": datetime.now(UTC).isoformat()})
        await cache_service.set_json(self.conversation_key(vendor_id, session_id), history[-5:], settings.conversation_ttl_seconds)

    async def get_history(self, vendor_id: str, session_id: str, limit: int) -> list[dict[str, Any]]:
        history = await self.get_conversation(vendor_id, session_id)
        return history[-limit:]


memory_service = MemoryService()
