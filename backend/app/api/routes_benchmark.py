"""Bounded tenant-scoped benchmark submission and results."""

import json
from typing import Annotated, Any, Literal, cast

import httpx
from fastapi import APIRouter, File, Form, Query, UploadFile
from pydantic import Field, ValidationError, model_validator

from app.api.deps import ServicesDep, UserDep
from app.api.errors import ApiError
from app.core.policy import Mode, StrictModel
from app.eval.benchmark import summarize

router = APIRouter(prefix="/v1/benchmarks", tags=["benchmarks"])


class BenchmarkItem(StrictModel):
    text: str = Field(min_length=1)
    expected: str | None = None
    category: str = Field(default="uncategorized", min_length=1, max_length=100)


class HuggingFaceSource(StrictModel):
    dataset: str = Field(pattern=r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
    config: str = Field(min_length=1, max_length=200)
    split: str = Field(min_length=1, max_length=100)
    text_column: str = Field(min_length=1, max_length=100)
    expected_column: str | None = Field(default=None, min_length=1, max_length=100)
    category_column: str | None = Field(default=None, min_length=1, max_length=100)
    offset: int = Field(default=0, ge=0)
    count: int = Field(default=20, ge=1, le=500)


class BenchmarkCreate(StrictModel):
    items: list[BenchmarkItem] | None = None
    huggingface: HuggingFaceSource | None = None
    modes: list[Mode] = ["balanced"]
    judge_strategy: Literal["auto", "ground_truth", "independent"] = "auto"

    @model_validator(mode="after")
    def valid_source(self) -> "BenchmarkCreate":
        if (self.items is None) == (self.huggingface is None):
            raise ValueError("Provide exactly one dataset source")
        if not self.modes or len(set(self.modes)) != len(self.modes):
            raise ValueError("Modes must be nonempty and unique")
        if (
            self.judge_strategy == "ground_truth"
            and self.items is not None
            and any(item.expected is None for item in self.items)
        ):
            raise ValueError("Ground-truth scoring requires an expected answer for every item")
        return self


def admission(services: ServicesDep, total: int) -> None:
    if services.runtime.memory_pressure:
        raise ApiError(
            503,
            "memory_pressure",
            "Benchmark submission is paused.",
            {"Retry-After": str(services.runtime.settings.retry_after_seconds)},
        )
    if total > services.orchestration.benchmark_max_items * 4:
        raise ApiError(422, "benchmark_too_large", "Benchmark exceeds the configured item limit.")


async def import_huggingface(
    services: ServicesDep, source: HuggingFaceSource
) -> list[BenchmarkItem]:
    if source.count > services.orchestration.benchmark_max_items:
        raise ApiError(422, "benchmark_too_large", "Dataset count exceeds the configured limit.")
    items: list[BenchmarkItem] = []
    for offset in range(source.offset, source.offset + source.count, 100):
        length = min(100, source.offset + source.count - offset)
        try:
            async with services.http.stream(
                "GET",
                "https://datasets-server.huggingface.co/rows",
                params={
                    "dataset": source.dataset,
                    "config": source.config,
                    "split": source.split,
                    "offset": offset,
                    "length": length,
                },
                timeout=15,
            ) as response:
                response.raise_for_status()
                content = bytearray()
                async for chunk in response.aiter_bytes():
                    content.extend(chunk)
                    if len(content) > 2_000_000:
                        raise ValueError("dataset_page_too_large")
            page = json.loads(content)
        except (httpx.HTTPError, ValueError, json.JSONDecodeError) as exc:
            raise ApiError(
                502, "dataset_unavailable", "Dataset viewer could not provide this slice."
            ) from exc
        rows = page.get("rows") if isinstance(page, dict) else None
        if isinstance(page, dict) and page.get("partial"):
            raise ApiError(422, "dataset_slice_partial", "Dataset slice is incomplete.")
        if not isinstance(rows, list) or not rows:
            break
        for entry in rows:
            row = entry.get("row")
            if not isinstance(row, dict) or any(
                column in (entry.get("truncated_cells") or [])
                for column in (source.text_column, source.expected_column, source.category_column)
                if column
            ):
                raise ApiError(
                    422, "dataset_mapping_invalid", "Dataset row is truncated or invalid."
                )
            text = row.get(source.text_column)
            expected = row.get(source.expected_column) if source.expected_column else None
            category = (
                row.get(source.category_column) if source.category_column else "uncategorized"
            )
            if (
                not isinstance(text, str)
                or not text.strip()
                or len(text) > services.settings.inference_max_input_characters
            ):
                raise ApiError(
                    422, "dataset_mapping_invalid", "Mapped text must be a bounded string."
                )
            if expected is not None and not isinstance(expected, (str, int, float)):
                raise ApiError(
                    422, "dataset_mapping_invalid", "Mapped answer must be text or numeric."
                )
            if not isinstance(category, str):
                raise ApiError(422, "dataset_mapping_invalid", "Mapped category must be text.")
            items.append(
                BenchmarkItem(
                    text=text,
                    expected=str(expected) if expected is not None else None,
                    category=category,
                )
            )
    if len(items) != source.count:
        raise ApiError(422, "dataset_slice_short", "Dataset slice has fewer rows than requested.")
    return items


async def submit(
    services: ServicesDep,
    identity: UserDep,
    items: list[BenchmarkItem],
    modes: list[Mode],
    source: dict[str, Any],
    judge_strategy: Literal["auto", "ground_truth", "independent"] = "auto",
) -> dict[str, Any]:
    admission(services, len(items) * len(modes))
    if not items or len(items) > services.orchestration.benchmark_max_items:
        raise ApiError(422, "benchmark_too_large", "Invalid benchmark item count.")
    if any(len(item.text) > services.settings.inference_max_input_characters for item in items):
        raise ApiError(422, "benchmark_too_large", "Benchmark prompt exceeds the input limit.")
    if judge_strategy == "ground_truth" and any(item.expected is None for item in items):
        raise ApiError(
            422, "benchmark_ground_truth_missing", "Every item needs an expected answer."
        )
    return await services.benchmarks.create(
        identity.tenant_id,
        identity.key_id,
        source,
        [item.model_dump() for item in items],
        modes,
        judge_strategy,
    )


@router.post("", status_code=202)
async def create_benchmark(
    body: BenchmarkCreate, services: ServicesDep, identity: UserDep
) -> dict[str, Any]:
    if body.huggingface is not None:
        admission(services, body.huggingface.count * len(body.modes))
        items = await import_huggingface(services, body.huggingface)
    else:
        items = body.items or []
    source = body.huggingface.model_dump() if body.huggingface else {"type": "inline"}
    if body.huggingface:
        source["type"] = "huggingface"
    return await submit(services, identity, items, body.modes, source, body.judge_strategy)


@router.post("/upload", status_code=202)
async def upload_benchmark(
    file: Annotated[UploadFile, File()],
    services: ServicesDep,
    identity: UserDep,
    modes: Annotated[str, Form()] = "balanced",
) -> dict[str, Any]:
    admission(services, 1)
    if file.content_type not in {"application/x-ndjson", "application/jsonl", "text/plain"}:
        raise ApiError(415, "unsupported_media_type", "Upload a JSONL text file.")
    data = await file.read(1_000_001)
    if len(data) > 1_000_000:
        raise ApiError(413, "benchmark_too_large", "JSONL exceeds one megabyte.")
    try:
        parsed = [
            BenchmarkItem.model_validate(json.loads(line))
            for line in data.decode("utf-8").splitlines()
            if line.strip()
        ]
        selected = [mode.strip() for mode in modes.split(",")]
        if (
            not selected
            or len(set(selected)) != len(selected)
            or any(mode not in {"eco", "balanced", "accuracy", "realtime"} for mode in selected)
        ):
            raise ValueError("invalid_modes")
    except (UnicodeError, ValueError, TypeError, ValidationError) as exc:
        raise ApiError(422, "invalid_jsonl", "JSONL rows or modes are invalid.") from exc
    return await submit(
        services, identity, parsed, cast(list[Mode], selected), {"type": "jsonl_upload"}
    )


@router.get("")
async def list_benchmarks(
    services: ServicesDep,
    identity: UserDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> dict[str, Any]:
    return {"items": await services.benchmarks.list_owned(identity.tenant_id, limit)}


@router.get("/{run_id}")
async def benchmark_detail(
    run_id: str,
    services: ServicesDep,
    identity: UserDep,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> dict[str, Any]:
    run = await services.benchmarks.get(identity.tenant_id, run_id)
    if run is None:
        raise ApiError(404, "benchmark_not_found", "Benchmark run not found.")
    rows = await services.benchmarks.results(identity.tenant_id, run_id)
    return {
        **run,
        "summary": summarize(rows, services.orchestration.shadow_min_pairs),
        "items": rows[offset : offset + limit],
        "next_offset": offset + limit if offset + limit < len(rows) else None,
    }


@router.post("/{run_id}/pause")
async def pause_benchmark(run_id: str, services: ServicesDep, identity: UserDep) -> dict[str, Any]:
    row = await services.benchmarks.change_state(identity.tenant_id, run_id, "pause")
    if row is None:
        raise ApiError(409, "benchmark_not_pausable", "Run not found or not active.")
    return row


@router.post("/{run_id}/resume")
async def resume_benchmark(run_id: str, services: ServicesDep, identity: UserDep) -> dict[str, Any]:
    row = await services.benchmarks.change_state(identity.tenant_id, run_id, "resume")
    if row is None:
        raise ApiError(409, "benchmark_not_resumable", "Run not found or not paused.")
    return row
