"""Process-scoped services and recoverable database initialization."""

import asyncio
from typing import Any

import httpx
import structlog
import yaml

from app.config import BACKEND_ROOT, Settings
from app.core.bandit import Bandit
from app.core.confidence import Calibrator
from app.core.policy import OrchestrationSettings, orchestration_defaults
from app.core.rate_limit import RateLimiter
from app.core.runtime import Runtime
from app.db.client import create_client
from app.db.indexes import ensure_indexes, ensure_learning_vector_indexes, ensure_retention
from app.db.repo_accounts import AccountRepository
from app.db.repo_analytics import AnalyticsRepository
from app.db.repo_api_keys import ApiKeyRepository
from app.db.repo_bandit import BanditRepository
from app.db.repo_benchmarks import BenchmarkRepository
from app.db.repo_cache import CacheRepository
from app.db.repo_calibration import CalibrationRepository
from app.db.repo_events import EventRepository
from app.db.repo_feedback import FeedbackRepository
from app.db.repo_jobs import JobRepository
from app.db.repo_kb import KnowledgeRepository
from app.db.repo_orchestration import OrchestrationRepository
from app.db.repo_outcomes import OutcomeRepository
from app.db.repo_query_memory import QueryMemoryRepository
from app.db.repo_settings import SettingsRepository, load_defaults
from app.db.repo_shadow import ShadowRepository
from app.db.repo_telemetry import TelemetryRepository
from app.db.repo_traces import TraceRepository
from app.providers.registry import Registry
from app.rag.settings import RagSettings
from app.tools.settings import ToolSettings
from app.utils.time import utcnow

log = structlog.get_logger()


class Services:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.client = create_client(settings)
        self.db = self.client[settings.mongodb_db]
        self.runtime = Runtime(load_defaults())
        self.keys = ApiKeyRepository(self.db)
        self.accounts = AccountRepository(self.db)
        self.settings_repo = SettingsRepository(self.db)
        self.traces = TraceRepository(self.db)
        self.telemetry = TelemetryRepository(self.db)
        self.analytics = AnalyticsRepository(self.db)
        self.outcomes = OutcomeRepository(self.db)
        self.bandit_repo = BanditRepository(self.db)
        self.bandit = Bandit(self.bandit_repo)
        self.cache = CacheRepository(self.db)
        self.query_memory = QueryMemoryRepository(self.db)
        self.learning_indexes: dict[str, str] = {}
        self.calibration = CalibrationRepository(self.db)
        self.calibrator: Calibrator | None = None
        self.events = EventRepository(self.db)
        self.feedback = FeedbackRepository(self.db)
        self.kb = KnowledgeRepository(self.db)
        self.jobs = JobRepository(self.db)
        self.shadow_jobs = ShadowRepository(self.db)
        self.benchmarks = BenchmarkRepository(self.db)
        self.rag = RagSettings.model_validate(
            yaml.safe_load((BACKEND_ROOT / "config/defaults.yaml").read_text(encoding="utf-8"))[
                "settings"
            ]["rag"]
        )
        self.tools = ToolSettings.model_validate(
            yaml.safe_load((BACKEND_ROOT / "config/defaults.yaml").read_text(encoding="utf-8"))[
                "settings"
            ]["tools"]
        )
        self.limiter = RateLimiter(self.db)
        self.database_ready = False
        self.database_error: str | None = None
        self.live_providers: set[str] = set()
        self.settings_lock = asyncio.Lock()
        self.symbolic_semaphore = asyncio.Semaphore(1)
        self.password_semaphore = asyncio.Semaphore(2)
        self.http = httpx.AsyncClient(
            timeout=settings.http_timeout_seconds,
            limits=httpx.Limits(max_connections=settings.http_max_connections),
            follow_redirects=False,
            trust_env=False,
        )
        self.registry = Registry(settings, self.http, self.db)
        self.orchestration_repo = OrchestrationRepository(self.db)
        self.orchestration = orchestration_defaults()
        self.orchestration_version = 0

    async def maintain_providers(self) -> None:
        while True:
            if not self.database_ready:
                await asyncio.sleep(self.runtime.settings.monitor_interval_seconds)
                continue
            try:
                await self.registry.refresh()
                await self.registry.reload_chaos()
                self.live_providers = self.registry.live()
            except Exception as exc:
                log.warning("provider_registry_unavailable", error_type=type(exc).__name__)
            await asyncio.sleep(self.registry.policy.refresh_seconds)

    async def initialize_database(self) -> None:
        await self.db.command("ping")
        await self.db["settings"].create_index("key", unique=True)
        await self.settings_repo.seed(load_defaults())
        await self.orchestration_repo.seed()
        await self.db.settings.update_one(
            {"key": "rag"},
            {
                "$setOnInsert": {
                    "value": self.rag.model_dump(),
                    "version": 1,
                    "updated_at": utcnow(),
                }
            },
            upsert=True,
        )
        await self.db.settings.update_one(
            {"key": "tools"},
            {
                "$setOnInsert": {
                    "value": self.tools.model_dump(),
                    "version": 1,
                    "updated_at": utcnow(),
                }
            },
            upsert=True,
        )
        await self.reload_rag()
        await self.reload_tools()
        await self.reload_orchestration()
        await self.bandit.load(self.orchestration)
        await self.ensure_learning_indexes()
        async with self.settings_lock:
            policy, _ = await self.settings_repo.read()
            await ensure_indexes(self.db, policy)
            await self.keys.bootstrap(self.settings.admin_api_key.get_secret_value())
            self.runtime.settings = policy
        self.database_ready = True
        self.database_error = None
        log.info("database_initialized", rss_bytes=self.runtime.snapshot()["rss_bytes"])

    async def ensure_learning_indexes(self) -> None:
        try:
            self.learning_indexes = await ensure_learning_vector_indexes(
                self.db, self.orchestration, self.rag.vector_dimensions
            )
        except Exception as exc:
            self.learning_indexes = {"semantic_cache": "unavailable", "query_memory": "unavailable"}
            log.warning("learning_index_unavailable", error_type=type(exc).__name__)

    async def maintain_database(self) -> None:
        while True:
            try:
                if not self.database_ready:
                    await self.initialize_database()
                else:
                    await self.db.command("ping")
                    async with self.settings_lock:
                        policy, _ = await self.settings_repo.read()
                        await ensure_retention(self.db, policy)
                        self.runtime.settings = policy
                        await self.reload_orchestration()
                    if "building" in self.learning_indexes.values():
                        await self.ensure_learning_indexes()
                self.database_error = None
            except Exception as exc:
                self.database_ready = False
                self.database_error = type(exc).__name__
                log.warning("database_unavailable", error_type=type(exc).__name__)
            await asyncio.sleep(self.runtime.settings.maintenance_interval_seconds)

    async def reload_orchestration(self) -> None:
        document = await self.orchestration_repo.read()
        self.orchestration = OrchestrationSettings.model_validate(document["value"])
        self.orchestration_version = document["version"]
        self.calibrator = await self.calibration.active(self.orchestration)

    async def reload_rag(self) -> None:
        doc = await self.db.settings.find_one({"key": "rag"})
        if doc is None:
            raise RuntimeError("RAG settings missing")
        self.rag = RagSettings.model_validate(doc["value"])
        if self.database_ready:
            await self.ensure_learning_indexes()

    async def reload_tools(self) -> None:
        doc = await self.db.settings.find_one({"key": "tools"})
        if doc is None:
            raise RuntimeError("Tool settings missing")
        self.tools = ToolSettings.model_validate(doc["value"])

    async def audit(self, document: dict[str, Any]) -> None:
        if not self.database_ready:
            log.warning("audit_not_persisted", trace_id=document["trace_id"])
            return
        try:
            await self.traces.record(document)
        except Exception as exc:
            log.warning(
                "audit_not_persisted", trace_id=document["trace_id"], error_type=type(exc).__name__
            )

    async def close(self) -> None:
        await self.http.aclose()
        await self.client.close()
