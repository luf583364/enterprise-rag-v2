"""At most three synthetic understanding calls through the configured adapter.

No runtime flags, customer data, tools, SQL, indexes, or evaluation sets are changed.
Only safe contract projections are emitted; provider errors and endpoints are hidden.
"""

from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "apps" / "api"))

from app.core.app_config import get_app_config  # noqa: E402
from app.core.config import get_settings  # noqa: E402
from app.domain.agent_run.understanding import (  # noqa: E402
    MultiGoalUnderstandingError, parse_understanding_candidate_v2,
)
from app.domain.context.rewriter import LlmSemanticUnderstander  # noqa: E402
from app.domain.network_policy.errors import EgressPolicyDenied  # noqa: E402
from app.infrastructure.llm.factory import build_llm_generator, build_semantic_understander  # noqa: E402
from app.infrastructure.llm.model_runtime_scope import require_legacy_model_access  # noqa: E402


def _capacity(total: int) -> str:
    parts = ["导出虚构产品甲的完整产品清单"]
    parts.extend(f"查询虚构测试订单 RD{index:08d} 的状态，单独交付" for index in range(1, total - 1))
    parts.append("将前述订单结果生成报告")
    return "；".join(parts) + "。"


CASES = (
    ("synthetic_three", 3, "查询虚构测试订单 RD00000001 的状态；概括《虚构审批制度甲.md》的完整内容；将前述两项结果生成报告。"),
    ("synthetic_eight", 8, _capacity(8)),
    ("synthetic_ten", 10, _capacity(10)),
)


def emit(**values):
    print(json.dumps(values, ensure_ascii=False, separators=(",", ":")), flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--execute", action="store_true", help="Run only if the existing model-access guard permits it.")
    args = parser.parse_args()
    # Existing provider logging may include endpoint/error payload text.
    logging.disable(logging.CRITICAL)
    try:
        settings, config = get_settings(), get_app_config()
        source = "dedicated" if settings.flags.query_understanding_brain_v1 else "shared"
        if settings.flags.network_modes_v1:
            emit(stage="readiness", outcome="unavailable", reason="CURRENT_PUBLISHED_MODEL_SCOPE_REQUIRED",
                 adapter_source=source, model_calls=0, runtime_flags_changed=False)
            return 2
        require_legacy_model_access()
        if source == "dedicated":
            adapter = build_semantic_understander(settings, config, contract_version="v2")
        else:
            generator = build_llm_generator(settings, config)
            adapter = LlmSemanticUnderstander(generator, contract_version="v2") if generator else None
        if adapter is None:
            emit(stage="readiness", outcome="unavailable", reason="CONFIGURED_PROVIDER_UNAVAILABLE",
                 adapter_source=source, model_calls=0, runtime_flags_changed=False)
            return 2
    except EgressPolicyDenied:
        emit(stage="readiness", outcome="unavailable", reason="CURRENT_MODEL_ACCESS_NOT_AUTHORIZED", model_calls=0)
        return 2
    except Exception:
        emit(stage="readiness", outcome="unavailable", reason="CONFIGURATION_NOT_READY", model_calls=0)
        return 2
    emit(stage="readiness", outcome="configured", adapter_source=source,
         contract_version="understanding-candidate.v2", transport_readiness="unverified",
         model_calls=0, runtime_flags_changed=False)
    if not args.execute:
        return 0
    failed = False
    for case_id, expected, query in CASES:
        started = time.monotonic()
        try:
            raw = adapter.generate(query, [])
            candidate = parse_understanding_candidate_v2(raw, effective_query=query)
            requirements = sorted((*candidate.goal_candidates, *candidate.unmapped_requirements), key=lambda item: item.ordinal)
            passed = len(requirements) == expected and [item.ordinal for item in requirements] == list(range(1, expected + 1))
            emit(stage="sample", case_id=case_id, outcome="valid" if passed else "requirement_mismatch",
                 expected_requirements=expected, actual_requirements=len(requirements),
                 goal_types=[item.goal_type for item in candidate.goal_candidates],
                 output_intents=[item.output_intent for item in candidate.goal_candidates],
                 unmapped_requirements=len(candidate.unmapped_requirements),
                 dependency_counts=[len(item.depends_on_candidate_ids) for item in candidate.goal_candidates],
                 latency_ms=round((time.monotonic() - started) * 1000), real_model_response=True)
            failed |= not passed
        except MultiGoalUnderstandingError as exc:
            emit(stage="sample", case_id=case_id, outcome="rejected", reason=exc.code,
                 latency_ms=round((time.monotonic() - started) * 1000), real_model_response=True)
            failed = True
        except Exception:
            emit(stage="sample", case_id=case_id, outcome="unavailable", reason="PROVIDER_OR_ACCESS_UNAVAILABLE",
                 latency_ms=round((time.monotonic() - started) * 1000), real_model_response=False)
            return 2
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
