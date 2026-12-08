"""Authentication, role enforcement and durable per-key rate limits."""

from typing import Annotated, cast

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.api.errors import ApiError
from app.db.models import Identity
from app.services import Services

bearer = HTTPBearer(auto_error=False)


def get_services(request: Request) -> Services:
    return cast(Services, request.app.state.services)


async def authenticated(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    services: Annotated[Services, Depends(get_services)],
) -> Identity:
    if credentials is None:
        raise ApiError(
            401,
            "unauthorized",
            "A valid account session or bearer API key is required.",
            {"WWW-Authenticate": "Bearer"},
        )
    if not services.database_ready:
        raise ApiError(
            503,
            "database_unavailable",
            "Database initialization is unavailable.",
            {"Retry-After": str(services.runtime.settings.retry_after_seconds)},
        )
    if credentials.credentials.startswith("nrs_"):
        found = await services.accounts.authenticate(credentials.credentials)
        identity = found[0] if found else None
    else:
        identity = await services.keys.authenticate(credentials.credentials)
    if identity is None:
        raise ApiError(
            401,
            "unauthorized",
            "A valid account session or bearer API key is required.",
            {"WWW-Authenticate": "Bearer"},
        )
    request.state.identity = identity
    retry_after = await services.limiter.consume(identity.key_id, services.runtime.settings)
    if retry_after is not None:
        raise ApiError(
            429, "rate_limited", "Request limit reached.", {"Retry-After": str(retry_after)}
        )
    return identity


async def administrator(identity: Annotated[Identity, Depends(authenticated)]) -> Identity:
    if identity.role != "admin":
        raise ApiError(403, "forbidden", "Administrator access is required.")
    return identity


ServicesDep = Annotated[Services, Depends(get_services)]
AdminDep = Annotated[Identity, Depends(administrator)]
UserDep = Annotated[Identity, Depends(authenticated)]
