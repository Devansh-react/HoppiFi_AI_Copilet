from datetime import UTC, datetime
from uuid import uuid4

from fastapi import Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel


class ErrorResponse(BaseModel):
    error: str
    message: str
    suggestion: str | None = None
    request_id: str
    timestamp: datetime


class AppError(Exception):
    def __init__(self, status_code: int, error: str, message: str, suggestion: str | None = None):
        self.status_code = status_code
        self.error = error
        self.message = message
        self.suggestion = suggestion
        super().__init__(message)


async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
    request_id = getattr(request.state, "request_id", f"req_{uuid4().hex}")
    body = ErrorResponse(
        error=exc.error,
        message=exc.message,
        suggestion=exc.suggestion,
        request_id=request_id,
        timestamp=datetime.now(UTC),
    )
    headers = {}
    if exc.error == "rate_limit_exceeded":
        headers["Retry-After"] = "60"
    return JSONResponse(status_code=exc.status_code, content=body.model_dump(mode="json"), headers=headers)
