import time

from app.core.errors import AppError
from app.services.cache import cache_service


class RateLimiter:
    async def check(self, key: str, limit: int, window_seconds: int = 60) -> None:
        now = time.time()
        state = await cache_service.get_json(key) or {"tokens": limit, "updated_at": now}
        elapsed = max(0.0, now - float(state["updated_at"]))
        refill_rate = limit / window_seconds
        tokens = min(float(limit), float(state["tokens"]) + elapsed * refill_rate)
        if tokens < 1:
            retry_after = int(max(1, (1 - tokens) / refill_rate))
            raise AppError(
                status_code=429,
                error="rate_limit_exceeded",
                message=f"{limit} requests per minute limit exceeded",
                suggestion=f"Retry after {retry_after} seconds.",
            )
        await cache_service.set_json(key, {"tokens": tokens - 1, "updated_at": now}, ttl_seconds=window_seconds * 2)


rate_limiter = RateLimiter()
