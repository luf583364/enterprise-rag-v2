"""P5 shadow-compare harness (skeleton).

The DoD gate: V2 must not regress vs V1 on mirrored traffic (route / evidence /
latency). This module owns the comparison *contract* + the pure verdict logic;
capturing the V1 baseline and mirroring live requests (shadow mode: V2 receives a
copy, does not reply to the user) are ops/Codex seams (P5 dispatch item 3).
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class ShadowSample(BaseModel):
    request_id: str
    session_id: str = ""
    query: str = ""
    route: str = ""
    citation_count: int = 0
    latency_ms: int = 0
    refused: bool = False


class ShadowComparison(BaseModel):
    request_id: str
    query: str = ""
    v1: ShadowSample | None = None
    v2: ShadowSample
    route_match: bool = True
    citation_delta: int = 0  # v2 - v1
    latency_delta_ms: int = 0
    regressed: bool = False
    reasons: list[str] = Field(default_factory=list)


def compare(
    v2: ShadowSample, v1: ShadowSample | None, *, latency_regress_ms: int = 2000
) -> ShadowComparison:
    reasons: list[str] = []
    route_match = True
    citation_delta = 0
    latency_delta = 0
    if v1 is not None:
        route_match = v1.route == v2.route
        citation_delta = v2.citation_count - v1.citation_count
        latency_delta = v2.latency_ms - v1.latency_ms
        if not route_match:
            reasons.append(f"route {v1.route}->{v2.route}")
        if citation_delta < 0:
            reasons.append(f"lost {-citation_delta} citations")
        if v2.refused and not v1.refused:
            reasons.append("v2 refused, v1 answered")
        if latency_delta > latency_regress_ms:
            reasons.append(f"slower by {latency_delta}ms")
    return ShadowComparison(
        request_id=v2.request_id,
        query=v2.query,
        v1=v1,
        v2=v2,
        route_match=route_match,
        citation_delta=citation_delta,
        latency_delta_ms=latency_delta,
        regressed=bool(reasons),
        reasons=reasons,
    )


class ShadowReport(BaseModel):
    total: int = 0
    regressed: int = 0
    route_mismatch: int = 0
    citation_loss: int = 0
    passed: bool = True  # gate: no regressions


def summarize(comparisons: list[ShadowComparison]) -> ShadowReport:
    regressed = [c for c in comparisons if c.regressed]
    return ShadowReport(
        total=len(comparisons),
        regressed=len(regressed),
        route_mismatch=sum(1 for c in comparisons if not c.route_match),
        citation_loss=sum(1 for c in comparisons if c.citation_delta < 0),
        passed=not regressed,
    )
