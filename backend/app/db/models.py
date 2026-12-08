"""Validated persistent identities and runtime configuration."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class RuntimeSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    memory_soft_limit_mb: int = Field(gt=0)
    memory_resume_mb: int = Field(gt=0)
    monitor_interval_seconds: float = Field(gt=0)
    retry_after_seconds: int = Field(gt=0)
    max_inflight_requests: int = Field(gt=0)
    max_request_bytes: int = Field(gt=0)
    rate_limit_requests: int = Field(gt=0)
    rate_limit_window_seconds: int = Field(gt=0)
    trace_retention_seconds: int = Field(gt=0)
    cache_retention_seconds: int = Field(gt=0)
    outcome_retention_seconds: int = Field(default=2592000, gt=0)
    shadow_job_retention_seconds: int = Field(default=86400, gt=0)
    provider_health_retention_seconds: int = Field(gt=0)
    maintenance_interval_seconds: float = Field(gt=0)

    @model_validator(mode="after")
    def memory_hysteresis(self) -> "RuntimeSettings":
        if self.memory_resume_mb >= self.memory_soft_limit_mb:
            raise ValueError("memory_resume_mb must be below memory_soft_limit_mb")
        return self


class Identity(BaseModel):
    model_config = ConfigDict(extra="ignore")
    key_id: str
    tenant_id: str
    name: str
    role: Literal["admin", "user"]
    revoked: bool = False
    created_at: datetime


class KeyCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=100)
    role: Literal["admin", "user"] = "user"


class KeyCreated(BaseModel):
    key_id: str
    tenant_id: str
    name: str
    role: Literal["admin", "user"]
    api_key: str
