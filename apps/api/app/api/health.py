"""Liveness / readiness. P0 deliverable — used by compose healthcheck and CI."""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app import __version__
from app.application.bootstrap.container import get_container

router = APIRouter(tags=["health"])


@router.get("/health")
@router.get("/healthz")
async def healthz() -> dict:
    """Liveness: the process is up."""
    return {"status": "ok", "version": __version__}


@router.get("/readyz")
def readyz() -> JSONResponse:
    """Check shared runtime construction; external tools have independent health.

    Run in the worker pool, like the request dependencies this check exercises.
    Never expose initialization exceptions or configuration on the public route.
    """
    try:
        get_container()
    except Exception:
        runtime_ready = False
    else:
        runtime_ready = True
    return JSONResponse(
        status_code=200 if runtime_ready else 503,
        content={
            "status": "ready" if runtime_ready else "not_ready",
            "version": __version__,
            "checks": {"config": True, "runtime": runtime_ready},
        },
    )
