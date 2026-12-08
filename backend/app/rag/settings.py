"""Versioned limits for bounded knowledge-base ingestion and retrieval."""

from pydantic import BaseModel, ConfigDict, Field, model_validator


class RagSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    embedding_provider: str | None = None
    embedding_model: str | None = None
    vector_index: str = "kb_text_vector"
    keyword_candidates: int = Field(default=20, ge=1, le=100)
    keyword_query_characters: int = Field(default=512, ge=1, le=8000)
    rrf_rank_constant: int = Field(default=60, ge=1, le=1000)
    vector_weight: float = Field(default=0.5, gt=0, lt=1)
    keyword_weight: float = Field(default=0.5, gt=0, lt=1)
    max_upload_bytes: int = Field(default=1_000_000, ge=1, le=10_000_000)
    max_text_characters: int = Field(default=200_000, ge=1)
    max_pdf_pages: int = Field(default=100, ge=1, le=1000)
    max_docx_uncompressed_bytes: int = Field(default=10_000_000, ge=1, le=100_000_000)
    chunk_characters: int = Field(default=1_500, ge=100)
    chunk_overlap: int = Field(default=150, ge=0)
    embedding_batch_size: int = Field(default=8, ge=1, le=100)
    max_chunks: int = Field(default=200, ge=1)
    vector_dimensions: int | None = Field(default=None, gt=0)
    search_limit: int = Field(default=5, ge=1, le=20)
    search_candidates: int = Field(default=100, ge=1, le=1000)
    job_lease_seconds: int = Field(default=60, ge=10)
    job_poll_seconds: int = Field(default=5, ge=1)
    generation_context_characters: int = Field(default=8000, ge=100)

    @model_validator(mode="after")
    def coherent(self) -> "RagSettings":
        if bool(self.embedding_provider) != bool(self.embedding_model):
            raise ValueError("Embedding provider and model must be configured together")
        if self.chunk_overlap >= self.chunk_characters:
            raise ValueError("Chunk overlap must be smaller than chunk size")
        if self.search_candidates < self.search_limit:
            raise ValueError("Search candidates must cover the limit")
        if self.keyword_candidates < self.search_limit:
            raise ValueError("Keyword candidates must cover the search limit")
        if abs(self.vector_weight + self.keyword_weight - 1) > 1e-9:
            raise ValueError("Hybrid retrieval weights must sum to one")
        return self
