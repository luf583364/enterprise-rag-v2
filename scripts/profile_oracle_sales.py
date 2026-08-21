"""Build and publish an OR sales DataProfile through the governed DB boundary."""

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
from app.domain.analytics.source_binding import (  # noqa: E402
    P0_OR_ORDER_SOURCE_BINDING_TEMPLATE_V2,
)
from app.application.oracle_sales_profile_query import (  # noqa: E402
    GovernedOracleSalesProfileQuery,
    OracleSalesProfileObservationV1,
    OracleSalesProfileQueryError,
)
from app.domain.db.catalog import ORACLE_SALES_PROFILE_QUERY_ID  # noqa: E402

_RATIO_QUANTUM = Decimal("0.000000000001")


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
                None
                if observation.duplicate_order_id_count == 0
                else "SOURCE_ORDER_ID_DUPLICATE"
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
                "pass"
                if observation.non_null_order_date_count == observation.row_count
                else "fail"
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


def main(argv: list[str] | None = None) -> int:
    """Run one explicit read-only profile observation and publish it once."""

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", type=Path, required=True)
    parser.add_argument("--profile-id", required=True)
    parser.add_argument("--profile-version", required=True)
    parser.add_argument("--revision", type=int, default=1)
    args = parser.parse_args(argv)

    from app.application.analytics_data_profile_registry import (
        FileSystemAnalyticsDataProfileRegistry,
    )
    from app.application.oracle_sales_profile_query import (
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
