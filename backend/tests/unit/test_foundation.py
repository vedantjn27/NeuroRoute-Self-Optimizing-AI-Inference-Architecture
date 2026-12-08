"""Foundation HTTP boundary tests; repositories are mocked, not fake runtime data."""

import asyncio
import secrets
from unittest.mock import AsyncMock

import pytest
from fastapi import Request
from fastapi.testclient import TestClient
from pymongo.errors import ConnectionFailure

from app.config import Settings
from app.db.models import Identity
from app.main import create_app
from app.services import Services
from app.utils.time import utcnow


@pytest.fixture
def client(monkeypatch):
    settings = Settings(
        _env_file=None,
        mongodb_uri="mongodb://localhost:27017",
        groq_api_key=secrets.token_urlsafe(32),
        gemini_api_key=secrets.token_urlsafe(32),
        admin_api_key=secrets.token_urlsafe(48),
        cors_origins=["*"],
        app_env="test",
    )

    async def idle(self):
        await asyncio.Event().wait()

    monkeypatch.setattr(Services, "maintain_database", idle)
    monkeypatch.setattr(Services, "maintain_providers", idle)
    monkeypatch.setattr(Services, "audit", AsyncMock())
    application = create_app(settings)

    @application.get("/v1/test-failure", include_in_schema=False)
    async def failure():
        raise RuntimeError("private-credential-must-not-leak")

    @application.post("/v1/test-body", include_in_schema=False)
    async def body(request: Request):
        return {"bytes": len(await request.body())}

    with TestClient(application) as session:
        services = application.state.services
        services.kb.has_matching_source = AsyncMock(return_value=False)
        services.keys.authenticate = AsyncMock(return_value=None)
        services.limiter.consume = AsyncMock(return_value=None)
        yield session, services


def identity(role="admin"):
    return Identity(
        key_id="test-key", tenant_id="test-tenant", name="test", role=role, created_at=utcnow()
    )


def authorize(services, role="admin"):
    services.database_ready = True
    services.keys.authenticate.return_value = identity(role)
    return {"Authorization": "Bearer " + secrets.token_urlsafe(48)}


def test_liveness_does_not_touch_database(client):
    session, services = client
    assert not services.database_ready
    response = session.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    services.keys.authenticate.assert_not_called()
    services.audit.assert_not_called()


def test_readiness_does_not_claim_unimplemented_provider(client):
    session, services = client
    assert session.get("/ready").status_code == 503
    services.database_ready = True
    services.db.command = AsyncMock(return_value={"ok": 1})
    response = session.get("/ready")
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "providers_unavailable"


def test_cors_all_origins_with_bearer_header(client):
    session, _ = client
    response = session.options(
        "/v1/admin/runtime",
        headers={
            "Origin": "https://frontend.test",
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "authorization",
        },
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "*"
    assert "access-control-allow-credentials" not in response.headers


def test_missing_invalid_user_and_admin_authorization(client):
    session, services = client
    assert session.get("/v1/admin/runtime").status_code == 401
    services.database_ready = True
    assert (
        session.get("/v1/admin/runtime", headers={"Authorization": "Bearer invalid"}).status_code
        == 401
    )
    headers = authorize(services, "user")
    assert session.get("/v1/admin/runtime", headers=headers).status_code == 403
    headers = authorize(services)
    response = session.get("/v1/admin/runtime", headers=headers)
    assert response.status_code == 200
    assert response.json()["rss_bytes"] > 0
    assert response.json()["running_jobs"] == 0


def test_rate_limit_has_retry_after(client):
    session, services = client
    headers = authorize(services)
    services.limiter.consume.return_value = 7
    response = session.get("/v1/admin/runtime", headers=headers)
    assert response.status_code == 429
    assert response.headers["retry-after"] == "7"


def test_database_failure_is_sanitized(client):
    session, services = client
    headers = authorize(services)
    services.keys.authenticate.side_effect = ConnectionFailure("private-credential-must-not-leak")
    response = session.get("/v1/admin/runtime", headers=headers)
    assert response.status_code == 503
    assert "private-credential" not in response.text


def test_errors_and_audits_do_not_leak_input(client):
    session, services = client
    response = session.get(
        "/v1/test-failure?secret=do-not-store", headers={"Origin": "https://frontend.test"}
    )
    assert response.status_code == 500
    assert response.headers["access-control-allow-origin"] == "*"
    assert response.json()["error"]["trace_id"] == response.headers["x-trace-id"]
    assert "private-credential" not in response.text
    record = services.audit.call_args.args[0]
    assert "do-not-store" not in str(record)
    assert record["http"]["route"] == "/v1/test-failure"


def test_schema_validation_hides_input(client):
    session, services = client
    headers = authorize(services)
    response = session.post(
        "/v1/admin/api-keys",
        headers=headers,
        json={"name": "x", "unexpected": "private-credential-must-not-leak"},
    )
    assert response.status_code == 422
    assert "private-credential" not in response.text


def test_request_limits_with_and_without_content_length(client):
    session, services = client
    services.runtime.settings = services.runtime.settings.model_copy(
        update={"max_request_bytes": 4}
    )
    assert session.post("/v1/test-body", content=b"12345").status_code == 413
    response = session.post("/v1/test-body", content=iter([b"123", b"456"]))
    assert response.status_code == 413
    assert services.runtime.active_requests == 0
    assert services.runtime.inflight == 0


def test_memory_pressure_rejects_work_keeps_health(client, monkeypatch):
    session, services = client
    monkeypatch.setattr("app.core.runtime.read_rss_bytes", lambda: 500 * 1024**2)
    response = session.post("/v1/test-body", content=b"ok")
    assert response.status_code == 503
    assert "retry-after" in response.headers
    assert session.get("/health").status_code == 200
    assert not services.runtime.jobs_allowed.is_set()


def test_settings_update_conflict(client):
    session, services = client
    headers = authorize(services)
    services.settings_repo.replace = AsyncMock(return_value=None)
    response = session.put(
        "/v1/admin/settings",
        headers=headers,
        json={"version": 1, "value": services.runtime.settings.model_dump()},
    )
    assert response.status_code == 409


def test_revocation_self_protection(client):
    session, services = client
    headers = authorize(services)
    assert session.delete("/v1/admin/api-keys/test-key", headers=headers).status_code == 409
    assert session.delete("/v1/admin/api-keys/bootstrap", headers=headers).status_code == 409


def test_provider_routes_require_auth_and_admin_for_changes(client):
    session, services = client
    assert session.get("/v1/models").status_code == 401
    headers = authorize(services, "user")
    assert session.get("/v1/models", headers=headers).status_code == 200
    assert session.get("/v1/providers/health", headers=headers).status_code == 200
    assert session.post("/v1/admin/models/refresh", headers=headers).status_code == 403
    assert (
        session.patch("/v1/models/id", headers=headers, json={"enabled": False}).status_code == 403
    )


def test_provider_refresh_and_model_edit(client):
    session, services = client
    headers = authorize(services)
    services.registry.refresh = AsyncMock(return_value=[])
    assert session.post("/v1/admin/models/refresh", headers=headers).status_code == 200
    services.registry.models_repo.patch = AsyncMock(return_value=None)
    assert (
        session.patch("/v1/models/missing", headers=headers, json={"enabled": False}).status_code
        == 404
    )
