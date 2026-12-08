"""Live, bounded independent-family verification probe; never prints credentials or answers."""

import argparse
import asyncio
import json
from typing import Any

from app.config import Settings
from app.core.budget import Budget
from app.core.confidence import Judgment, combine, model_family, signals_from_judgment
from app.core.escalation import independent_candidate
from app.core.inference import InferenceRequest
from app.core.orchestration import run
from app.core.planner import rank_candidates
from app.core.policy import RequestPolicy
from app.providers.base import GenRequest
from app.services import Services
from app.utils.ids import new_id


async def verify(question: str, full: bool = False, learning: bool = False) -> dict[str, Any]:
    configuration = Settings()
    services = Services(configuration)
    try:
        await services.initialize_database()
        await services.registry.refresh()
        settings = services.orchestration
        if full:
            identity = await services.keys.authenticate(
                configuration.admin_api_key.get_secret_value()
            )
            if identity is None:
                raise RuntimeError("bootstrap_identity_unavailable")
            result = await run(
                services,
                identity,
                new_id(),
                InferenceRequest(
                    text=question,
                    policy=RequestPolicy(
                        min_confidence=None if learning else settings.default_confidence_target,
                        max_tokens=min(256 if learning else 128, settings.default_max_tokens),
                        max_total_tokens=min(2048, settings.default_max_total_tokens),
                        max_latency_ms=min(30000, settings.default_max_latency_ms),
                    ),
                ),
            )
            stored = await services.traces.find_owned(result["trace_id"], identity.tenant_id)
            return {
                "status": "verified"
                if not result["abstained"] and result["confidence"]["score"] is not None
                else "abstained",
                "trace_id": result["trace_id"],
                "inference_status": result["status"],
                "reason": result["reason"],
                "answer_provider": result["provider"],
                "confidence_index": result["confidence"]["score"],
                "calibrated": result["confidence"]["calibrated"],
                "stop_reason": result["stop_reason"],
                "nodes_run": result["totals"]["nodes_run"],
                "learning_indexes": services.learning_indexes,
                "cache": result.get("cache"),
                "bandit_arms_pulled": len((stored or {}).get("bandit", {}).get("arms_pulled", [])),
                "query_memory_reason": (stored or {}).get("features", {}).get("knn_reason"),
                "node_finishes": [
                    {"type": node["type"], "finish": node.get("finish_reason")}
                    for node in (stored or {}).get("nodes", [])
                ],
            }
        policy = RequestPolicy(
            max_tokens=min(128, settings.default_max_tokens),
            max_total_tokens=min(2048, settings.default_max_total_tokens),
            max_latency_ms=min(30000, settings.default_max_latency_ms),
        ).resolve(settings)
        budget = Budget(policy, settings)
        ranked = rank_candidates(services.registry, policy, settings, input_text=question)
        pair = next(
            (
                (candidate, verifier)
                for candidate in ranked
                if candidate.provider != "openrouter"
                if (
                    verifier := independent_candidate(
                        ranked, candidate, services.registry, policy, settings, budget, question
                    )
                )
                is not None
            ),
            None,
        )
        if pair is None:
            return {"status": "no_independent_eligible_family"}
        origin, verifier = pair
        answer = await services.registry.generate(
            origin.provider,
            GenRequest(
                model_id=origin.model_id,
                messages=[{"role": "user", "content": question}],
                max_tokens=policy.max_tokens,
            ),
        )
        judgment = await services.registry.generate(
            verifier.provider,
            GenRequest(
                model_id=verifier.model_id,
                messages=[
                    {"role": "system", "content": settings.verifier_prompt},
                    {
                        "role": "user",
                        "content": json.dumps(
                            {
                                "question": question,
                                "answer": answer.text,
                                "evidence": [],
                            }
                        ),
                    },
                ],
                max_tokens=min(settings.verifier_max_tokens, policy.max_tokens),
                json_mode=True,
            ),
        )
        verdict = Judgment.model_validate_json(judgment.text)
        confidence = combine(signals_from_judgment(verdict, []), settings)
        return {
            "status": "verified",
            "origin_provider": origin.provider,
            "origin_family": model_family(
                services.registry.models[(origin.provider, origin.model_id)]
            ),
            "verifier_provider": verifier.provider,
            "verifier_family": model_family(
                services.registry.models[(verifier.provider, verifier.model_id)]
            ),
            "judgment_agrees": verdict.agrees,
            "confidence_index": confidence["score"],
            "calibrated": confidence["calibrated"],
            "tokens_reported": answer.tokens_in is not None and judgment.tokens_in is not None,
        }
    finally:
        await services.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--question", required=True, help="Short, non-sensitive probe question")
    parser.add_argument(
        "--full", action="store_true", help="Run the authenticated durable inference path"
    )
    parser.add_argument("--learning", action="store_true", help="Allow cache on the full path")
    args = parser.parse_args()
    try:
        result = asyncio.run(verify(args.question, args.full, args.learning))
    except Exception as exc:
        result = {"status": "failed", "error_type": type(exc).__name__}
    print(json.dumps(result))
    return 0 if result["status"] == "verified" else 1


if __name__ == "__main__":
    raise SystemExit(main())
