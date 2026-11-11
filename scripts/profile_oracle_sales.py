"""Build an OR Profile or publish its quality gate through governed boundaries."""

from __future__ import annotations

import argparse
from datetime import UTC, datetime
import json
import sys
from decimal import ROUND_HALF_EVEN, Decimal, localcontext
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
API_ROOT = REPO_ROOT / "apps" / "api"
if str(API_ROOT) not in sys.path:
    sys.path.insert(0, str(API_ROOT))

from app.domain.analytics.data_profile import (  # noqa: E402
    OR_EP_OPERATIONAL_PROFILE_FAMILY,
    SingleSourceDataProfileV1,
)
from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1  # noqa: E402
from app.domain.analytics.data_quality import (  # noqa: E402
    SalesLogisticsDataQualityPolicyV1,
    build_sales_order_profile_quality_gate,
)
from app.domain.analytics.source_binding import (  # noqa: E402
    P0_OR_ORDER_SOURCE_BINDING_TEMPLATE_V2,
)
from app.application.data_services.analytics_data_profile_registry import (  # noqa: E402
    FileSystemAnalyticsDataProfileRegistry,
)
from app.application.data_services.analytics_data_quality_gate_registry import (  # noqa: E402
    FileSystemAnalyticsDataQualityGateRegistry,
)
from app.application.data_services.analytics_source_binding_registry import (  # noqa: E402
    FileSystemAnalyticsSourceBindingRegistry,
)
from app.application.data_services.oracle_sales_profile_query import (  # noqa: E402
    GovernedOracleSalesProfileQuery,
    OracleSalesProfileObservationV1,
    OracleSalesProfileQueryError,
)
from app.domain.db.catalog import ORACLE_SALES_PROFILE_QUERY_ID  # noqa: E402

_RATIO_QUANTUM = Decimal("0.000000000001")

# Owner-approved authority for the fixed profile-observation policy below.
P0_SALES_ANALYTICS_OWNER_DECISION_REF = "2026-08-21-sales-logistics-analytics-five-layer-primary-v1"
P0_OR_PROFILE_OBSERVATION_POLICY_ID = "data-quality-policy:or-sales-profile-observation"
P0_OR_PROFILE_OBSERVATION_POLICY_VERSION = "or-sales-profile-observation.v1"
P0_OR_PROFILE_OBSERVATION_POLICY_REVISION = 1


def profile_oracle_sales(
    query: GovernedOracleSalesProfileQuery,
    *,
    profile_id: str,
    revision: int,
    profile_version: str,
    observed_at: datetime,
) -> SingleSourceDataProfileV1:
    """Create one self-verifying profile without returning source detail rows."""

    if observed_at.tzinfo is None or observed_at.utcoffset() is None:
        raise ValueError("observed_at must be timezone-aware")
    observation = OracleSalesProfileObservationV1.model_validate(
        query.execute_profile_observation(
            query_id=ORACLE_SALES_PROFILE_QUERY_ID,
            readonly=True,
            observed_at=observed_at,
        )
    )
    if observation.query_id != ORACLE_SALES_PROFILE_QUERY_ID:
        raise ValueError("profile observation did not resolve the fixed catalog query")
    if observation.observed_at != observed_at:
        raise OracleSalesProfileQueryError("ORACLE_SALES_PROFILE_RESULT_INVALID")
    if observation.row_count == 0:
        raise OracleSalesProfileQueryError("ORACLE_SALES_PROFILE_EMPTY")
    non_null_order_ids = observation.row_count - observation.null_order_id_count
    if non_null_order_ids == 0:
        raise OracleSalesProfileQueryError("ORACLE_SALES_PROFILE_KEY_UNAVAILABLE")
    if (
        observation.non_null_order_date_count == 0
        or observation.min_order_date is None
        or observation.max_order_date is None
    ):
        raise OracleSalesProfileQueryError("ORACLE_SALES_PROFILE_DATE_UNAVAILABLE")
    if (
        observation.data_as_of != observation.max_order_date
        or observation.max_order_date > observation.observed_at
    ):
        raise OracleSalesProfileQueryError("ORACLE_SALES_PROFILE_RESULT_INVALID")

    limitations: list[str] = []
    quality: list[dict[str, object]] = []

    key_valid_ratio = _ratio(non_null_order_ids, observation.row_count)
    if observation.null_order_id_count:
        limitations.append("SOURCE_ORDER_ID_NULL")
    quality.append(
        {
            "quality_metric_id": "source_order_id_valid_ratio",
            "value": key_valid_ratio,
            "unit": "ratio",
            "status": "pass" if observation.null_order_id_count == 0 else "fail",
            "limitation_code": (
                None if observation.null_order_id_count == 0 else "SOURCE_ORDER_ID_NULL"
            ),
        }
    )

    unique_ratio = _ratio(observation.distinct_order_id_count, non_null_order_ids)
    if observation.duplicate_order_id_count:
        limitations.append("SOURCE_ORDER_ID_DUPLICATE")
    quality.append(
        {
            "quality_metric_id": "source_order_id_unique_ratio",
            "value": unique_ratio,
            "unit": "ratio",
            "status": "pass" if observation.duplicate_order_id_count == 0 else "fail",
            "limitation_code": (
                None if observation.duplicate_order_id_count == 0 else "SOURCE_ORDER_ID_DUPLICATE"
            ),
        }
    )

    order_date_ratio = _ratio(
        observation.non_null_order_date_count,
        observation.row_count,
    )
    if observation.non_null_order_date_count != observation.row_count:
        limitations.append("SALES_ORDER_PERIOD_NULL")
    quality.append(
        {
            "quality_metric_id": "sales_order_period_valid_ratio",
            "value": order_date_ratio,
            "unit": "ratio",
            "status": (
                "pass" if observation.non_null_order_date_count == observation.row_count else "fail"
            ),
            "limitation_code": (
                None
                if observation.non_null_order_date_count == observation.row_count
                else "SALES_ORDER_PERIOD_NULL"
            ),
        }
    )

    return SingleSourceDataProfileV1.create(
        profile_id=profile_id,
        revision=revision,
        profile_version=profile_version,
        profile_family=OR_EP_OPERATIONAL_PROFILE_FAMILY,
        source_system="or-sales-operational",
        source_role="sales",
        source_binding_version=P0_OR_ORDER_SOURCE_BINDING_TEMPLATE_V2.binding_version,
        schema_fingerprint=observation.schema_fingerprint,
        content_fingerprint=observation.content_fingerprint,
        source_observed_at=observation.observed_at,
        data_as_of=observation.data_as_of,
        row_count=observation.row_count,
        date_ranges=(
            {
                "time_role_id": "sales_order_period",
                "range_start": observation.min_order_date,
                "range_end": observation.max_order_date,
                "non_null_row_count": observation.non_null_order_date_count,
            },
        ),
        key_uniqueness=(
            {
                "semantic_key_id": "source_order_id",
                "observed_row_count": observation.row_count,
                "distinct_key_count": observation.distinct_order_id_count,
                "null_key_count": observation.null_order_id_count,
                "duplicate_key_count": observation.duplicate_order_id_count,
                "is_unique": observation.duplicate_order_id_count == 0,
                "is_non_null": observation.null_order_id_count == 0,
            },
        ),
        data_quality=tuple(quality),
        limitations=tuple(sorted(limitations)),
    )


def _ratio(numerator: int, denominator: int) -> Decimal:
    if denominator <= 0:
        raise OracleSalesProfileQueryError("ORACLE_SALES_PROFILE_RESULT_INVALID")
    precision = max(38, len(str(abs(numerator))) + len(str(abs(denominator))) + 16)
    with localcontext() as context:
        context.prec = precision
        context.rounding = ROUND_HALF_EVEN
        return (Decimal(numerator) / Decimal(denominator)).quantize(_RATIO_QUANTUM)


def publish_sales_order_profile_quality_gate(
    *,
    profile_ref: VersionedArtifactRefV1,
    profile_registry_root: Path,
    quality_gate_registry_root: Path,
    gate_id: str,
    gate_revision: int,
) -> dict[str, object]:
    """Publish one exact Profile-derived gate without Oracle or runtime access."""

    resolved_ref = VersionedArtifactRefV1.model_validate(
        profile_ref.model_dump(mode="json", round_trip=True)
    )
    profile = FileSystemAnalyticsDataProfileRegistry(profile_registry_root).load(
        resolved_ref,
        expected_profile_family=OR_EP_OPERATIONAL_PROFILE_FAMILY,
        expected_source_system="or-sales-operational",
        expected_source_binding_version=(P0_OR_ORDER_SOURCE_BINDING_TEMPLATE_V2.binding_version),
    )
    policy = SalesLogisticsDataQualityPolicyV1.create(
        policy_id=P0_OR_PROFILE_OBSERVATION_POLICY_ID,
        revision=P0_OR_PROFILE_OBSERVATION_POLICY_REVISION,
        policy_version=P0_OR_PROFILE_OBSERVATION_POLICY_VERSION,
        sentinel_date_rules=(),
    )
    gate = build_sales_order_profile_quality_gate(
        gate_id=gate_id,
        revision=gate_revision,
        profile=profile,
        policy=policy,
    )
    gate_ref = FileSystemAnalyticsDataQualityGateRegistry(quality_gate_registry_root).publish(gate)
    return {
        "gate_ref": gate_ref.model_dump(mode="json", round_trip=True),
        "profile_ref": profile.to_ref().model_dump(mode="json", round_trip=True),
        "policy_ref": policy.to_ref().model_dump(mode="json", round_trip=True),
        "row_counts": {
            item.entity_kind: {
                "input": item.input_row_count,
                "unique": item.unique_row_count,
                "duplicate": item.duplicate_row_count,
            }
            for item in gate.grain_gates
        },
    }


def publish_sales_order_source_binding(
    *,
    profile_ref: VersionedArtifactRefV1,
    profile_registry_root: Path,
    source_binding_registry_root: Path,
) -> dict[str, object]:
    """Publish the owner-approved OR_ORDER binding for one exact Profile."""

    resolved_ref = VersionedArtifactRefV1.model_validate(
        profile_ref.model_dump(mode="json", round_trip=True)
    )
    profile = FileSystemAnalyticsDataProfileRegistry(profile_registry_root).load(
        resolved_ref,
        expected_profile_family=OR_EP_OPERATIONAL_PROFILE_FAMILY,
        expected_source_system="or-sales-operational",
        expected_source_binding_version=P0_OR_ORDER_SOURCE_BINDING_TEMPLATE_V2.binding_version,
    )
    binding = P0_OR_ORDER_SOURCE_BINDING_TEMPLATE_V2.publish(
        profile=profile,
        status="enabled",
    )
    binding_ref = FileSystemAnalyticsSourceBindingRegistry(source_binding_registry_root).publish(
        binding
    )
    return {
        "binding_ref": binding_ref.model_dump(mode="json", round_trip=True),
        "profile_ref": profile.to_ref().model_dump(mode="json", round_trip=True),
        "binding_version": binding.binding_version,
        "status": binding.status,
    }


def _publish_quality_gate_main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="profile_oracle_sales.py publish-quality-gate",
        description=(
            "Publish the fixed OR Profile-observation quality gate authorized by ADR "
            f"{P0_SALES_ANALYTICS_OWNER_DECISION_REF}."
        ),
    )
    parser.add_argument("--profile-registry-root", type=Path, required=True)
    parser.add_argument("--quality-gate-registry-root", type=Path, required=True)
    parser.add_argument("--profile-id", required=True)
    parser.add_argument("--profile-schema-version", required=True)
    parser.add_argument("--profile-revision", type=int, required=True)
    parser.add_argument("--profile-hash", required=True)
    parser.add_argument("--gate-id", required=True)
    parser.add_argument("--gate-revision", type=int, required=True)
    args = parser.parse_args(argv)
    result = publish_sales_order_profile_quality_gate(
        profile_ref=VersionedArtifactRefV1(
            artifact_id=args.profile_id,
            artifact_schema_version=args.profile_schema_version,
            revision=args.profile_revision,
            artifact_hash=args.profile_hash,
        ),
        profile_registry_root=args.profile_registry_root,
        quality_gate_registry_root=args.quality_gate_registry_root,
        gate_id=args.gate_id,
        gate_revision=args.gate_revision,
    )
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0


def _publish_source_binding_main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="profile_oracle_sales.py publish-source-binding",
        description=(
            "Publish the fixed OR_ORDER SourceBinding authorized by ADR "
            f"{P0_SALES_ANALYTICS_OWNER_DECISION_REF}."
        ),
    )
    parser.add_argument("--profile-registry-root", type=Path, required=True)
    parser.add_argument("--source-binding-registry-root", type=Path, required=True)
    parser.add_argument("--profile-id", required=True)
    parser.add_argument("--profile-schema-version", required=True)
    parser.add_argument("--profile-revision", type=int, required=True)
    parser.add_argument("--profile-hash", required=True)
    args = parser.parse_args(argv)
    result = publish_sales_order_source_binding(
        profile_ref=VersionedArtifactRefV1(
            artifact_id=args.profile_id,
            artifact_schema_version=args.profile_schema_version,
            revision=args.profile_revision,
            artifact_hash=args.profile_hash,
        ),
        profile_registry_root=args.profile_registry_root,
        source_binding_registry_root=args.source_binding_registry_root,
    )
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0


def main(argv: list[str] | None = None) -> int:
    """Run one explicit read-only profile observation and publish it once."""

    arguments = list(argv) if argv is not None else sys.argv[1:]
    if arguments and arguments[0] == "publish-quality-gate":
        return _publish_quality_gate_main(arguments[1:])
    if arguments and arguments[0] == "publish-source-binding":
        return _publish_source_binding_main(arguments[1:])

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", type=Path, required=True)
    parser.add_argument("--profile-id", required=True)
    parser.add_argument("--profile-version", required=True)
    parser.add_argument("--revision", type=int, default=1)
    args = parser.parse_args(arguments)

    from app.application.data_services.oracle_sales_profile_query import (
        OracleSalesProfileQueryAdapter,
    )
    from app.core.app_config import get_app_config
    from app.core.config import get_settings
    from app.domain.db.catalog import build_oracle_sales_profile_query_catalog
    from app.infrastructure.db.factory import build_sql_executor

    catalog = build_oracle_sales_profile_query_catalog()
    executor = build_sql_executor(
        get_settings(),
        get_app_config(),
        query_catalog=catalog,
    )
    observed_at = datetime.now(UTC)
    profile = profile_oracle_sales(
        OracleSalesProfileQueryAdapter(catalog=catalog, executor=executor),
        profile_id=args.profile_id,
        revision=args.revision,
        profile_version=args.profile_version,
        observed_at=observed_at,
    )
    ref = FileSystemAnalyticsDataProfileRegistry(args.artifact_root).publish(profile)
    print(json.dumps(ref.model_dump(mode="json"), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
