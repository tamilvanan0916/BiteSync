"""Shared strict Pydantic v2 DTOs for Phase 4 endpoints."""

from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.core.config import EnvSource


class ErrorDetail(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str
    message: str


class ErrorResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    error: ErrorDetail


class EmptyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")


class HealthResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["ok"] = "ok"
    db_ready: bool
    env_source: EnvSource
    swiggy_token_dir_configured: bool
    swiggy_connected: Literal[False] = False
    pooled_ordering_available: Literal[False] = False
    host: str
    port: int
    shared_charge_simulated_paise: int
    solo_fee_assumed_paise: int
    single_worker_only: Literal[True] = True
    openapi_enabled: Literal[True] = True


class DemoSessionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    demo_token: str
    token_kind: Literal["demo"] = "demo"
    expires_at: str
