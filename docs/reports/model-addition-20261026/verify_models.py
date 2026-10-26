"""Fixed synthetic connection tests; no configuration, release or business-file writes."""
import argparse
from datetime import UTC, datetime
import hashlib
import json
from pathlib import Path
import sys

import httpx
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / "apps/api"), str(ROOT)]
parser = argparse.ArgumentParser()
parser.add_argument("--source", action="store_true")
parser.add_argument("--models", nargs="+", default=["glm-5.2", "glm-5.3"])
parser.add_argument("--repeat", type=int, choices=(1, 2, 3), default=1)
parser.add_argument("--purpose", choices=("answer", "query_understanding"), default="answer")
parser.add_argument("--output", required=True)
args = parser.parse_args()
out = Path(__file__).parent / args.output
assert out.resolve().parent == Path(__file__).parent.resolve()
record = {"at": datetime.now(UTC).isoformat(), "mode": "source-service" if args.source else "shared-api", "results": []}
env = dotenv_values(ROOT / ".env")
with httpx.Client(base_url="http://127.0.0.1:5100", trust_env=False, timeout=30,
                  headers={"Origin": "http://127.0.0.1:5173"}) as client:
    def request(method, path, **kwargs):
        response = client.request(method, path, **kwargs)
        response.raise_for_status()
        return response.json()

    request("POST", "/api/auth/login", json={"username": env["SMOKE_USERNAME"], "password": env["SMOKE_PASSWORD"]})
    try:
        before = request("GET", "/api/model-access/v1/state")
        draft = request("GET", "/api/model-access/v1/draft")
        if args.source:
            from starlette.requests import Request
            from app.api.auth import get_identity_service
            from app.api.model_access import get_model_access_service
            from app.core.config import get_settings
            from app.domain.model_access.contracts import ConnectionTestRequestV1

            settings = get_settings()
            identity = get_identity_service(settings)
            token = client.cookies.get(settings.auth_cookie_name)
            principal = identity.authenticate(token)
            assert principal is not None, "Source must authenticate the real server session"
            actor = identity.authorization.resolve(principal)
            scope = {"type": "http", "headers": [(b"cookie", f"{settings.auth_cookie_name}={token}".encode())]}
            service = get_model_access_service(Request(scope), settings, None)
            assert service.draft(actor)["revision"] == draft["revision"]
            record["source_hashes"] = {
                name: hashlib.sha256((ROOT / "apps/api/app/infrastructure/llm" / name).read_bytes()).hexdigest()
                for name in ("generator.py", "model_access_generator.py", "model_access_probe.py")
            }
        for repeat in range(args.repeat):
            for model_id in args.models:
                model = next(m for m in draft["models"] if m["model_id"] == model_id)
                connection = next(c for c in draft["connections"] if c["connection_id"] == model["connection_id"])
                payload = {"schema_version": "model-access.v1", "connection_id": connection["connection_id"],
                           "connection_revision": connection["revision"], "model_id": model_id, "purpose_id": args.purpose}
                if args.source:
                    from uuid import uuid4
                    request_id = uuid4().hex
                    result = service.test(ConnectionTestRequestV1.model_validate(payload), actor, request_id)
                else:
                    request_id = None
                    result = request("POST", "/api/model-access/v1/connection-tests", json=payload)
                record["results"].append({"repeat": repeat + 1, "request_id": request_id, "model_id": model_id, "result": result})
                out.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
                print(json.dumps(record["results"][-1], ensure_ascii=False), flush=True)
        record["publication_unchanged"] = before == request("GET", "/api/model-access/v1/state")
        record["draft_unchanged"] = draft == request("GET", "/api/model-access/v1/draft")
    finally:
        request("POST", "/api/auth/logout", json={})
        out.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
