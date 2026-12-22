"""Read-only transport projection of one already verified Delivery view."""

from collections.abc import Iterator
from typing import Literal

from app.domain.agent_run.delivery_stream_v1 import Begin, BlockSlot
from app.schemas.events import AnswerViewModel, DeliveryChunkEvent
from app.application.delivery.sse import answer_delta_chunks

MAX_DELIVERY_CHUNKS = 4096
_WHOLE_KINDS = {"key_findings", "limitations", "citations", "refusal"}


def delivery_chunks(
    view: AnswerViewModel,
    *,
    version: Literal["delivery-stream.v1", "delivery-stream.v2"] = "delivery-stream.v1",
) -> Iterator[DeliveryChunkEvent]:
    blocks = sorted(
        (b for b in view.blocks if b.kind not in {"actions", "artifact"}), key=lambda b: b.order
    )
    totals = {
        b.block_id: len(b.body)
        if b.kind == "summary"
        else len(b.items)
        if b.kind == "metric_grid"
        else len(b.rows)
        if b.kind == "data_table"
        else len(b.categories)
        if b.kind == "chart"
        else 1
        for b in blocks
    }
    count = 1 + sum(
        2 + (len(answer_delta_chunks(b.body)) if b.kind == "summary" else totals[b.block_id])
        for b in blocks
    )
    if not blocks or count > MAX_DELIVERY_CHUNKS:
        raise ValueError("delivery_incremental_budget_exceeded")
    sequence = 0

    def event(payload) -> DeliveryChunkEvent:
        nonlocal sequence
        sequence += 1
        return DeliveryChunkEvent(
            schema_version=version,
            request_id=view.request_id,
            trace_id=view.trace_id,
            view_model_id=view.view_model_id,
            sequence=sequence,
            payload=payload,
        )

    yield event(
        Begin(
            view_schema_version=view.schema_version,
            expected_content_hash=view.content_hash,
            delivery_plan_ref=view.delivery_plan_ref,
            view_revision=getattr(view, "revision", None),
            locale=view.locale,
            timezone=view.timezone,
            data_as_of=view.data_as_of,
            citations=view.citations,
            capabilities=view.capabilities if version == "delivery-stream.v2" else None,
            blocks=tuple(
                BlockSlot(
                    block_id=b.block_id, kind=b.kind, order=b.order, total_items=totals[b.block_id]
                )
                for b in blocks
            ),
        )
    )
    for block in blocks:
        data = block.model_dump(mode="json")
        header = dict(data)
        if block.kind == "summary":
            header.pop("body")
        elif block.kind == "metric_grid":
            header["items"] = [
                {k: item[k] for k in ("metric_id", "label", "unit")} for item in data["items"]
            ]
        elif block.kind == "data_table":
            header.pop("rows")
        elif block.kind == "chart":
            header.pop("accessible_summary")
            header["series"] = [
                {k: v for k, v in item.items() if k != "values"} for item in data["series"]
            ]
        else:
            header = {
                k: data[k]
                for k in (
                    "kind",
                    "block_id",
                    "label",
                    "order",
                    "binding",
                    "citation_ids",
                    "visibility",
                )
            }
        yield event({"operation": "block_start", "header": header})
        if block.kind == "summary":
            for content in answer_delta_chunks(block.body):
                yield event({"operation": "text", "block_id": block.block_id, "content": content})
        elif block.kind == "metric_grid":
            for item in block.items:
                yield event({"operation": "metric", "block_id": block.block_id, "item": item})
        elif block.kind == "data_table":
            for row in block.rows:
                yield event({"operation": "row", "block_id": block.block_id, "row": row})
        elif block.kind == "chart":
            for index in range(len(block.categories)):
                yield event(
                    {
                        "operation": "chart_period",
                        "block_id": block.block_id,
                        "index": index,
                        "values": [
                            {"series_id": s["series_id"], "value": s["values"][index]}
                            for s in data["series"]
                        ],
                    }
                )
        elif block.kind in _WHOLE_KINDS:
            yield event({"operation": "block", "block": block})
        yield event(
            {
                "operation": "block_end",
                "block_id": block.block_id,
                "received_items": totals[block.block_id],
                "accessible_summary": block.accessible_summary if block.kind == "chart" else None,
            }
        )
