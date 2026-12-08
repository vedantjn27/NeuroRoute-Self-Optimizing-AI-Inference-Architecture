"""Real OS measurement and deterministic pressure transition checks."""

import asyncio

import pytest
from pydantic import ValidationError

from app.core.runtime import Runtime, read_rss_bytes
from app.db.repo_settings import load_defaults
from app.utils.logging import safe_fields


def test_real_rss_is_available():
    assert read_rss_bytes() > 0


def test_pressure_hysteresis_and_unknown_measurement(monkeypatch):
    runtime = Runtime(load_defaults())
    for mb, expected in [(401, True), (375, True), (349, False), (375, False)]:
        monkeypatch.setattr("app.core.runtime.read_rss_bytes", lambda mb=mb: mb * 1024**2)
        runtime.sample()
        assert runtime.memory_pressure is expected
        assert runtime.jobs_allowed.is_set() is not expected
    monkeypatch.setattr("app.core.runtime.read_rss_bytes", lambda: None)
    runtime.sample()
    assert runtime.memory_pressure
    assert runtime.snapshot()["rss_reason"] == "measurement_unavailable"


def test_runtime_settings_reject_inverted_thresholds():
    data = load_defaults().model_dump()
    data["memory_resume_mb"] = data["memory_soft_limit_mb"]
    with pytest.raises(ValidationError):
        type(load_defaults()).model_validate(data)


def test_log_fields_drop_raw_inputs():
    event = safe_fields(
        None,
        "error",
        {
            "event": "request_failed",
            "error_type": "ValueError",
            "authorization": "secret",
            "body": "secret",
            "exc_info": "secret",
            "url": "secret",
        },
    )
    assert "secret" not in str(event)


async def test_job_slot_waits_for_pressure_relief_and_releases_on_cancel(monkeypatch):
    runtime = Runtime(load_defaults())
    monkeypatch.setattr("app.core.runtime.read_rss_bytes", lambda: 500 * 1024**2)
    runtime.sample()
    acquired = asyncio.Event()

    async def worker():
        async with runtime.job_slot():
            acquired.set()
            await asyncio.Event().wait()

    task = asyncio.create_task(worker())
    await asyncio.sleep(0)
    assert not acquired.is_set()
    monkeypatch.setattr("app.core.runtime.read_rss_bytes", lambda: 100 * 1024**2)
    runtime.sample()
    await asyncio.wait_for(acquired.wait(), 1)
    assert runtime.running_jobs == 1
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert runtime.running_jobs == 0
