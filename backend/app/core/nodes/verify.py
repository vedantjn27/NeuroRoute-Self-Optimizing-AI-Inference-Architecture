"""Structured independent-family judgment over a generated answer and bounded evidence."""

import json
from typing import Any

from app.core.confidence import Judgment, signals_from_judgment
from app.core.executor import Executor
from app.core.plan_schema import Candidate, Node
from app.providers.base import Capability
from app.rag.grounding import citations_from_answer


def question_with_media(question: str, media_context: list[dict[str, str]]) -> str:
    """Give the verifier the same observed media facts used during generation."""
    additions = []
    for observation in media_context:
        if observation["type"] == "stt":
            additions.append("Audio transcript: " + observation["text"])
        elif observation["type"] == "vision_describe":
            additions.append("Image description: " + observation["text"])
    return question + ("\n\n" + "\n\n".join(additions) if additions else "")


async def judge(
    executor: Executor,
    candidate: Candidate | list[Candidate],
    question: str,
    answer: str,
    chunks: list[dict[str, Any]],
    node_id: str,
) -> tuple[Judgment, dict[str, float | None]]:
    candidates = candidate if isinstance(candidate, list) else [candidate]
    evidence = [{"chunk_id": row["chunk_id"], "text": row["text"]} for row in chunks]
    result = await executor.call(
        Node(
            node_id=node_id,
            type="verify_llm",
            candidates=candidates,
            max_tokens=min(executor.settings.verifier_max_tokens, executor.policy.max_tokens),
        ),
        [
            {"role": "system", "content": executor.settings.verifier_prompt},
            {
                "role": "user",
                "content": json.dumps(
                    {
                        "question": question,
                        "answer": answer,
                        "evidence": evidence,
                    }
                ),
            },
        ],
        json_mode=all(
            Capability.JSON_MODE.value
            in executor.registry.models[(item.provider, item.model_id)].get("capabilities", [])
            for item in candidates
        ),
    )
    judgment = Judgment.model_validate_json(result.text)
    citations, _ = citations_from_answer(answer, chunks)
    return judgment, signals_from_judgment(judgment, chunks, {row["chunk_id"] for row in citations})
