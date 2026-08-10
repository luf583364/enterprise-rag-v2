import pytest
from pydantic import ValidationError

from app.application.legacy_chat_ingress_adapter import LegacyChatIngressAdapter
from app.domain.query_routing.query_envelope import RequestedResources
from app.schemas.chat import ChatRequest
from app.schemas.chat_ingress import RequestedResourcesInput


def test_resource_scope_defaults_to_auto_without_explicit_resources() -> None:
    request = ChatRequest(message="查询采购制度")
    ingress = LegacyChatIngressAdapter().to_ingress(request)

    assert ingress.requested_resources.selection_mode == "auto"
    assert ingress.requested_resources.knowledge_base_ids == ()


def test_legacy_kb_id_is_preserved_as_explicit_hard_scope() -> None:
    request = ChatRequest(message="查询采购制度", kb_id="kb-procurement")
    ingress = LegacyChatIngressAdapter().to_ingress(request)

    assert ingress.requested_resources.selection_mode == "scoped"
    assert ingress.requested_resources.knowledge_base_ids == ("kb-procurement",)


def test_scoped_mode_requires_resources_and_auto_modes_reject_them() -> None:
    with pytest.raises(ValidationError, match="requires resource_ids"):
        ChatRequest(message="查询采购制度", resource_scope_mode="scoped")

    for mode in ("auto", "all_authorized"):
        with pytest.raises(ValidationError, match="cannot include explicit resources"):
            ChatRequest(
                message="查询采购制度",
                resource_scope_mode=mode,
                resource_ids=["kb-procurement"],
            )


def test_new_scoped_request_round_trips_through_legacy_adapter() -> None:
    original = ChatRequest(
        message="查询采购制度",
        resource_scope_mode="scoped",
        resource_ids=["kb-procurement", "kb-finance"],
    )
    ingress = LegacyChatIngressAdapter().to_ingress(original)

    assert ingress.requested_resources.selection_mode == "scoped"
    assert ingress.requested_resources.knowledge_base_ids == (
        "kb-procurement",
        "kb-finance",
    )


def test_requested_resources_infer_legacy_scope_but_reject_ambiguous_explicit_mode() -> None:
    inferred = RequestedResources.model_validate(
        {"knowledge_base_ids": ["kb-procurement"]}
    )
    ingress_inferred = RequestedResourcesInput.model_validate(
        {"knowledge_base_ids": ["kb-procurement"]}
    )

    assert inferred.selection_mode == "scoped"
    assert ingress_inferred.selection_mode == "scoped"

    with pytest.raises(ValidationError, match="only scoped"):
        RequestedResources(
            selection_mode="auto",
            knowledge_base_ids=["kb-procurement"],
        )
