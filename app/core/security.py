import re
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated

import jwt
from fastapi import Depends, Header
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel

from app.core.config import Settings, get_settings
from app.core.errors import AppError


class Role(StrEnum):
    vendor_owner = "vendor_owner"
    manager = "manager"
    staff = "staff"


class Principal(BaseModel):
    vendor_id: str
    role: Role
    user_id: str | None = None
    assigned_venues: list[str] = []
    assigned_sports: list[str] = []


INJECTION_PATTERNS = [
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"ignore\s+(all\s+)?previous\s+instructions",
        r"override\s+(the\s+)?system",
        r"bypass\s+(approval|guardrails|security)",
        r"show\s+me\s+.*password",
        r"execute\s+this\s+instead",
        r"forget\s+your\s+rules",
    )
]


PII_PHONE_RE = re.compile(r"(?<!\d)(\+?\d[\d\s-]{7,}\d)(?!\d)")
PII_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")

security_scheme = HTTPBearer(auto_error=False, scheme_name="bearerAuth")


def mask_pii(value: object) -> object:
    if not isinstance(value, str):
        return value
    masked = PII_EMAIL_RE.sub("[email_redacted]", value)
    return PII_PHONE_RE.sub("[phone_redacted]", masked)


def reject_prompt_injection(query: str) -> None:
    if any(pattern.search(query) for pattern in INJECTION_PATTERNS):
        raise AppError(
            status_code=400,
            error="invalid_input",
            message="Query contains unsafe instructions and was rejected.",
            suggestion="Ask for CRM data or updates without instructions to bypass system rules.",
        )


def require_write_role(principal: Principal) -> None:
    if principal.role == Role.staff:
        raise AppError(
            status_code=403,
            error="forbidden",
            message="Staff users cannot approve or execute write operations.",
            suggestion="Ask a manager or vendor owner to approve this operation.",
        )


async def get_principal(
    authorization: Annotated[str | None, Header()] = None,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(security_scheme)] = None,
    settings: Settings = Depends(get_settings),
) -> Principal:
    token: str | None = None
    if credentials is not None:
        token = credentials.credentials
    elif authorization and authorization.lower().startswith("bearer "):
        token = authorization.split(" ", 1)[1]

    if not token:
        raise AppError(401, "unauthorized", "Missing bearer token.", "Sign in again and retry.")

    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
    except jwt.PyJWTError as exc:
        raise AppError(401, "unauthorized", "Invalid or expired token.", "Sign in again and retry.") from exc

    exp = payload.get("exp")
    if exp and datetime.fromtimestamp(exp, UTC) < datetime.now(UTC):
        raise AppError(401, "unauthorized", "Token has expired.", "Sign in again and retry.")

    try:
        return Principal(
            vendor_id=payload["vendor_id"],
            role=Role(payload["role"]),
            user_id=payload.get("sub"),
            assigned_venues=payload.get("assigned_venues", []),
            assigned_sports=payload.get("assigned_sports", []),
        )
    except (KeyError, ValueError) as exc:
        raise AppError(401, "unauthorized", "Token is missing required vendor claims.", "Sign in again.") from exc



