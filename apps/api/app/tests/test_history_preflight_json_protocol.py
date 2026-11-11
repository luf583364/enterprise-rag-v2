"""History selection keeps its small budget available for the JSON verdict."""

import pytest

from app.domain.context.rewriter import LlmQueryRewriter
from app.domain.network_policy.errors import EgressPolicyDenied
from app.tests.test_model_access_generator import FakeClient, adapter, full_reply


class BudgetSensitiveClient(FakeClient):
    def request_json(self, policy, url, **kwargs):
        body = kwargs["payload"]
        self.responses = (
            full_reply(text='{"needs_history":false,"confidence":0.99}')
            if body.get("response_format") == {"type": "json_object"}
            and body.get("thinking") == {"type": "disabled"}
            else full_reply(text="", reason="length")
        )
        return super().request_json(policy, url, **kwargs)


@pytest.mark.parametrize(
    "query",
    [
        "先不要读取文件，不生成文件，也不要查询数据；只解释接下来怎样核对表格内容，简短说明即可。",
        "重新生成Excel，工作表名称改为任务清单新版；内容只有一行：乙组负责清点资料。以本条原文为准，不读取附件。",
    ],
)
def test_published_history_preflight_requests_supported_json_without_spending_budget_on_reasoning(
    query,
):
    client = BudgetSensitiveClient({})
    authorized = []
    model = adapter(
        "openai_compatible",
        client=client,
        provider_key="deepseek",
        model_id="deepseek-flash",
        purpose="query_rewrite",
        authorize=authorized.append,
    )
    assert LlmQueryRewriter(model).requires_history(query) is False
    body = client.calls[0][1]["payload"]
    assert body["max_tokens"] == 128
    assert len(client.calls) == 1 and len(authorized) == 2
    assert query in body["messages"][0]["content"]


@pytest.mark.parametrize("structured_output", [None, False])
def test_legacy_query_rewrite_does_not_acquire_a_new_capability_requirement(structured_output):
    client = FakeClient(full_reply(text='{"needs_history":true,"confidence":0.99}'))
    model = adapter("openai_compatible", client=client, purpose="query_rewrite")
    model._model = model._model.model_copy(
        update={
            "capabilities": model._model.capabilities.model_copy(
                update={"structured_output": structured_output}
            )
        }
    )
    assert LlmQueryRewriter(model).requires_history("Continue the earlier task") is True
    assert "response_format" not in client.calls[0][1]["payload"]


def test_json_preflight_still_refuses_truncation_and_authorization_denial():
    client = FakeClient(
        full_reply(text='{"needs_history":true,"confidence":0.99}', reason="length")
    )
    model = adapter(client=client, purpose="query_rewrite")
    assert LlmQueryRewriter(model).requires_history("Continue the earlier task") is None

    def denied(_):
        raise EgressPolicyDenied("source_revoked")

    rejected = adapter(client=client, purpose="query_rewrite", authorize=denied)
    with pytest.raises(EgressPolicyDenied, match="source_revoked"):
        LlmQueryRewriter(rejected).requires_history("Continue the earlier task")
    assert len(client.calls) == 1
