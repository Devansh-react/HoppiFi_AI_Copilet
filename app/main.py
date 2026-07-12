from datetime import UTC, datetime, timedelta
from uuid import uuid4

import jwt
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.openapi.utils import get_openapi
from fastapi.responses import JSONResponse
from fastapi.security import HTTPBearer

from app.api.copilot import router as copilot_router
from app.core.config import get_settings
from app.core.errors import AppError, app_error_handler
from app.core.logging import configure_logging
from app.core.security import Role


configure_logging()
settings = get_settings()
app = FastAPI(
    title=settings.app_name,
    swagger_ui_parameters={"persistAuthorization": True},
)


def custom_openapi():
    if app.openapi_schema:
        return app.openapi_schema

    openapi_schema = get_openapi(
        title=app.title,
        version=app.version,
        openapi_version=app.openapi_version,
        description=app.description,
        routes=app.routes,
    )
    openapi_schema.setdefault("components", {}).setdefault("securitySchemes", {})["bearerAuth"] = {
        "type": "http",
        "scheme": "bearer",
        "bearerFormat": "JWT",
    }
    app.openapi_schema = openapi_schema
    return app.openapi_schema


app.openapi = custom_openapi


@app.middleware("http")
async def request_context(request: Request, call_next):
    request.state.request_id = f"req_{uuid4().hex[:12]}"
    start = datetime.now(UTC)
    response = await call_next(request)
    response.headers["X-Request-ID"] = request.state.request_id
    response.headers["X-Response-Time-Ms"] = str(int((datetime.now(UTC) - start).total_seconds() * 1000))
    return response


@app.exception_handler(AppError)
async def handle_app_error(request: Request, exc: AppError):
    return await app_error_handler(request, exc)


@app.exception_handler(RequestValidationError)
async def handle_validation_error(request: Request, exc: RequestValidationError):
    request_id = getattr(request.state, "request_id", f"req_{uuid4().hex[:12]}")
    first = exc.errors()[0] if exc.errors() else {}
    message = first.get("msg", "Invalid request")
    return JSONResponse(
        status_code=400,
        content={
            "error": "invalid_input",
            "message": message,
            "suggestion": "Check the request JSON and retry.",
            "request_id": request_id,
            "timestamp": datetime.now(UTC).isoformat(),
        },
    )


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.post("/auth/dev-login")
async def dev_login():
    now = datetime.now(UTC)
    payload = {
        "sub": "dev-user",
        "vendor_id": "dev-vendor",
        "role": Role.manager.value,
        "assigned_venues": [],
        "assigned_sports": [],
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=settings.access_token_expire_minutes)).timestamp()),
    }
    token = jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)
    return {"access_token": token, "token_type": "bearer"}


app.include_router(copilot_router, prefix=settings.api_prefix)
