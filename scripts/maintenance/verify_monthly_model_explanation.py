"""One explicitly invoked real-model chat; no retries or raw-row persistence."""

import argparse
from datetime import UTC, datetime
from decimal import Decimal
import hashlib
from http.cookiejar import CookieJar
import json
from pathlib import Path
import sys
import time
from urllib import request
from urllib.error import URLError
from uuid import uuid4

from dotenv import dotenv_values
import psutil

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "apps/api")]

def main():
    from scripts.maintenance.smoke_test import credentials_from_environment, _request_json, _parse_sse
    from app.domain.agent_run.answer_view_model_v2 import AnswerViewModelV2

    parser = argparse.ArgumentParser()
    parser.add_argument("--receipt", required=True, type=Path)
    parser.add_argument("--total-only", action="store_true")
    args = parser.parse_args()
    destination = args.receipt.resolve()
    if not destination.is_relative_to(ROOT / "logs") or destination.exists():
        raise ValueError("choose a new receipt path under repository logs")
    base = "http://127.0.0.1:5100"
    opener = request.build_opener(request.ProxyHandler({}), request.HTTPCookieProcessor(CookieJar()))
    opener.addheaders = [("Origin", base)]

    def api(method, path, payload=None):
        return _request_json(method, base + path, payload=payload, opener=opener,
                             timeout=90, expose_error_body=False)

    receipt = {"captured_utc": datetime.now(UTC).isoformat(), "chat_requests": 0,
               "passed": False, "raw_rows_saved": False, "direct_db_writes": 0}
    logged_in = False
    try:
        ready_at = time.monotonic() + 30
        while True:
            try:
                api("GET", "/health")
                break
            except (URLError, TimeoutError):
                if time.monotonic() >= ready_at:
                    raise
                time.sleep(0.25)
        pids = {conn.pid for conn in psutil.net_connections(kind="tcp")
                if conn.status == "LISTEN" and conn.laddr.port == 5100}
        assert len(pids) == 1
        proc = psutil.Process(pids.pop())
        assert Path(proc.cwd()).resolve() == ROOT / "apps/api"
        touched = (ROOT / ".env", *(
            ROOT / name for name in (
                "apps/api/app/application/analysis/analytics_summary_scope.py",
                "apps/api/app/application/analysis/analytics_explanation.py",
                "apps/api/app/api/chat_model_runtime.py",
                "apps/api/app/domain/network_policy/policy.py",
            )
        ))
        assert all(path.stat().st_mtime <= proc.create_time() for path in touched), "restart API first"
        receipt["api_pid"] = proc.pid
        username, password = credentials_from_environment(dotenv_values(ROOT / ".env"))
        api("POST", "/api/auth/login", {"username": username, "password": password})
        logged_in = True
        availability = api("GET", "/api/model-access/v1/availability")
        session = api("POST", "/api/sessions", {
            "session_type": "dialogue", "title": "受控月度汇总模型解读验收" + ("·总额" if args.total_only else ""),
            "network_preference": {"contract_version": "network-policy.v1", "answer_method": "cloud",
                                   "expected_availability_revision": availability["availability_revision"]},
        })
        sid = session["session_id"]
        receipt["session_id"] = sid
        assert api("GET", f"/api/sessions/{sid}/memory-capability")["turn_state"] == "ready"
        payload = {
            "session_id": sid, "message": (
                "只告诉我2025年全年的销售总额，用一句话回答。" if args.total_only
                else "我想要看一下，2025年的全年的销售额情况"
            ),
            "stream": True, "workspace_mode": "auto", "history": [], "attachment_refs": [],
            "client_correlation_id": "summary-model-" + uuid4().hex, "expected_session_revision": 0,
            "network_contract_version": "network-policy.v1", "answer_method": "cloud",
            "expected_network_binding_revision": session["network_binding"]["revision"],
        }
        receipt["chat_requests"] = 1
        destination.write_text(json.dumps(receipt, indent=2), encoding="utf-8")
        started = time.monotonic()
        req = request.Request(base + "/api/chat", method="POST", data=json.dumps(payload).encode(),
                              headers={"Content-Type": "application/json", "Accept": "text/event-stream"})
        events = []
        with opener.open(req, timeout=90) as stream:
            frame = []
            for line in stream:
                frame.append(line.decode("utf-8"))
                if line.strip():
                    continue
                events.extend(_parse_sse("".join(frame)))
                frame = []
                if events and events[-1]["type"] == "done":
                    break
        receipt.update(wall_ms=round((time.monotonic() - started) * 1000),
                       request_id=events[-1].get("request_id"), events=[item["type"] for item in events])
        assert events[-1]["type"] == "done" and not any(item["type"] == "error" for item in events)
        view = AnswerViewModelV2.model_validate(next(item["view_model"] for item in events if item["type"] == "answer_view"))
        narrative = next(block.body for block in view.blocks if block.kind == "summary")
        print(json.dumps({"request_id": receipt["request_id"], "narrative": narrative}, ensure_ascii=False))
        assert not any(code.startswith("EXPLANATION_") and code != "EXPLANATION_PARTIAL" for code in view.reason_codes), "model explanation degraded"
        assert "数据摘要" not in narrative and "解读服务暂不可用" not in narrative
        if args.total_only:
            assert len(narrative) <= 120 and "\n\n" not in narrative
        deltas = [item["content"] for item in events if item["type"] == "answer_delta"]
        assert deltas and "".join(deltas) == narrative
        table = next(block for block in view.blocks if block.kind == "data_table")
        values = [next(cell.value for cell in row.cells if cell.column_id == "sales_amount_total") for row in table.rows]
        total = next(item.value for block in view.blocks if block.kind == "metric_grid" for item in block.items if item.metric_id == "sales_amount_total")
        assert len(values) == 12 and all(isinstance(value, Decimal) for value in values)
        assert sum(values) == total
        receipt.update(narrative_hash=hashlib.sha256(narrative.encode()).hexdigest(),
                       narrative_length=len(narrative), delta_count=len(deltas),
                       month_count=len(values), total_equals_month_sum=True,
                       reason_codes=list(view.reason_codes), citation_count=len(view.citations),
                       explanation_quality="partially_verified" if "EXPLANATION_PARTIAL" in view.reason_codes else "verified", passed=True)
    except Exception as exc:
        receipt["failure_type"] = type(exc).__name__
        raise
    finally:
        destination.write_text(json.dumps(receipt, indent=2, ensure_ascii=False), encoding="utf-8")
        if logged_in:
            api("POST", "/api/auth/logout")
        print(json.dumps(receipt, ensure_ascii=False))


if __name__ == "__main__":
    main()
