"""Factory for the P4-A observability sink."""

from __future__ import annotations

from pathlib import Path

from app.core.config import Settings
from app.domain.observability.sink import NullSink, ObservabilitySink
from app.infrastructure.observability.jsonl_sink import JsonlSink


def build_observability_sink(settings: Settings) -> ObservabilitySink:
    if settings.flags.observability:
        return JsonlSink(
            Path(settings.observability_log_dir),
            durable=settings.flags.operation_recording_required_v1,
        )
    return NullSink()
