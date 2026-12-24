"""Offline chat acceptance. Neither the archive nor a route decision supplies the answer."""

from dataclasses import dataclass
from hashlib import sha256

from app.application.orchestration import bounded_agent_online as online
from app.tests.test_supervisor_http_sse_bridge import _events


class RecordedUnderstanding:
    """Replay a single turn at the semantic generator boundary only."""

    def __init__(self, query, record, charges, *, model, release):
        if (
            record["query_hash"] != sha256(query.encode()).hexdigest()
            or record["release"] != release
        ):
            raise ValueError("query or model release changed")
        responses = record["responses"]
        if not 1 <= len(responses) <= 2 or len(responses) != len(charges):
            raise ValueError("missing or extra model calls")
        self._calls = []
        for i, (response, charge) in enumerate(zip(responses, charges, strict=True), 1):
            if (
                charge["id"] != record["id"]
                or charge["num"] != i
                or charge["model"] != model
                or charge["kind"] != response["kind"]
                or not isinstance(response["raw"], str)
                or not response["raw"].strip()
            ):
                raise ValueError("model call provenance mismatch")
            self._calls.append((charge["prompt"], response["raw"]))
        self._used = 0
        self._invalid = False

    def generate(self, prompt, evidence, **kwargs):
        # Some callers translate a generation exception into a refusal. Still fail the audit.
        if self._invalid:
            raise AssertionError("previous replay mismatch")
        self._invalid = True
        if self._used >= len(self._calls) or evidence.items:
            raise AssertionError("unexpected semantic call or evidence")
        expected, raw = self._calls[self._used]
        if sha256(prompt.encode()).hexdigest() != expected:
            raise AssertionError("prompt differs from the recorded request")
        self._used += 1
        self._invalid = False
        return raw

    def verify_consumed(self):
        assert not self._invalid and self._used == len(self._calls), "incomplete semantic replay"


@dataclass(frozen=True)
class ChatDeliveryEvidence:
    text: str
    citations: tuple[str, ...]
    errors: tuple[str, ...]
    run_status: str
    history_status: str
    view_citations: tuple[str, ...]

    def require_completed(self):
        assert not self.errors and self.run_status == "completed"
        assert self.history_status == "complete"

    def require_unapproved_metric_explanation(self, *, route, rule_checks, queries):
        """An accurate capability refusal is still a failed data request."""
        flags = route["flags"]
        assert "LF_ANALYTICS_METRIC_NOT_APPROVED" in flags["reason_codes"]
        assert "DATA_QUERY_RULE_FORBIDDEN" not in flags["reason_codes"]
        assert not route.get("clarification")
        assert flags["execution_skipped"] and flags["retrieval_skipped"]
        assert not rule_checks and not queries and not self.citations and not self.view_citations
        assert self.run_status == self.history_status == "failed"
        assert self.errors == ("AGENT_DELIVERY_NOT_COMPLETED",)
        assert "不支持" in self.text and "统计口径" in self.text
        assert "未查询数据" in self.text and "未改用其他指标" in self.text
        assert "查询规则" in self.text
        assert not any(
            term in self.text
            for term in ("无数据", "没有数据", "记录", "零", "权限", "无权", "未匹配到")
        )
        assert not any(c.isdigit() for c in self.text)


def compare_delivery(events, history, *, session_id, question, run_status, order_detail=False):
    """Require one attributable user/assistant pair, even for a refusal or a failed run."""
    kinds = [e["type"] for e in events]
    assert kinds and kinds[0] == "start" and kinds.count("start") == 1
    assert kinds[-1] == "done" and kinds.count("done") == 1
    request_id = events[0]["request_id"]
    assert request_id and events[-1]["request_id"] == request_id
    assert events[0]["session_id"] == session_id
    assert history and history[-1]["role"] == "assistant", "missing final assistant history"
    assert len(history) >= 2
    user, message = history[-2:]
    assert user["session_id"] == message["session_id"] == session_id
    assert user["role"] == "user" and user["content"] == question
    assert message["request_id"] == request_id
    text = "".join(e["content"] for e in events if e["type"] == "answer_delta")
    assert text.strip()
    refs = [c for e in events if e["type"] == "citations" for c in e["items"]]
    ids = tuple(c["citation_id"] for c in refs)
    assert all(ids) and len(set(ids)) == len(ids)
    views = [e["view_model"] for e in events if e["type"] == "answer_view"]
    assert len(views) <= 1
    view = views[0] if views else None
    view_ids = ()
    if view is not None:
        assert view["request_id"] == request_id
        view_ids = tuple(c["citation_id"] for c in view["citations"])
        assert all(view_ids) and len(set(view_ids)) == len(view_ids)
    stored_view = (message.get("structured_result") or {}).get("answer_view_model")
    if order_detail:
        # server_memory_service withholds single-order detail until a new authorization.
        assert message["content"] == "订单明细需按当前权限重新查询。"
        assert message["citations"] == [] and stored_view is None
    else:
        assert text == message["content"]
        assert refs == message["citations"]
        assert view == stored_view
    return ChatDeliveryEvidence(
        text,
        ids,
        tuple(e["code"] for e in events if e["type"] == "error"),
        run_status,
        message["delivery_status"],
        view_ids,
    )


def read_chat_delivery(harness, body, response, *, order_detail=False):
    """Read the original response, recorded run stream and persisted conversation independently."""
    assert response.status_code == 200
    run_id = response.headers["x-agent-run-id"]
    state = online.store_for(harness.settings).read(run_id)
    assert state["runner_id"] == online.SUPERVISOR_RUNNER
    session_id = body["session_id"]
    replay = harness.client.get(f"/api/chat/agent-runs/{run_id}/events")
    history = harness.client.get(f"/api/sessions/{session_id}/messages")
    assert replay.status_code == history.status_code == 200
    events = _events(response.text)
    assert _events(replay.text) == events
    return compare_delivery(
        events,
        history.json(),
        session_id=session_id,
        question=body["message"],
        run_status=state["status"],
        order_detail=order_detail,
    )
