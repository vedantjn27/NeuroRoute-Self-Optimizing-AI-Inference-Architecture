"""Request-compiled LangGraph DAG, bounded parallel execution and guarded fallback."""

import asyncio
import operator
import time
from collections.abc import Awaitable, Callable
from contextlib import aclosing
from typing import Annotated, Any, Literal, TypedDict

from langchain_core.runnables import RunnableLambda
from langgraph.graph import END, START, StateGraph

from app.core.budget import Budget, BudgetExceeded
from app.core.events import EventSink
from app.core.nodes import fuse, generate
from app.core.plan_schema import Candidate, Node, Plan
from app.core.policy import OrchestrationSettings, ResolvedPolicy
from app.providers.base import GenRequest, GenResult, ProviderError
from app.providers.registry import Registry


def merge_outputs(left: dict[str, str], right: dict[str, str]) -> dict[str, str]:
    return {**left, **right}


class GraphState(TypedDict):
    outputs: Annotated[dict[str, str], merge_outputs]
    completed: Annotated[list[str], operator.add]


class Executor:
    def __init__(
        self,
        registry: Registry,
        policy: ResolvedPolicy,
        settings: OrchestrationSettings,
        budget: Budget,
        events: EventSink,
        records: list[dict[str, Any]],
        price_cost: Callable[[dict[str, Any], int | None, int | None], dict[str, Any]],
        preview: int,
        streaming: bool,
    ) -> None:
        self.registry, self.policy, self.settings = registry, policy, settings
        self.budget, self.events, self.records = budget, events, records
        self.price_cost, self.preview, self.streaming = price_cost, preview, streaming
        self.semaphore = asyncio.Semaphore(settings.max_parallel_nodes)
        self.outputs: dict[str, str] = {}
        self.partial_answer = ""
        self.partial_node: str | None = None
        self.output_node = ""
        self.temperature: float | None = None
        self.direct_reasoning_effort: Literal["low", "medium", "high"] | None = None
        self.retrieved: list[dict[str, Any]] = []
        self.media_context: list[dict[str, str]] = []
        self.tool_context: list[dict[str, str]] = []
        self.cached_answer: str | None = None

    def ordered(self, candidates: list[Candidate]) -> list[Candidate]:
        # Try the best model of each primary provider before alternative models.
        first, others = [], []
        seen: set[str] = set()
        for c in candidates:
            if c.provider not in seen:
                first.append(c)
                seen.add(c.provider)
            else:
                others.append(c)
        ordered = sorted(first + others, key=lambda c: c.provider == "openrouter")
        if len(ordered) == 1:
            ordered *= self.settings.max_attempts
        return ordered[: self.settings.max_attempts]

    async def call(
        self,
        node: Node,
        messages: list[dict[str, Any]],
        *,
        stream: bool = False,
        json_mode: bool = False,
    ) -> GenResult:
        failed: set[str] = set()
        permitted = {
            p for p in self.registry.providers if p != "openrouter" and self.policy.permits(p)
        }
        last: Exception = ProviderError("registry", "no_eligible_candidate")
        for index, candidate in enumerate(self.ordered(node.candidates)):
            if index:
                await asyncio.sleep(self.settings.retry_backoff_ms / 1000)
            if not self.policy.permits(candidate.provider):
                continue
            model = dict(self.registry.models.get((candidate.provider, candidate.model_id), {}))
            estimate, cost = self.budget.estimate(messages, node.max_tokens, model)
            context = model.get("context_window")
            if context and estimate > context:
                last = BudgetExceeded("estimated_context_exceeded")
                continue
            await self.budget.reserve(estimate, cost, candidate.latency_ms)
            request = GenRequest(
                model_id=candidate.model_id,
                messages=messages,
                max_tokens=node.max_tokens,
                json_mode=json_mode,
                temperature=self.temperature,
                reasoning_effort=(
                    self.direct_reasoning_effort
                    if node.type == "generate"
                    and candidate.provider == "groq"
                    and candidate.model_id in {"openai/gpt-oss-20b", "openai/gpt-oss-120b"}
                    else None
                ),
            )
            record: dict[str, Any] = {
                "node_id": node.node_id,
                "type": node.type,
                "attempt": index + 1,
                "provider": candidate.provider,
                "model_id": candidate.model_id,
                "reasoning_effort": request.reasoning_effort,
                "status": "running",
                "tokens_in": None,
                "tokens_out": None,
                "start_ms": (time.perf_counter() - self.budget.started) * 1000,
                "estimate": {
                    "tokens": estimate,
                    "cost_usd_eq": cost,
                    "latency_ms": candidate.latency_ms,
                    "latency_source": candidate.estimate_source,
                    "tokens_source": "character_prior",
                },
                "error": None,
            }
            self.records.append(record)
            text = ""
            emitted = False
            result: GenResult | None = None
            started = time.perf_counter()
            try:
                await self.events.emit(
                    "node_started",
                    {k: record[k] for k in ("node_id", "type", "attempt", "provider", "model_id")},
                )
                async with asyncio.timeout(
                    min(self.settings.node_timeout_ms, self.budget.remaining_ms()) / 1000
                ):
                    if stream:
                        async with aclosing(
                            self.registry.stream_routed(
                                candidate.provider, request, failed, permitted
                            )
                        ) as chunks:
                            finish = None
                            async for chunk in chunks:
                                if chunk.tokens_in is not None:
                                    record["tokens_in"] = chunk.tokens_in
                                if chunk.tokens_out is not None:
                                    record["tokens_out"] = chunk.tokens_out
                                if chunk.finish_reason:
                                    finish = chunk.finish_reason
                                if (
                                    len(text) + len(chunk.text)
                                    > self.settings.max_output_characters
                                ):
                                    raise ProviderError(candidate.provider, "output_limit_exceeded")
                                text += chunk.text
                                if chunk.text:
                                    self.partial_answer, self.partial_node = text, node.node_id
                                    emitted = True
                                    await self.events.token(node.node_id, chunk.text)
                            result = GenResult(
                                text=text,
                                tokens_in=record["tokens_in"],
                                tokens_out=record["tokens_out"],
                                finish_reason=finish,
                                latency_ms=(time.perf_counter() - started) * 1000,
                            )
                    else:
                        result = await self.registry.generate_routed(
                            candidate.provider, request, failed, permitted
                        )
                        if len(result.text) > self.settings.max_output_characters:
                            raise ProviderError(candidate.provider, "output_limit_exceeded")
                    record.update(
                        status="ok",
                        tokens_in=result.tokens_in,
                        tokens_out=result.tokens_out,
                        finish_reason=result.finish_reason,
                        output_preview=result.text[: self.preview],
                        output_length=len(result.text),
                    )
                    return result
            except (ProviderError, TimeoutError) as exc:
                last = exc
                record["status"] = "failed"
                record["error"] = {
                    "code": exc.code if isinstance(exc, ProviderError) else "node_timeout",
                    "http_status": exc.status if isinstance(exc, ProviderError) else None,
                }
                if candidate.provider != "openrouter":
                    failed.add(candidate.provider)
                transient = isinstance(exc, TimeoutError) or (
                    isinstance(exc, ProviderError)
                    and (
                        (
                            exc.status in {408, 429}
                            or (exc.status is not None and 500 <= exc.status < 600)
                        )
                        or exc.code
                        in {
                            "transport_or_decode_error",
                            "model_unavailable_or_quota_exhausted",
                            "provider_unavailable_or_quota_exhausted",
                        }
                    )
                )
                if emitted or not transient:
                    raise
                await self.events.emit(
                    "fallback",
                    {
                        "node_id": node.node_id,
                        "from_provider": candidate.provider,
                        "from_model": candidate.model_id,
                        "reason": record["error"]["code"],
                        "answer_started": False,
                    },
                )
            except BaseException:
                record["status"] = "failed"
                record["error"] = {"code": "cancelled_or_execution_interrupted"}
                raise
            finally:
                record["end_ms"] = (time.perf_counter() - self.budget.started) * 1000
                record["latency_ms"] = (time.perf_counter() - started) * 1000
                record.update(self.price_cost(model, record["tokens_in"], record["tokens_out"]))
                usage = (
                    record["tokens_in"] + record["tokens_out"]
                    if record["tokens_in"] is not None and record["tokens_out"] is not None
                    else None
                )
                await self.budget.settle(estimate, cost, usage, record["cost_usd_eq"])
                await self.events.emit(
                    "node_finished",
                    {
                        k: record[k]
                        for k in (
                            "node_id",
                            "attempt",
                            "status",
                            "tokens_in",
                            "tokens_out",
                            "latency_ms",
                            "cost_usd_eq",
                            "error",
                        )
                    },
                )
        raise last

    def function(self, node: Node) -> Callable[[GraphState], Awaitable[dict[str, Any]]]:
        async def run(state: GraphState) -> dict[str, Any]:
            async with self.semaphore:
                if node.type == "abstain":
                    await self.events.emit(
                        "node_started", {"node_id": node.node_id, "type": "abstain"}
                    )
                    await self.events.emit(
                        "node_finished",
                        {"node_id": node.node_id, "status": "ok", "reason": node.reason},
                    )
                    return {"outputs": {node.node_id: ""}, "completed": [node.node_id]}
                if node.type == "cache_lookup":
                    if self.cached_answer is None:
                        raise RuntimeError("cache_answer_missing")
                    started = time.perf_counter()
                    await self.events.emit(
                        "node_started", {"node_id": node.node_id, "type": "cache_lookup"}
                    )
                    record = {
                        "node_id": node.node_id,
                        "type": "cache_lookup",
                        "provider": "internal",
                        "model_id": None,
                        "status": "ok",
                        "tokens_in": 0,
                        "tokens_out": 0,
                        "cost_usd_eq": 0.0,
                        "actual_billed_usd": 0.0,
                    }
                    self.records.append(record)
                    await self.events.emit(
                        "node_finished", {"node_id": node.node_id, "status": "ok"}
                    )
                    record["latency_ms"] = (time.perf_counter() - started) * 1000
                    return {
                        "outputs": {node.node_id: self.cached_answer},
                        "completed": [node.node_id],
                    }
                if node.type == "retrieve":
                    await self.events.emit(
                        "node_started", {"node_id": node.node_id, "type": "retrieve"}
                    )
                    await self.events.emit(
                        "node_finished",
                        {
                            "node_id": node.node_id,
                            "status": "ok",
                            "chunk_ids": [r["chunk_id"] for r in self.retrieved],
                        },
                    )
                    return {"outputs": {node.node_id: ""}, "completed": [node.node_id]}
                if node.type in {"stt", "vision_describe", "tool_calc", "tool_sympy"}:
                    return {"outputs": {node.node_id: ""}, "completed": [node.node_id]}
                if node.type == "fuse":
                    messages = fuse.messages(
                        self.settings.fuse_prompt,
                        node.prompt,
                        [state["outputs"][dep] for dep in node.dependencies],
                    )
                else:
                    messages = generate.messages(node.prompt)
                    if node.dependencies and (
                        self.retrieved or self.media_context or self.tool_context
                    ):
                        context = [
                            {
                                "chunk_id": r["chunk_id"],
                                "text": r["text"],
                                **({"source_url": r["source_url"]} if r.get("source_url") else {}),
                            }
                            for r in self.retrieved
                        ]
                        messages = generate.with_context(
                            node.prompt,
                            self.settings.source_context_instruction,
                            context,
                            self.media_context,
                            self.tool_context,
                        )
                result = await self.call(
                    node, messages, stream=self.streaming and node.node_id == self.output_node
                )
                self.outputs[node.node_id] = result.text
                return {"outputs": {node.node_id: result.text}, "completed": [node.node_id]}

        return run

    async def execute(self, plan: Plan) -> str:
        self.output_node = plan.output_node
        graph = StateGraph(GraphState)
        for node in plan.nodes:
            graph.add_node(node.node_id, RunnableLambda(self.function(node)))
        for node in plan.nodes:
            if node.dependencies:
                graph.add_edge(node.dependencies, node.node_id)
            else:
                graph.add_edge(START, node.node_id)
        graph.add_edge(plan.output_node, END)
        compiled = graph.compile()
        result = await compiled.ainvoke(
            {"outputs": {}, "completed": []},
            config={"max_concurrency": self.settings.max_parallel_nodes},
        )
        return str(result["outputs"].get(plan.output_node, ""))
