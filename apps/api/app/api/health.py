"""Liveness / readiness. P0 deliverable — used by compose healthcheck and CI."""

from __future__ import annotations

from fastapi import APIRouter

from app import __version__

router = APIRouter(tags=["health"])


@router.get("/health")
@router.get("/healthz")
async def healthz() -> dict:
    """Liveness: the process is up."""
    return {"status": "ok", "version": __version__}


@router.get("/readyz")
async def readyz() -> dict:
    """Readiness: dependencies are reachable. P0 stub — wired to DB/vector/LLM in later phases."""
    return {
        "status": "ready",
        "version": __version__,
        "checks": {"config": True},
    }
