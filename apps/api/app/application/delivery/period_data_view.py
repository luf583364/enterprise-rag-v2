"""Project a receipt-bound analysis for the sales and logistics BI pages."""

from datetime import timedelta
from decimal import Decimal
from app.domain.analytics.period_dataset import PERIOD_RULES
from app.schemas.data_platform import PeriodDataResultV1, PeriodDisplayRow


def period_data_view(envelope, snapshot, receipt, state, analysis):
    query = envelope.data_query
    title, source, _, _ = PERIOD_RULES[query.rule_id]
    # Scale only verified, nonnegative table values. Missing days keep a gap.
    values = [None if r[1] == "无记录" else Decimal(r[1]) for r in analysis.rows]
    present = [v for v in values if v is not None]
    scale = max(present) if present and min(present) >= 0 else None
    rows = tuple(
        PeriodDisplayRow(
            label=r[0],
            cells=r[1:],
            bar_percent=(int(v / scale * 100) if scale else 0)
            if scale is not None and v is not None
            else None,
        )
        for r, v in zip(analysis.rows, values, strict=True)
    )
    return PeriodDataResultV1(
        request_id=envelope.request_context.request_id,
        trace_id=envelope.request_context.trace_id,
        rule_id=query.rule_id,
        definition_hash=query.definition_hash,
        source_id=source,
        period_start=query.period_start,
        period_end_exclusive=query.period_end_exclusive,
        granularity=query.granularity,
        content_hash=snapshot.content_hash,
        data_version=snapshot.data_version,
        receipt_id=receipt.receipt_id,
        data_as_of=receipt.data_as_of,
        verified_at=snapshot.verified_at,
        expires_at=snapshot.created_at + timedelta(days=1),
        snapshot_state=state,
        title=title,
        summary=analysis.summary,
        columns=analysis.columns,
        rows=rows,
    )
