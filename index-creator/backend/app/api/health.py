"""Liveness / configuration sanity endpoint."""
from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

from app.settings import get_settings

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    status: str
    version: str
    ollama_model: str
    security_master_present: bool
    strategies_dir: str


@router.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    settings = get_settings()
    return HealthResponse(
        status="ok",
        version="0.1.0",
        ollama_model=settings.ollama_model,
        security_master_present=settings.security_master_path.exists(),
        strategies_dir=str(settings.strategies_dir),
    )
