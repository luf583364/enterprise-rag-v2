import ast
from datetime import timedelta
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.domain.agent_run.delivery_v1 import (
    ContentBindingV1,
    DataTableOptionsV1,
    DeliveryPlanRequestV1,
    DeliveryPlanResultV1,
    DeliveryPlanV1,
    DeliverySectionSpecV1,
    DeliveryStateProjectionV1,
    SummaryOptionsV1,
)
from app.tests._delivery_contract_fixtures import (
    analysis_output,
    citation_catalog,
    delivery_plan,
    delivery_request,
    order_binding,
)


def test_delivery_plan_round_trips_and_is_self_hashing() -> None:
    plan = delivery_plan()
    restored = DeliveryPlanV1.model_validate(plan.model_dump(mode="json"))

    assert restored == plan
    assert restored.to_ref().artifact_hash == restored.content_hash
    tampered = plan.model_dump(mode="json")
    tampered["content_hash"] = "0" * 64
    with pytest.raises(ValidationError, match="content hash mismatch"):
        DeliveryPlanV1.model_validate(tampered)


def test_delivery_plan_request_closes_analysis_lineage() -> None:
    output = analysis_output()
    request = DeliveryPlanRequestV1(
        idempotency_key="delivery-key-1",
        analysis_output=output,
        analysis_output_ref=output.to_ref(),
        delivery_request=delivery_request(),
        citation_catalog=citation_catalog(),
    )
    assert request.analysis_output_ref == output.to_ref()

    with pytest.raises(ValidationError, match="Analysis output ref mismatch"):
        DeliveryPlanRequestV1(
            **{
                **request.model_dump(exclude={"schema_version", "analysis_output_ref"}),
                "analysis_output_ref": output.to_ref().model_copy(
                    update={"artifact_hash": "f" * 64}
                ),
            }
        )

    with pytest.raises(ValidationError, match="active ScopeGrant"):
        DeliveryPlanRequestV1(
            **{
                **request.model_dump(exclude={"schema_version", "delivery_request"}),
                "delivery_request": delivery_request().model_copy(
                    update={
                        "requested_at": analysis_output().scope_grant_ref.expires_at
                        + timedelta(seconds=1)
                    }
                ),
            }
        )


def test_delivery_sections_are_typed_ordered_and_bound() -> None:
    with pytest.raises(ValidationError, match="options kind mismatch"):
        DeliverySectionSpecV1(
            section_id="bad-section",
            kind="summary",
            label_key="delivery.summary",
            order=0,
            binding=order_binding(),
            options=DataTableOptionsV1(),
        )

    with pytest.raises(ValidationError, match="non-empty binding"):
        DeliverySectionSpecV1(
            section_id="empty-section",
            kind="summary",
            label_key="delivery.summary",
            order=0,
            binding=ContentBindingV1(),
            options=SummaryOptionsV1(),
        )

    plan = delivery_plan()
    reversed_sections = tuple(reversed(plan.sections))
    with pytest.raises(ValidationError, match="sorted by order"):
        DeliveryPlanV1.create(
            **{
                **plan.model_dump(exclude={"schema_version", "content_hash", "sections"}),
                "sections": reversed_sections,
            }
        )


def test_delivery_result_and_projection_have_typed_terminal_semantics() -> None:
    plan = delivery_plan()
    result = DeliveryPlanResultV1(
        result_id="delivery-result-1",
        outcome="planned",
        plan=plan,
        reason_codes=("DELIVERY_PLANNED",),
    )
    projection = DeliveryStateProjectionV1(
        idempotency_key="delivery-key-1",
        delivery_plan_ref=plan.to_ref(),
        outcome=result.outcome,
        section_count=len(plan.sections),
        next_action="project_frontend",
        reason_codes=result.reason_codes,
    )
    assert projection.projection_hash == projection.projection_hash
    assert "sections" not in type(projection).model_fields
    assert "analysis_output" not in type(projection).model_fields

    with pytest.raises(ValidationError, match="requires exactly one plan"):
        DeliveryPlanResultV1(
            result_id="delivery-result-invalid",
            outcome="refused",
            plan=plan,
            reason_codes=("DELIVERY_REFUSED",),
        )


def test_delivery_contract_has_no_open_any_or_framework_imports() -> None:
    path = Path(__file__).parents[1] / "domain" / "agent_run" / "delivery_v1.py"
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    imports = {node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    assert "Any" not in source
    assert "dict[" not in source
    assert not any(
        name.startswith(("fastapi", "sqlalchemy", "langgraph", "langchain", "app.infrastructure"))
        for name in imports
    )
