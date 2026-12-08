"""Real MongoDB persistence and authorization checks in a uniquely owned test database."""

import asyncio
import os
import secrets
from uuid import uuid4

import httpx
import pytest
from pydantic import SecretStr

from app.config import Settings
from app.db.client import create_client
from app.db.indexes import ensure_indexes
from app.db.models import KeyCreate
from app.main import create_app
from app.utils.security import hash_api_key

pytestmark = pytest.mark.integration


async def test_foundation_against_real_mongo(request):
    if not request.config.getoption("--run-atlas-test"):
        pytest.skip("Use --run-atlas-test to authorize an isolated Atlas test database.")
    test_uri = os.getenv("NEUROROUTE_TEST_MONGODB_URI")
    if not test_uri:
        pytest.skip("Set NEUROROUTE_TEST_MONGODB_URI to an Atlas user with test DB rights.")
    test_id = uuid4().hex
    database_name = "neuroroute_phase2_test_" + test_id
    settings = Settings().model_copy(
        update={
            "mongodb_uri": SecretStr(test_uri),
            "mongodb_db": database_name,
            "app_env": "test",
            "admin_api_key": SecretStr(secrets.token_urlsafe(48)),
        }
    )
    app = create_app(settings)
    initialized = False
    try:
        async with app.router.lifespan_context(app):
            services = app.state.services
            async with asyncio.timeout(90):
                while not services.database_ready:
                    await asyncio.sleep(0.1)
            initialized = True
            await ensure_indexes(services.db, services.runtime.settings)
            headers = {"Authorization": "Bearer " + settings.admin_api_key.get_secret_value()}
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client:
                assert (await client.get("/health")).status_code == 200
                ready = await client.get("/ready")
                assert ready.status_code == 503
                assert ready.json()["error"]["code"] == "providers_unavailable"
                assert (await client.get("/v1/admin/runtime")).status_code == 401
                result = await client.get("/v1/admin/runtime", headers=headers)
                assert result.status_code == 200
                assert result.json()["rss_bytes"] > 0
                trace_id = result.headers["x-trace-id"]
                admin = await services.keys.authenticate(settings.admin_api_key.get_secret_value())
                assert await services.traces.find_owned(trace_id, admin.tenant_id)
                assert await services.traces.find_owned(trace_id, "unrelated-tenant") is None
                created = await client.post(
                    "/v1/admin/api-keys", headers=headers, json={"name": "integration"}
                )
                assert created.status_code == 201
                key = created.json()
                stored = await services.db.api_keys.find_one({"key_id": key["key_id"]})
                assert stored["key_hash"] == hash_api_key(key["api_key"])
                assert "api_key" not in stored
                assert (
                    await client.get(
                        "/v1/admin/runtime", headers={"Authorization": "Bearer " + key["api_key"]}
                    )
                ).status_code == 403
                assert (
                    await client.delete("/v1/admin/api-keys/" + key["key_id"], headers=headers)
                ).status_code == 204
                assert await services.keys.authenticate(key["api_key"]) is None
                config = (await client.get("/v1/admin/settings", headers=headers)).json()
                config["value"]["max_inflight_requests"] = 3
                payload = {"version": config["version"], "value": config["value"]}
                assert (
                    await client.put("/v1/admin/settings", headers=headers, json=payload)
                ).status_code == 200
                assert (
                    await client.put("/v1/admin/settings", headers=headers, json=payload)
                ).status_code == 409
                # Reseeding never overwrites the admin's settings.
                await services.settings_repo.seed(
                    services.runtime.settings.model_copy(update={"max_inflight_requests": 99})
                )
                assert (await services.settings_repo.read())[0].max_inflight_requests == 3
                one_request = services.runtime.settings.model_copy(
                    update={"rate_limit_requests": 1}
                )
                first = await services.keys.create(KeyCreate(name="rate-limit"))
                results = await asyncio.gather(
                    *[services.limiter.consume(first.key_id, one_request) for _ in range(4)]
                )
                assert results.count(None) == 1
                assert all(item is None or item > 0 for item in results)
                # A bootstrap revocation cannot be undone by a restart/seed.
                await services.keys.revoke("bootstrap")
                await services.keys.bootstrap(settings.admin_api_key.get_secret_value())
                assert (
                    await services.keys.authenticate(settings.admin_api_key.get_secret_value())
                    is None
                )
                indexes = await services.db.traces.index_information()
                assert (
                    indexes["retention"]["expireAfterSeconds"]
                    == config["value"]["trace_retention_seconds"]
                )
                assert indexes["trace_id_1"]["unique"]
                assert (await services.db.traces.count_documents({"kind": "http"})) > 0
    finally:
        # Only this generated test DB is eligible for cleanup. Never use the configured app DB.
        if database_name == "neuroroute_phase2_test_" + test_id:
            cleanup = create_client(settings)
            try:
                await cleanup.drop_database(database_name)
            finally:
                await cleanup.close()
        else:
            raise RuntimeError("Refusing cleanup of an unexpected database name")
    assert initialized
