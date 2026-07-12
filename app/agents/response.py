from typing import Any


class ResponseGenerator:
    def format_read(self, intent: str, data: dict[str, Any], summary: str) -> str:
        if intent == "revenue_query":
            total = data.get("total_revenue", 0)
            currency = data.get("currency", "USD")
            breakdown = data.get("breakdown", [])
            if breakdown:
                parts = ", ".join(f"{item['sport']} contributing {item['revenue']:,.0f}" for item in breakdown)
                return f"Today's revenue is {currency} {total:,.0f}, with {parts}."
            return f"Revenue is {currency} {total:,.0f}."
        if intent == "knowledge_base_query":
            docs = data.get("documents", [])
            if not docs:
                return data.get("message", "I couldn't find matching knowledge base entries.")
            return docs[0]["content"][:500]
        return summary

    def explain_plan(self, intent: str, plan: dict[str, Any]) -> str:
        if intent == "membership_extension":
            return f"This will extend {plan.get('target_user_name') or 'the member'}'s membership for {plan.get('duration_days')} days. Is this correct?"
        if intent == "notification_dispatch":
            return "This will dispatch the notification after approval. Is this correct?"
        if intent == "booking_cancellation":
            return "This will cancel the selected booking after approval. Is this correct?"
        return "This write operation requires your approval before it is executed."


response_generator = ResponseGenerator()
