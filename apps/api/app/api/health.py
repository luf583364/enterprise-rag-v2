"""Liveness / readiness. P0 deliverable — used by compose healthcheck and CI."""

from __future__ import annotations

from fastapi import APIRouter

from app import __version__
from app.core.config import get_settings

router = APIRouter(tags=["health"])


@router.get("/healthz")
async def healthz() -> dict:
    """Liveness: the process is up."""
    return {"status": "ok", "version": __version__, "env": get_settings().app_env}


@router.get("/readyz")
async def readyz() -> dict:
    """Readiness: dependencies are reachable. P0 stub — wired to DB/vector/LLM in later phases."""
    flags = get_settings().flags
    return {
        "status": "ready",
        "checks": {"config": True},
        "flags": flags.model_dump(),
    }
