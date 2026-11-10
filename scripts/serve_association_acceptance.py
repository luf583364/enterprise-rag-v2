"""Local acceptance server over a consistent app-state copy; no chat/model requests."""
import os
from pathlib import Path
import sqlite3
import sys
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps/api"))


def main():
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env", override=False)
    from app.core.config import get_settings

    settings = get_settings()
    if not settings.database_url.startswith("sqlite:///"):
        raise RuntimeError("Acceptance copy requires a local SQLite state database")
    source = Path(settings.database_url.removeprefix("sqlite:///")).resolve()
    target = ROOT / "apps/api/logs" / f"association-acceptance-{uuid4().hex[:12]}.db"
    with sqlite3.connect(source.as_uri() + "?mode=ro", uri=True) as reader:
        with sqlite3.connect(target) as writer:
            reader.backup(writer)
    os.environ["DATABASE_URL"] = f"sqlite:///{target.as_posix()}"
    os.environ["FF_V2_ENTITY_ASSOCIATIONS_V1"] = "true"
    os.environ["CORS_ORIGINS"] = "http://127.0.0.1:5174,http://localhost:5174"
    get_settings.cache_clear()

    from alembic import command
    from alembic.config import Config

    config = Config(str(ROOT / "apps/api/alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "apps/api/alembic"))
    config.set_main_option("sqlalchemy.url", os.environ["DATABASE_URL"])
    command.upgrade(config, "head")

    from app.main import create_app
    from starlette.responses import JSONResponse
    import uvicorn

    app = create_app(start_background_workers=False)

    @app.middleware("http")
    async def local_acceptance_boundary(request, call_next):
        route = request.url.path
        permitted = route.startswith(("/api/admin/entity-registry", "/api/admin/data-services",
            "/api/admin/knowledge-base-operations", "/api/knowledge-bases", "/api/auth", "/api/identity", "/api/health"))
        if (not permitted or request.method not in {"GET", "HEAD", "OPTIONS"}
                and not route.startswith(("/api/admin/entity-registry", "/api/auth"))):
            return JSONResponse({"detail": "LOCAL_ASSOCIATION_ACCEPTANCE_ONLY"}, status_code=403)
        response = await call_next(request)
        response.headers["X-Acceptance-Data"] = "local-state-copy"
        return response

    print(f"Local association acceptance: http://127.0.0.1:5101 state={target.name}", flush=True)
    # No startup jobs, skill recovery, cleanup loops, or scheduled model calls.
    uvicorn.run(app, host="127.0.0.1", port=5101, lifespan="off", access_log=False)


if __name__ == "__main__":
    main()
