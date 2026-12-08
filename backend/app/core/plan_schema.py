"""Bounded declarative graph; no executable code or arbitrary tools in plans."""

from typing import Any, Literal

from pydantic import Field

from app.core.policy import StrictModel


class Candidate(StrictModel):
    provider: str
    model_id: str
    score: float
    latency_ms: float
    estimated_cost_usd_eq: float | None = None
    estimate_source: Literal["measured", "prior"]
    reasons: list[str]


class Node(StrictModel):
    node_id: str
    type: Literal[
        "generate",
        "fuse",
        "abstain",
        "retrieve",
        "stt",
        "vision_describe",
        "tool_calc",
        "tool_sympy",
        "verify_llm",
        "cache_lookup",
    ]
    dependencies: list[str] = Field(default_factory=list)
    prompt: str = ""
    candidates: list[Candidate] = Field(default_factory=list)
    max_tokens: int = Field(default=1, gt=0)
    reason: str | None = None


class Plan(StrictModel):
    version: int = 1
    nodes: list[Node]
    output_node: str
    created_by: str = "rule_composer"
    reason: str
    decisions: list[dict[str, Any]] = Field(default_factory=list)

    def public(self) -> dict[str, Any]:
        doc = self.model_dump()
        for node in doc["nodes"]:
            node.pop("prompt", None)
        doc["edges"] = [[dep, node.node_id] for node in self.nodes for dep in node.dependencies]
        return doc
