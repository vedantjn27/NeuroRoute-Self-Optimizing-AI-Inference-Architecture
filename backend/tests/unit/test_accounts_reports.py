"""Security and artifact checks for account sessions and review exports."""

from datetime import UTC, datetime
from io import BytesIO
from zipfile import ZipFile

import pytest
from openpyxl import load_workbook
from pymongo.errors import DuplicateKeyError
from pypdf import PdfReader

from app.core import analytics
from app.db.repo_accounts import AccountRepository, password_digest, verify_password
from app.reports.export import excel_report, pdf_report


def test_password_hash_uses_salt_and_rejects_wrong_password() -> None:
    first = password_digest("a long account password", b"first-test-salt!")
    second = password_digest("a long account password", b"other-test-salt!")
    assert first != second
    assert verify_password("a long account password", first, b"first-test-salt!".hex())
    assert not verify_password("wrong password", first, b"first-test-salt!".hex())


class MemoryCollection:
    def __init__(self) -> None:
        self.rows: list[dict] = []

    async def insert_one(self, document: dict) -> None:
        if any(row.get("email") == document.get("email") for row in self.rows if "email" in row):
            raise DuplicateKeyError("duplicate")
        self.rows.append(document)

    async def find_one(self, query: dict) -> dict | None:
        for row in self.rows:
            if all(
                row.get(key) > expected["$gt"]
                if isinstance(expected, dict) and "$gt" in expected
                else row.get(key) == expected
                for key, expected in query.items()
            ):
                return row
        return None

    async def update_one(self, query: dict, update: dict) -> None:
        row = await self.find_one(query)
        if row:
            row.update(update["$set"])

    async def find_one_and_update(self, query: dict, update: dict, **_kwargs: object) -> dict:
        row = await self.find_one(query)
        if row is None:
            row = {**query, **update["$setOnInsert"], "count": 0}
            self.rows.append(row)
        row["count"] += update["$inc"]["count"]
        return row


@pytest.mark.asyncio
async def test_account_signup_login_session_and_revocation() -> None:
    db = {name: MemoryCollection() for name in ("accounts", "account_sessions", "auth_attempts")}
    repo = AccountRepository(db)  # type: ignore[arg-type]
    account = await repo.signup("person@example.com", "Person", "secure-password-here")
    assert "secure-password-here" not in str(db["accounts"].rows)
    assert await repo.login("person@example.com", "secure-password-here") == account
    assert await repo.login("person@example.com", "incorrect-password") is None
    token, _ = await repo.create_session(account)
    found = await repo.authenticate(token)
    assert found is not None and found[0].tenant_id == account["tenant_id"]
    await repo.revoke(token)
    assert await repo.authenticate(token) is None
    assert not await repo.throttle("login", "fingerprint", limit=2)
    assert not await repo.throttle("login", "fingerprint", limit=2)
    assert await repo.throttle("login", "fingerprint", limit=2)


def test_review_exports_contain_measured_values_and_excel_chart() -> None:
    rows = [
        {
            "trace_id": "trace-test",
            "created_at": datetime(2026, 12, 6, tzinfo=UTC),
            "status": "ok",
            "totals": {"latency_ms": 120, "tokens_in": 10, "tokens_out": 20, "cost_usd_eq": 0.001},
            "nodes": [
                {
                    "provider": "provider",
                    "model_id": "model",
                    "status": "ok",
                    "latency_ms": 100,
                    "tokens_in": 10,
                    "tokens_out": 20,
                }
            ],
        }
    ]
    snapshot = {
        "generated_at": datetime(2026, 12, 6, tzinfo=UTC),
        "period_days": 7,
        "sample_truncated": False,
        "methodology": "Measured test data.",
        "overview": analytics.overview(rows, False),
        "requests_series": analytics.timeseries(rows, "requests", "day", False),
        "latency_series": analytics.timeseries(rows, "latency_ms", "day", False),
        "models": analytics.models(rows, False),
        "pathways": analytics.pathways(rows, False),
        "calibration": analytics.calibration(rows, {}, False),
        "savings": analytics.savings(rows, 3, False),
        "bandit": analytics.bandit([], False),
        "benchmarks": [],
        "knowledge": {"items": [{"doc_id": "doc", "filename": "=1+1", "status": "ready"}]},
        "providers": [],
        "coverage": {"inference": True, "benchmarks": False},
        "recent_traces": [{"request_label": "Compare cache and model calls", "trace_id": "internal-trace-id", "created_at": datetime(2026, 12, 6, tzinfo=UTC), "status": "ok", "latency_ms": 120, "tokens_in": 10, "tokens_out": 20, "reference_cost_usd": 0.001, "confidence": None}],
    }
    pdf = pdf_report(snapshot)
    assert pdf.startswith(b"%PDF")
    extracted = " ".join(page.extract_text() for page in PdfReader(BytesIO(pdf)).pages)
    assert "Inference review" in extracted
    assert "provider / model" in extracted
    assert "Compare cache and model calls" in extracted
    assert "internal-trace-id" not in extracted
    excel = excel_report(snapshot)
    workbook = load_workbook(BytesIO(excel))
    assert workbook["Review"]["B5"].value == 1
    assert workbook["Models"]["C2"].value == 1
    assert workbook["Knowledge"]["A2"].data_type == "s"
    assert workbook["Recent requests"]["A2"].value == "Compare cache and model calls"
    with ZipFile(BytesIO(excel)) as archive:
        assert any(name.startswith("xl/charts/chart") for name in archive.namelist())
