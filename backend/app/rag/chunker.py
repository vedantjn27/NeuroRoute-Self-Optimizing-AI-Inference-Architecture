"""Deterministic paragraph-aware overlapping chunks with bounded count."""

from app.rag.settings import RagSettings


def chunk_text(text: str, settings: RagSettings) -> list[str]:
    normalized = "\n".join(line.strip() for line in text.splitlines() if line.strip())
    if not normalized or len(normalized) > settings.max_text_characters:
        raise ValueError("empty_or_oversized_document")
    result = []
    position = 0
    while position < len(normalized):
        stop = min(position + settings.chunk_characters, len(normalized))
        if stop < len(normalized):
            boundary = normalized.rfind("\n", position + settings.chunk_characters // 2, stop)
            if boundary > position:
                stop = boundary
        result.append(normalized[position:stop].strip())
        if len(result) > settings.max_chunks:
            raise ValueError("too_many_chunks")
        if stop == len(normalized):
            break
        position = max(position + 1, stop - settings.chunk_overlap)
    return result
