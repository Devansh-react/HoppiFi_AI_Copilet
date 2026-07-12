from app.core.config import get_settings
from app.core.errors import AppError
from app.core.security import Principal
from app.services.rate_limit import rate_limiter


def assert_vendor_matches(principal: Principal, vendor_id: str) -> None:
    if principal.vendor_id != vendor_id:
        raise AppError(403, "forbidden", "Vendor token does not match request vendor_id.", "Use the signed-in vendor account.")


async def enforce_standard_limits(vendor_id: str, session_id: str) -> None:
    settings = get_settings()
    await rate_limiter.check(f"rate:vendor:{vendor_id}", settings.rate_limit_vendor_per_minute)
    await rate_limiter.check(f"rate:session:{vendor_id}:{session_id}", settings.rate_limit_session_per_minute)


async def enforce_kb_limit(vendor_id: str) -> None:
    settings = get_settings()
    await rate_limiter.check(f"rate:kb:{vendor_id}", settings.rate_limit_kb_per_minute)
