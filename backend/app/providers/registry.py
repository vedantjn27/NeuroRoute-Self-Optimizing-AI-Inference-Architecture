"""Persistent discovery and guarded provider execution for a single web process."""

import asyncio
import json
import math
import statistics
import time
from collections.abc import AsyncGenerator, AsyncIterator, Awaitable, Callable
from contextlib import aclosing
from datetime import timedelta
from typing import Any, TypeVar

import httpx
import structlog
from pymongo import ReturnDocument

from app.config import Settings
from app.db.client import Database
from app.db.repo_models import ModelRepository
from app.providers.base import (
    Capability,
    Chunk,
    EmbedResult,
    GenRequest,
    GenResult,
    Provider,
    ProviderError,
    STTResult,
)
from app.providers.circuit_breaker import CircuitBreaker
from app.providers.config import ProviderPolicy, provider_defaults
from app.providers.gemini import GeminiProvider
from app.providers.groq import GroqProvider
from app.providers.mistral import MistralProvider
from app.providers.openrouter import OpenRouterProvider
from app.providers.quota import QuotaTracker
from app.providers.state import ModelLimits
from app.providers.transport import Transport
from app.utils.ids import new_id
from app.utils.time import utcnow

log = structlog.get_logger()
Result = TypeVar("Result", GenResult, EmbedResult, STTResult)


class Registry:
    def __init__(self, settings: Settings, client: httpx.AsyncClient, db: Database) -> None:
        self.db = db
        self.chaos: dict[str, dict[str, Any]] = {}
        self.chaos_generation = 0

        self.models_repo = ModelRepository(db)
        self.policy = provider_defaults()
        self.providers: dict[str, Provider] = {}
        for name, cls, endpoint, key in [
            ("groq", GroqProvider, settings.groq_base_url, settings.groq_api_key),
            ("gemini", GeminiProvider, settings.gemini_base_url, settings.gemini_api_key),
            ("mistral", MistralProvider, settings.mistral_base_url, settings.mistral_api_key),
            (
                "openrouter",
                OpenRouterProvider,
                settings.openrouter_base_url,
                settings.openrouter_api_key,
            ),
        ]:
            if key and key.get_secret_value().strip():
                self.providers[name] = cls(name, endpoint, key, client, self.policy)
        self.models: dict[tuple[str, str], dict[str, Any]] = {}
        self.status: dict[str, dict[str, Any]] = {
            name: {"status": "unverified", "reason": "discovery_not_run", "last_success": None}
            for name in self.providers
        }
        self.breakers: dict[str, CircuitBreaker] = {}
        self.quotas: dict[str, QuotaTracker] = {}
        self.stats: dict[str, dict[str, Any]] = {}
        self.locks: dict[str, asyncio.Lock] = {}
        self.refresh_lock = asyncio.Lock()
        self.initialized = False
        self.last_refresh = 0.0

    def chaos_for(self, provider: str) -> dict[str, Any] | None:
        row = self.chaos.get(provider)
        return row if row and row["expires_at"] > utcnow() else None

    def chaos_active(self) -> bool:
        return any(self.chaos_for(provider) for provider in self.chaos)

    async def reload_chaos(self) -> None:
        cursor = self.db["chaos"].find({"expires_at": {"$gt": utcnow()}}, {"_id": 0})
        current = {row["provider"]: row async for row in cursor}
        if current != self.chaos:
            self.chaos_generation += 1
        self.chaos = current

    async def set_chaos(
        self, provider: str, mode: str, duration_minutes: int, latency_ms: int
    ) -> dict[str, Any]:
        if mode == "off":
            await self.db["chaos"].delete_one({"provider": provider})
            self.chaos.pop(provider, None)
            self.chaos_generation += 1
            return {"provider": provider, "mode": "off"}
        row = {
            "provider": provider,
            "mode": mode,
            "latency_ms": latency_ms,
            "expires_at": utcnow() + timedelta(minutes=duration_minutes),
        }
        await self.db["chaos"].replace_one({"provider": provider}, row, upsert=True)
        self.chaos[provider] = row
        self.chaos_generation += 1
        return row

    def state_key(self, provider: str, model: str) -> str:
        return provider + "|" + model

    def state(self, key: str) -> tuple[CircuitBreaker, QuotaTracker]:
        if key not in self.breakers:
            self.breakers[key] = CircuitBreaker(
                self.policy.failure_threshold, self.policy.cooldown_seconds
            )
            self.quotas[key] = QuotaTracker(self.policy.max_samples)
            self.stats[key] = {
                "ok": 0,
                "errors": 0,
                "latency_ewma_ms": None,
                "output_tokens_ewma": None,
                "output_tokens_samples": 0,
                "generation_observations": [],
                "latencies": [],
                "last_error": None,
            }
            self.locks[key] = asyncio.Lock()
        return self.breakers[key], self.quotas[key]

    async def initialize(self) -> None:
        await self.db.settings.update_one(
            {"key": "providers"},
            {
                "$setOnInsert": {
                    "value": provider_defaults().model_dump(),
                    "version": 1,
                    "updated_at": utcnow(),
                }
            },
            upsert=True,
        )
        await self.read_policy()
        async for document in self.db.provider_state.find({}).limit(
            self.policy.max_models + len(self.providers)
        ):
            key = document["_id"]
            breaker, quota = self.state(key)
            breaker.restore(document.get("breaker", {}))
            quota.restore(document.get("quota", {}))
            self.stats[key].update(document.get("stats", {}))
        billing_failures = {
            key.split("|", 1)[0]
            for key, stats in self.stats.items()
            if (stats.get("last_error") or {}).get("status") == 402
        }
        for name in billing_failures:
            key = self.state_key(name, "__provider__")
            self.state(key)
            if "blocked_status" not in self.stats[key]:
                self.stats[key]["blocked_status"] = 402
                await self.persist(key)
        await self.reload_models()
        for stats in self.stats.values():
            stats["generation_observations"] = []
        await self.bootstrap_generation_observations()
        self.initialized = True

    async def bootstrap_generation_observations(self) -> None:
        """Warm model performance from completed generations and paired baselines."""
        cursor = self.db["traces"].find(
            {"kind": "inference", "status": {"$in": ["ok", "cached"]}},
            {"_id": 0, "output.answer_node_id": 1, "nodes": 1, "shadow": 1},
        ).sort("created_at", -1).limit(1000)
        rows = await cursor.to_list(length=1000)
        for row in reversed(rows):
            answer_node = (row.get("output") or {}).get("answer_node_id")
            for node in row.get("nodes") or []:
                if node.get("node_id") != answer_node or node.get("type") != "generate":
                    continue
                if node.get("status") != "ok" or node.get("finish_reason") in {
                    "length", "MAX_TOKENS"
                }:
                    continue
                self.observe_generation(
                    node.get("provider"), node.get("model_id"), node.get("tokens_in"),
                    node.get("tokens_out"), node.get("latency_ms"),
                )
            shadow = row.get("shadow") or {}
            baseline = shadow.get("baseline") or {}
            if shadow.get("status") == "judged":
                self.observe_generation(
                    baseline.get("provider"), baseline.get("model_id"),
                    baseline.get("tokens_in"), baseline.get("tokens_out"),
                    baseline.get("latency_ms"),
                )

    def observe_generation(
        self, provider: str | None, model_id: str | None,
        tokens_in: int | None, tokens_out: int | None, latency_ms: float | None,
    ) -> None:
        if (
            not provider or not model_id or (provider, model_id) not in self.models
            or tokens_in is None or tokens_out is None or latency_ms is None
            or latency_ms <= 0
        ):
            return
        key = self.state_key(provider, model_id)
        self.state(key)
        observations = self.stats[key].setdefault("generation_observations", [])
        observations.append({
            "tokens_in": tokens_in, "tokens_out": tokens_out,
            "latency_ms": latency_ms,
        })
        del observations[:-100]

    def expected_generation_latency(
        self, provider: str, model_id: str, tokens_in: int, tokens_out: float,
        cold_latency_ms: float,
    ) -> tuple[float, bool]:
        stats = self.stats.get(self.state_key(provider, model_id), {})
        observations = stats.get("generation_observations") or []
        if len(observations) >= 3:
            nearest = sorted(
                observations,
                key=lambda item: abs(item["tokens_out"] - tokens_out)
                + 0.25 * abs(item["tokens_in"] - tokens_in),
            )[:5]
            return float(statistics.median(item["latency_ms"] for item in nearest)), True
        observed = stats.get("latency_ewma_ms")
        return (float(observed), True) if observed is not None else (cold_latency_ms, False)

    def expected_output_tokens(
        self, provider: str, model_id: str, input_tokens: int, max_tokens: int
    ) -> tuple[float, bool]:
        stats = self.stats.get(self.state_key(provider, model_id), {})
        observations = stats.get("generation_observations") or []
        if len(observations) >= 5:
            nearest = sorted(
                observations,
                key=lambda item: abs(item["tokens_in"] - input_tokens),
            )[:5]
            estimate = statistics.median(item["tokens_out"] for item in nearest)
            return min(max_tokens, max(1, float(estimate))), True
        prior = stats.get("output_tokens_ewma")
        if stats.get("output_tokens_samples", 0) >= 5 and prior is not None:
            return min(max_tokens, max(1, float(prior))), True
        return float(max_tokens), False

    async def reset_provider(self, name: str) -> None:
        if name not in self.providers:
            raise ProviderError(name, "provider_not_configured")
        async with self.refresh_lock:
            for key in list(self.breakers):
                if key.startswith(name + "|"):
                    async with self.locks[key]:
                        self.breakers[key].succeed()
                        self.stats[key]["blocked_status"] = None
                        await self.persist(key)
            await self.refresh_provider(name)
            await self.reload_models()

    async def read_policy(self) -> dict[str, Any]:
        document = await self.db.settings.find_one({"key": "providers"}, {"_id": 0})
        if document is None:
            raise RuntimeError("Provider settings are not initialized")
        self.policy = ProviderPolicy.model_validate(
            {**provider_defaults().model_dump(), **document["value"]}
        )
        document["value"] = self.policy.model_dump()
        for provider in self.providers.values():
            if isinstance(provider, Transport):
                provider.policy = self.policy
        for breaker in self.breakers.values():
            breaker.failure_threshold = self.policy.failure_threshold
            breaker.cooldown_seconds = self.policy.cooldown_seconds
        return document

    async def update_policy(self, policy: ProviderPolicy, version: int) -> dict[str, Any] | None:
        async with self.refresh_lock:
            result = await self.db.settings.find_one_and_update(
                {"key": "providers", "version": version},
                {
                    "$set": {"value": policy.model_dump(), "updated_at": utcnow()},
                    "$inc": {"version": 1},
                },
                return_document=ReturnDocument.AFTER,
                projection={"_id": 0},
            )
            if result:
                await self.read_policy()
            return result

    async def reload_models(self) -> None:
        rows = await self.models_repo.list(self.policy.max_models)
        self.models = {
            (row["provider"], row["model_id"]): row
            for row in rows
            if row["provider"] in self.providers
        }

    async def persist(self, key: str) -> None:
        breaker, quota = self.state(key)
        await self.db.provider_state.update_one(
            {"_id": key},
            {
                "$set": {
                    "breaker": breaker.dump(),
                    "quota": quota.dump(),
                    "stats": self.stats[key],
                    "updated_at": utcnow(),
                }
            },
            upsert=True,
        )

    async def refresh(self) -> list[dict[str, Any]]:
        async with self.refresh_lock:
            if not self.initialized:
                await self.initialize()
            await self.read_policy()
            await asyncio.gather(*(self.refresh_provider(name) for name in self.providers))
            await self.reload_models()
            self.last_refresh = time.monotonic()
            return self.health()

    async def refresh_provider(self, name: str) -> None:
        key = self.state_key(name, "__catalog__")
        breaker, quota = self.state(key)
        if quota.retry_until > time.time() or not breaker.acquire():
            self.status[name].update(status="unavailable", reason="catalog_backoff")
            return
        try:
            provider = self.providers[name]
            if isinstance(provider, OpenRouterProvider):
                # /models can be public: verify the actual account key separately.
                await provider.json("GET", "/key")
            models = await provider.list_models()
            if len(models) > self.policy.max_models:
                raise ProviderError(name, "catalog_limit_exceeded")
            await self.models_repo.discover(name, models, new_id())
            breaker.succeed()
            self.status[name] = {
                "status": "available",
                "reason": None,
                "last_success": utcnow(),
                "model_count": len(models),
            }
            provider_key = self.state_key(name, "__provider__")
            self.state(provider_key)
            if self.stats[provider_key].get("blocked_status") == 402:
                self.status[name].update(
                    status="unavailable", reason="billing_required", http_status=402
                )
        except asyncio.CancelledError:
            breaker.cancel_probe()
            raise
        except ProviderError as exc:
            breaker.fail()
            quota.observe(exc.rate_limit)
            self.status[name].update(status="unavailable", reason=exc.code, http_status=exc.status)
        except Exception as exc:
            breaker.cancel_probe()
            self.status[name].update(
                status="unavailable", reason="registry_persistence_or_catalog_error"
            )
            log.warning("provider_refresh_failed", error_type=type(exc).__name__)
        finally:
            await self.persist(key)

    def fresh(self, provider: str) -> bool:
        state = self.status.get(provider, {})
        timestamp = state.get("last_success")
        return bool(
            state.get("status") == "available"
            and timestamp
            and (utcnow() - timestamp).total_seconds() <= self.policy.stale_after_seconds
        )

    def eligible(
        self, provider: str, model_id: str, capability: Capability, tokens: int = 0
    ) -> bool:
        simulation = self.chaos_for(provider)
        if simulation and simulation["mode"] == "open":
            return False
        model = self.models.get((provider, model_id))
        if not model or not model["available"] or not model["enabled"] or not self.fresh(provider):
            return False
        if capability.value not in (model.get("capabilities") or []):
            return False
        breaker, quota = self.state(self.state_key(provider, model_id))
        provider_breaker, provider_quota = self.state(self.state_key(provider, "__provider__"))
        return (
            breaker.state != "open"
            and provider_breaker.state != "open"
            and not provider_breaker.probe_inflight
            and provider_quota.reason(
                self.policy.provider_limits.get(provider, ModelLimits()), tokens
            )
            is None
            and not breaker.probe_inflight
            and quota.reason(ModelLimits.model_validate(model.get("limits") or {}), tokens) is None
        )

    def live(self) -> set[str]:
        return {
            provider
            for provider, model in self.models
            if self.eligible(provider, model, Capability.TEXT)
        }

    def health(self) -> list[dict[str, Any]]:
        result = []
        for name in self.providers:
            catalog_breaker, _ = self.state(self.state_key(name, "__catalog__"))
            provider_breaker, provider_quota = self.state(self.state_key(name, "__provider__"))
            models = []
            for (provider, model_id), _info in self.models.items():
                if provider != name:
                    continue
                key = self.state_key(provider, model_id)
                if key in self.breakers:
                    breaker, quota = self.state(key)
                    stats = self.stats[key]
                    samples = sorted(stats["latencies"])
                    models.append(
                        {
                            "model_id": model_id,
                            "breaker": breaker.state,
                            "quota": quota.snapshot(),
                            "latency_ewma_ms": stats["latency_ewma_ms"],
                            "latency_p50_ms": samples[(len(samples) - 1) // 2] if samples else None,
                            "latency_p95_ms": samples[math.ceil(0.95 * len(samples)) - 1]
                            if samples
                            else None,
                            "samples": len(samples),
                            "ok": stats["ok"],
                            "errors": stats["errors"],
                            "last_error": stats["last_error"],
                        }
                    )
            result.append(
                {
                    "provider": name,
                    **self.status[name],
                    "discovery_fresh": self.fresh(name),
                    "catalog_breaker": catalog_breaker.state,
                    "breaker": provider_breaker.state,
                    "quota": provider_quota.snapshot(),
                    "models": models,
                    "fallback_only": name == "openrouter",
                    "health_basis": "authenticated_catalog; inference samples reported separately",
                }
            )
        return result

    def estimate(self, request: GenRequest) -> int:
        return request.max_tokens + math.ceil(
            len(json.dumps(request.messages)) / self.policy.input_characters_per_token
        )

    async def begin(
        self, provider: str, model_id: str, capability: Capability, tokens: int
    ) -> tuple[str, str]:
        simulation = self.chaos_for(provider)
        if simulation and simulation["mode"] == "latency":
            await asyncio.sleep(simulation["latency_ms"] / 1000)
        if not self.eligible(provider, model_id, capability, tokens):
            raise ProviderError(provider, "model_unavailable_or_quota_exhausted")
        key = self.state_key(provider, model_id)
        breaker, quota = self.state(key)
        provider_key = self.state_key(provider, "__provider__")
        provider_breaker, provider_quota = self.state(provider_key)
        async with self.locks[provider_key], self.locks[key]:
            model = self.models[(provider, model_id)]
            if (
                quota.reason(ModelLimits.model_validate(model.get("limits") or {}), tokens)
                or not breaker.acquire()
            ):
                raise ProviderError(provider, "model_unavailable_or_quota_exhausted")
            identifier = new_id()
            if (
                provider_quota.reason(
                    self.policy.provider_limits.get(provider, ModelLimits()), tokens
                )
                or not provider_breaker.acquire()
            ):
                breaker.cancel_probe()
                raise ProviderError(provider, "provider_unavailable_or_quota_exhausted")
            quota.reserve(identifier, tokens)
            provider_quota.reserve(identifier, tokens)
            try:
                await self.persist(key)
                await self.persist(provider_key)
            except Exception:
                breaker.cancel_probe()
                provider_breaker.cancel_probe()
                raise
            return key, identifier

    async def finish(
        self,
        key: str,
        identifier: str,
        latency_ms: float,
        tokens: int | None,
        headers: dict[str, str],
        error: ProviderError | None = None,
        output_tokens: int | None = None,
        input_tokens: int | None = None,
    ) -> None:
        provider = key.split("|", 1)[0]
        provider_key = self.state_key(provider, "__provider__")
        provider_breaker, provider_quota = self.state(provider_key)
        async with self.locks[provider_key]:
            # Model-scoped quota headers must not be treated as account-wide limits.
            provider_quota.complete(identifier, tokens, {})
            if error and error.status == 402:
                self.stats[provider_key]["blocked_status"] = 402
                self.status[provider].update(
                    status="unavailable", reason="billing_required", http_status=402
                )
            if error is None:
                provider_breaker.succeed()
            elif error.code != "cancelled" and (
                error.status is None or error.status in {401, 403} or error.status >= 500
            ):
                provider_breaker.fail()
            else:
                provider_breaker.cancel_probe()
            await self.persist(provider_key)
        async with self.locks[key]:
            breaker, quota = self.state(key)
            quota.complete(identifier, tokens, headers)
            stats = self.stats[key]
            if error:
                stats["errors"] += 1
                stats["last_error"] = {"code": error.code, "status": error.status}
                if error.status in {401, 403}:
                    self.status[error.provider].update(
                        status="unavailable", reason="authentication_failed"
                    )
                if error.status == 404:
                    provider, model = key.split("|", 1)
                    await self.models_repo.unavailable(provider, model)
                    self.models[(provider, model)]["available"] = False
                if error.code != "cancelled" and (
                    error.status is None or error.status == 429 or error.status >= 500
                ):
                    breaker.fail()
                else:
                    breaker.cancel_probe()
            else:
                stats["ok"] += 1
                stats["last_error"] = None
                breaker.succeed()
                if output_tokens is not None:
                    previous_output = stats.get("output_tokens_ewma")
                    stats["output_tokens_ewma"] = (
                        float(output_tokens)
                        if previous_output is None
                        else self.policy.ewma_alpha * output_tokens
                        + (1 - self.policy.ewma_alpha) * float(previous_output)
                    )
                    stats["output_tokens_samples"] = stats.get("output_tokens_samples", 0) + 1
                    provider_name, model_name = key.split("|", 1)
                    self.observe_generation(
                        provider_name, model_name, input_tokens, output_tokens, latency_ms
                    )
            alpha = self.policy.ewma_alpha
            previous = stats["latency_ewma_ms"]
            stats["latency_ewma_ms"] = (
                latency_ms if previous is None else alpha * latency_ms + (1 - alpha) * previous
            )
            stats["latencies"] = (stats["latencies"] + [latency_ms])[-self.policy.max_samples :]
            await self.persist(key)
            provider, model = key.split("|", 1)
            await self.db.provider_health.insert_one(
                {
                    "provider": provider,
                    "model_id": model,
                    "window_start": utcnow(),
                    "ok": error is None,
                    "latency_ms": latency_ms,
                    "tokens": tokens,
                    "error": stats["last_error"],
                    "operation_id": identifier,
                }
            )

    async def execute(
        self,
        provider: str,
        model: str,
        capability: Capability,
        estimate: int,
        call: Callable[[], Awaitable[Result]],
        track_output_for_routing: bool = False,
    ) -> Result:
        key, identifier = await self.begin(provider, model, capability, estimate)
        started = time.perf_counter()
        try:
            result = await call()
        except asyncio.CancelledError:
            error = ProviderError(provider, "cancelled")
            await self.finish(
                key, identifier, (time.perf_counter() - started) * 1000, None, {}, error
            )
            raise
        except ProviderError as error:
            await self.finish(
                key,
                identifier,
                (time.perf_counter() - started) * 1000,
                None,
                error.rate_limit,
                error,
            )
            raise
        except Exception:
            unexpected = ProviderError(provider, "unexpected_provider_error")
            await self.finish(
                key, identifier, (time.perf_counter() - started) * 1000, None, {}, unexpected
            )
            raise unexpected from None
        tokens = None
        if (
            isinstance(result, GenResult)
            and result.tokens_in is not None
            and result.tokens_out is not None
        ):
            tokens = result.tokens_in + result.tokens_out
        elif isinstance(result, EmbedResult):
            tokens = result.tokens_in
        await self.finish(
            key, identifier, result.latency_ms, tokens, result.rate_limit,
            output_tokens=(
                result.tokens_out
                if track_output_for_routing and isinstance(result, GenResult)
                else None
            ),
            input_tokens=result.tokens_in if isinstance(result, GenResult) else None,
        )
        return result

    async def generate(self, provider: str, request: GenRequest) -> GenResult:
        if provider == "openrouter":
            raise ProviderError(provider, "fallback_context_required")
        return await self._generate(provider, request)

    def guard_routed_fallback(
        self, provider: str, failed_primary: set[str], permitted_primary: set[str]
    ) -> None:
        if provider == "openrouter" and (
            not failed_primary
            or ((self.live() - {"openrouter"}) & permitted_primary) - failed_primary
        ):
            raise ProviderError(provider, "primary_providers_not_exhausted")

    async def generate_routed(
        self,
        provider: str,
        request: GenRequest,
        failed_primary: set[str],
        permitted_primary: set[str],
    ) -> GenResult:
        self.guard_routed_fallback(provider, failed_primary, permitted_primary)
        return await self._generate(provider, request)

    async def stream_routed(
        self,
        provider: str,
        request: GenRequest,
        failed_primary: set[str],
        permitted_primary: set[str],
    ) -> AsyncGenerator[Chunk, None]:
        self.guard_routed_fallback(provider, failed_primary, permitted_primary)
        async with aclosing(self._stream(provider, request)) as chunks:
            async for chunk in chunks:
                yield chunk

    async def _generate(self, provider: str, request: GenRequest) -> GenResult:
        return await self.execute(
            provider,
            request.model_id,
            Capability.TEXT,
            self.estimate(request),
            lambda: self.providers[provider].generate(request),
            track_output_for_routing=not request.json_mode,
        )

    async def generate_with_fallback(
        self, candidates: list[tuple[str, GenRequest]]
    ) -> tuple[str, GenResult, list[dict[str, Any]]]:
        candidates = sorted(candidates, key=lambda item: item[0] == "openrouter")
        attempts: list[dict[str, Any]] = []
        failed_primary: set[str] = set()
        permitted_primary = self.live() - {"openrouter"}
        for name, request in candidates:
            try:
                self.guard_routed_fallback(name, failed_primary, permitted_primary)
                result = await self._generate(name, request)
                return name, result, attempts
            except ProviderError as exc:
                if name == "openrouter" and exc.code == "primary_providers_not_exhausted":
                    raise
                if name != "openrouter":
                    failed_primary.add(name)
                attempts.append(
                    {
                        "provider": name,
                        "model_id": request.model_id,
                        "code": exc.code,
                        "status": exc.status,
                    }
                )
        raise ProviderError("registry", "all_candidates_failed")

    async def embed(self, provider: str, model_id: str, texts: list[str]) -> EmbedResult:
        estimate = math.ceil(sum(map(len, texts)) / self.policy.input_characters_per_token)
        return await self.execute(
            provider,
            model_id,
            Capability.EMBED,
            estimate,
            lambda: self.providers[provider].embed(model_id, texts),
        )

    async def transcribe(self, provider: str, model_id: str, audio: bytes, mime: str) -> STTResult:
        return await self.execute(
            provider,
            model_id,
            Capability.AUDIO_STT,
            0,
            lambda: self.providers[provider].transcribe(model_id, audio, mime),
        )

    async def describe(
        self, provider: str, model_id: str, image: bytes, mime: str, prompt: str, max_tokens: int
    ) -> GenResult:
        return await self.execute(
            provider,
            model_id,
            Capability.VISION,
            math.ceil(len(image) / self.policy.input_characters_per_token) + max_tokens,
            lambda: self.providers[provider].describe(model_id, image, mime, prompt, max_tokens),
        )

    async def stream(self, provider: str, request: GenRequest) -> AsyncGenerator[Chunk, None]:
        if provider == "openrouter":
            raise ProviderError(provider, "fallback_context_required")
        async for chunk in self._stream(provider, request):
            yield chunk

    async def stream_with_fallback(
        self, candidates: list[tuple[str, GenRequest]]
    ) -> AsyncIterator[tuple[str, Chunk]]:
        candidates = sorted(candidates, key=lambda item: item[0] == "openrouter")
        failed_primary: set[str] = set()
        permitted_primary = self.live() - {"openrouter"}
        for provider, request in candidates:
            emitted = False
            try:
                self.guard_routed_fallback(provider, failed_primary, permitted_primary)
                async for chunk in self._stream(provider, request):
                    emitted = True
                    yield provider, chunk
                return
            except ProviderError as exc:
                if emitted or (
                    provider == "openrouter" and exc.code == "primary_providers_not_exhausted"
                ):
                    raise  # Never splice another provider into a partially delivered answer.
                if provider != "openrouter":
                    failed_primary.add(provider)
        raise ProviderError("registry", "all_candidates_failed")

    async def _stream(self, provider: str, request: GenRequest) -> AsyncGenerator[Chunk, None]:
        key, identifier = await self.begin(
            provider, request.model_id, Capability.TEXT, self.estimate(request)
        )
        started = time.perf_counter()
        tokens_in = tokens_out = None
        headers: dict[str, str] = {}
        error = None
        provider_stream = self.providers[provider].stream(request)
        try:
            async for chunk in provider_stream:
                if chunk.tokens_in is not None:
                    tokens_in = chunk.tokens_in
                if chunk.tokens_out is not None:
                    tokens_out = chunk.tokens_out
                headers.update(chunk.rate_limit)
                yield chunk
        except ProviderError as exc:
            error = exc
            headers.update(exc.rate_limit)
            raise
        except (asyncio.CancelledError, GeneratorExit):
            error = ProviderError(provider, "cancelled")
            raise
        finally:
            close = getattr(provider_stream, "aclose", None)
            if close is not None:
                await close()
            tokens = (
                tokens_in + tokens_out if tokens_in is not None and tokens_out is not None else None
            )
            await self.finish(
                key, identifier, (time.perf_counter() - started) * 1000, tokens, headers, error,
                output_tokens=tokens_out if error is None else None,
                input_tokens=tokens_in if error is None else None,
            )
