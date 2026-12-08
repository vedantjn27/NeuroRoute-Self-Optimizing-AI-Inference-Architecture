"""Self-service account registration and login for the browser console."""

import re
from typing import Any

from fastapi import APIRouter, Request
from pydantic import Field, field_validator

from app.api.deps import ServicesDep
from app.api.errors import ApiError
from app.core.policy import StrictModel

router = APIRouter(prefix="/v1/auth", tags=["accounts"])


class Credentials(StrictModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=12, max_length=128)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        email = value.strip().lower()
        if not re.fullmatch(r"[a-z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-z0-9.-]+\.[a-z]{2,63}", email):
            raise ValueError("Invalid email address")
        return email


class Signup(Credentials):
    name: str = Field(min_length=2, max_length=100)

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        name = " ".join(value.split())
        if len(name) < 2:
            raise ValueError("Name is too short")
        return name


def public_account(account: dict[str, Any]) -> dict[str, str]:
    return {key: account[key] for key in ("account_id", "tenant_id", "email", "name")}


def client_scope(request: Request) -> str:
    # Ignore client-supplied forwarding headers; only the trusted ASGI peer is used.
    return request.client.host if request.client else "unknown"


@router.post("/signup", status_code=201)
async def signup(body: Signup, request: Request, services: ServicesDep) -> dict[str, Any]:
    if not services.database_ready:
        raise ApiError(
            503, "database_unavailable", "Account registration is temporarily unavailable."
        )
    if await services.accounts.throttle("signup", client_scope(request), limit=5):
        raise ApiError(429, "rate_limited", "Please try again later.")
    try:
        async with services.password_semaphore:
            account = await services.accounts.signup(body.email, body.name, body.password)
    except ValueError as exc:
        if str(exc) == "email_registered":
            raise ApiError(
                409, "email_registered", "An account already uses this email address."
            ) from exc
        raise
    token, session = await services.accounts.create_session(account)
    return {
        "account": public_account(account),
        "session_token": token,
        "expires_at": session["expires_at"],
    }


@router.post("/login")
async def login(body: Credentials, request: Request, services: ServicesDep) -> dict[str, Any]:
    if not services.database_ready:
        raise ApiError(503, "database_unavailable", "Login is temporarily unavailable.")
    fingerprint = f"{client_scope(request)}:{body.email}"
    if await services.accounts.throttle("login", fingerprint):
        raise ApiError(429, "rate_limited", "Please try again later.")
    async with services.password_semaphore:
        account = await services.accounts.login(body.email, body.password)
    if account is None:
        raise ApiError(401, "invalid_credentials", "Email or password is incorrect.")
    token, session = await services.accounts.create_session(account)
    return {
        "account": public_account(account),
        "session_token": token,
        "expires_at": session["expires_at"],
    }


@router.get("/me")
async def me(request: Request, services: ServicesDep) -> dict[str, str]:
    raw = request.headers.get("authorization", "").removeprefix("Bearer ")
    found = await services.accounts.authenticate(raw) if services.database_ready else None
    if found is None:
        raise ApiError(401, "unauthorized", "Sign in to continue.")
    return public_account(found[1])


@router.post("/logout", status_code=204)
async def logout(request: Request, services: ServicesDep) -> None:
    raw = request.headers.get("authorization", "").removeprefix("Bearer ")
    if raw.startswith("nrs_"):
        await services.accounts.revoke(raw)
