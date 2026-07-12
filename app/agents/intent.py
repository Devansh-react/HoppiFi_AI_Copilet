import json
import re
from typing import Any

from app.core.config import get_settings
from app.schemas import IntentResult
from app.tools.write_tools import extract_duration_days


class IntentDetector:
    threshold = 0.85

    async def detect(self, query: str, write_mode: bool = False) -> IntentResult:
        llm_result = await self._detect_with_mistral(query)
        if llm_result and llm_result.confidence >= self.threshold:
            return llm_result
        return self._detect_with_rules(query, write_mode)

    async def _detect_with_mistral(self, query: str) -> IntentResult | None:
        settings = get_settings()
        if not settings.mistral_api_key:
            return None
        try:
            from langchain_mistralai import ChatMistralAI
            from pydantic import SecretStr

            llm = ChatMistralAI(
                model_name=settings.mistral_model,
                api_key=SecretStr(settings.mistral_api_key),
                temperature=0.1,
                max_retries=1,
                timeout=25,
            )
            prompt = (
                "Classify the CRM copilot query as JSON with keys intent, operation_type, confidence, parameters, "
                "requires_approval. Valid intents: revenue_query, membership_query, booking_query, attendance_query, "
                "analytics_query, knowledge_base_query, crm_update, membership_extension, booking_cancellation, "
                "staff_assignment, notification_dispatch, help, system_status, ambiguous. "
                f"Query: {query}"
            )
            response = await llm.ainvoke(prompt)
            content = response.content if isinstance(response.content, str) else str(response.content)
            data = json.loads(content.strip().strip("`").removeprefix("json"))
            return IntentResult(**data)
        except Exception:
            return None

    def _detect_with_rules(self, query: str, write_mode: bool) -> IntentResult:
        text = query.lower()
        params: dict[str, Any] = {}
        time_range = self._time_range(text)
        if time_range:
            params["time_range"] = time_range
        sport = self._sport(text)
        if sport:
            params["sport"] = sport

        if any(word in text for word in ["extend", "renew"]) and "membership" in text:
            params["duration_days"] = extract_duration_days(query) or 30
            name_match = re.search(r"extend\s+([A-Za-z]+)", query)
            if name_match:
                params["target_user_name"] = name_match.group(1)
            return IntentResult(intent="membership_extension", operation_type="write", confidence=0.92, parameters=params, requires_approval=True)
        if any(word in text for word in ["cancel", "delete"]) and "booking" in text:
            booking_match = re.search(r"(booking[_\s-]?[A-Za-z0-9]+)", query, re.IGNORECASE)
            if booking_match:
                params["target_booking_id"] = booking_match.group(1).replace(" ", "_")
            return IntentResult(intent="booking_cancellation", operation_type="write", confidence=0.9, parameters=params, requires_approval=True)
        if any(word in text for word in ["send", "notify", "notification", "reminder"]):
            return IntentResult(intent="notification_dispatch", operation_type="write", confidence=0.9, parameters=params, requires_approval=True)
        if any(word in text for word in ["update", "change", "set"]) and write_mode:
            return IntentResult(intent="crm_update", operation_type="write", confidence=0.86, parameters=params, requires_approval=True)
        if "revenue" in text or "payment" in text or "sales" in text:
            return IntentResult(intent="revenue_query", operation_type="read", confidence=0.95, parameters=params)
        if "membership" in text or "members" in text:
            if "expiring" in text:
                params["query_type"] = "expiring_soon"
            elif "renewal" in text:
                params["query_type"] = "renewal_candidates"
            else:
                params["query_type"] = "active_members"
            return IntentResult(intent="membership_query", operation_type="read", confidence=0.94, parameters=params)
        if "booking" in text:
            return IntentResult(intent="booking_query", operation_type="read", confidence=0.94, parameters=params)
        if "attendance" in text or "present" in text or "absent" in text:
            return IntentResult(intent="attendance_query", operation_type="read", confidence=0.91, parameters=params)
        if "analytics" in text or "churn" in text or "conversion" in text or "attendance rate" in text:
            params["metric"] = "churn_rate" if "churn" in text else "trial_conversion" if "conversion" in text else "attendance_rate"
            return IntentResult(intent="analytics_query", operation_type="read", confidence=0.9, parameters=params)
        if "help" in text or "faq" in text or "how" in text or "best practice" in text:
            return IntentResult(intent="knowledge_base_query", operation_type="read", confidence=0.88, parameters={"question": query})
        return IntentResult(intent="ambiguous", operation_type="ambiguous", confidence=0.5, parameters={})

    def _time_range(self, text: str) -> str | None:
        for value in ("today", "this week", "this month", "yesterday"):
            if value in text:
                return value
        return None

    def _sport(self, text: str) -> str | None:
        for sport in ("badminton", "cricket", "football", "tennis", "swimming"):
            if sport in text:
                return sport
        return None
