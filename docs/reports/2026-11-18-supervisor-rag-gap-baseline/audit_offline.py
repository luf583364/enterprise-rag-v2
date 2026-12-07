"""Audit existing offline RAG gap and baseline artifacts without executing the app."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any


REPORT_DIR = Path(__file__).resolve().parent
REPO_ROOT = REPORT_DIR.parents[2]
GAP_RUN_DIR = (
    REPO_ROOT
    / ".tmp"
    / "verification"
    / "conversation-context"
    / "local"
    / "last-tool"
    / "test_knowledge_query_gap_loop_0"
    / "runs"
    / "cceddbfd296619a914377f76f58f0d715e3919556857add0383d20d0c6026cf2"
)
RAG_REAL_DIR = REPO_ROOT / ".tmp" / "verification" / "rag-real"
RAG_CHAIN_DIR = REPO_ROOT / ".tmp" / "verification" / "rag-chain"
RAG_METRICS = REPO_ROOT / "docs" / "reports" / "2026-11-10-rag-relevance-metrics.json"
RAG_REAL_METRICS = (
    REPO_ROOT / "docs" / "reports" / "2026-11-10-rag-relevance-real-metrics.json"
)


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def relative_path(path: Path) -> str:
    return path.relative_to(REPO_ROOT).as_posix()


def file_record(path: Path) -> dict[str, Any]:
    return {
        "path": relative_path(path),
        "bytes": path.stat().st_size,
        "sha256": sha256(path),
    }


def parse_tool_content(content: Any) -> dict[str, Any] | None:
    if not isinstance(content, str):
        return None
    try:
        value = json.loads(content)
    except json.JSONDecodeError:
        return None
    return value if isinstance(value, dict) else None


def inspect_gap_run() -> dict[str, Any]:
    summary_path = GAP_RUN_DIR / "summary.json"
    state_path = GAP_RUN_DIR / "state.json"
    events_path = GAP_RUN_DIR / "events.jsonl"
    summary = load_json(summary_path)
    state = load_json(state_path)["state"]
    payload = state["payload"]
    tool_calls = state.get("tool_calls", [])
    transcript = state.get("transcript", [])

    gap_calls = [
        call
        for call in tool_calls
        if call.get("name") == "search_enterprise_knowledge"
        and str(call.get("arguments", {}).get("gap", "")).strip()
    ]
    knowledge_outputs: list[dict[str, Any]] = []
    for message in transcript:
        if message.get("type") != "tool":
            continue
        observation = parse_tool_content(message.get("content"))
        if observation and observation.get("schema_version") == "bounded-knowledge-observation.v1":
            knowledge_outputs.append(
                {
                    "tool_call_id": message.get("tool_call_id"),
                    "result_ref": observation.get("result_ref"),
                    "goal_ids": [
                        entry.get("goal_id")
                        for entry in observation.get("coverage", {}).get("entries", [])
                    ],
                    "outcome": observation.get("status"),
                }
            )

    initial_knowledge_goals = {
        call.get("arguments", {}).get("goal_ids", [None])[0]
        for call in tool_calls
        if call.get("name") == "search_enterprise_knowledge"
        and not str(call.get("arguments", {}).get("gap", "")).strip()
    }
    gap_goals = {
        call.get("arguments", {}).get("goal_ids", [None])[0] for call in gap_calls
    }
    same_goal = bool(initial_knowledge_goals & gap_goals)
    unique_result_hashes = sorted(
        {
            output.get("result_ref", {}).get("artifact_hash")
            for output in knowledge_outputs
            if output.get("result_ref", {}).get("artifact_hash")
        }
    )

    return {
        "kind": "synthetic_gap_loop",
        "status": "observed",
        "files": [
            file_record(summary_path),
            file_record(state_path),
            file_record(events_path),
        ],
        "original_request": payload.get("message"),
        "gap_calls": [
            {
                "name": call.get("name"),
                "query": call.get("arguments", {}).get("query"),
                "gap": call.get("arguments", {}).get("gap"),
                "goal_ids": call.get("arguments", {}).get("goal_ids"),
                "outcome": call.get("outcome"),
            }
            for call in gap_calls
        ],
        "initial_knowledge_goal_ids": sorted(
            goal_id for goal_id in initial_knowledge_goals if goal_id
        ),
        "gap_goal_ids": sorted(goal_id for goal_id in gap_goals if goal_id),
        "same_goal_gap_followup": same_goal,
        "knowledge_result_artifact_hashes": unique_result_hashes,
        "interpretation": (
            "The artifact records a non-empty gap argument, but the gap call targets "
            "another original knowledge Goal. It is a multi-Goal selection trace, "
            "not a same-Goal supplement with parent Evidence merged into a new revision."
        ),
    }


def inspect_retrieval_baseline() -> dict[str, Any]:
    metrics = load_json(RAG_METRICS)
    comparisons: list[dict[str, Any]] = []
    for case in metrics.get("queries", []):
        before_ranks = [
            rank
            for rank in case.get("before", {}).get("target_ranks", {}).values()
            if isinstance(rank, int)
        ]
        after_ranks = [
            rank
            for rank in case.get("after", {}).get("target_ranks", {}).values()
            if isinstance(rank, int)
        ]
        before_best = min(before_ranks) if before_ranks else None
        after_best = min(after_ranks) if after_ranks else None
        comparisons.append(
            {
                "query": case.get("query"),
                "before_best_target_rank": before_best,
                "after_best_target_rank": after_best,
                "rank_improved": (
                    before_best is not None
                    and after_best is not None
                    and after_best < before_best
                ),
                "rank_worsened": (
                    before_best is not None
                    and after_best is not None
                    and after_best > before_best
                ),
            }
        )

    return {
        "kind": "retrieval_baseline_comparison",
        "status": "usable_as_retrieval_only",
        "files": [file_record(RAG_METRICS), file_record(RAG_REAL_METRICS)],
        "release_id": metrics.get("release_id"),
        "index_id": metrics.get("index_id"),
        "query_count": len(comparisons),
        "comparisons": comparisons,
        "real_query_attempts": len(load_json(RAG_REAL_METRICS).get("attempts", [])),
        "new_provider_calls_in_selector_replay": load_json(RAG_REAL_METRICS)
        .get("selector_replay", {})
        .get("new_provider_calls"),
        "interpretation": (
            "This is a before/after retrieval ranking comparison on fixed material. "
            "It has no same-Goal supplement action, merged Evidence revision, or "
            "post-supplement Analysis/Delivery proof."
        ),
    }


def inspect_complex_synthetic_chain() -> dict[str, Any]:
    xml_paths = [
        RAG_CHAIN_DIR / "analysis-red2.xml",
        RAG_CHAIN_DIR / "agent-final.xml",
        RAG_CHAIN_DIR / "selection-red.xml",
    ]
    files = [file_record(path) for path in xml_paths if path.exists()]
    suites: list[dict[str, Any]] = []
    for path in xml_paths:
        if not path.exists():
            continue
        root = ET.parse(path).getroot()
        suite_nodes = root.findall(".//testsuite")
        suites.append(
            {
                "path": relative_path(path),
                "tests": sum(int(node.get("tests", "0")) for node in suite_nodes),
                "failures": sum(int(node.get("failures", "0")) for node in suite_nodes),
                "errors": sum(int(node.get("errors", "0")) for node in suite_nodes),
                "has_gap_language": bool(
                    re.search(
                        r"missing|conflict|stale|补充|缺证|冲突|时效",
                        path.read_text(encoding="utf-8", errors="replace"),
                        re.IGNORECASE,
                    )
                ),
            }
        )
    return {
        "kind": "complex_synthetic_chain",
        "status": "usable_as_contract_and_failure_evidence",
        "files": files,
        "suites": suites,
        "interpretation": (
            "The frozen synthetic chain covers missing/conflicting/stale evidence "
            "classification and delivery boundaries. It does not contain a paired "
            "same-Goal pre-supplement/post-supplement result with new source evidence."
        ),
    }


def inspect_real_agent_comparison() -> dict[str, Any]:
    verified_summary = RAG_REAL_DIR / "verified-summary.json"
    before = RAG_REAL_DIR / "before-results.json"
    after = RAG_REAL_DIR / "after-results.json"
    before_followup = RAG_REAL_DIR / "before-followup.json"
    after_followup = RAG_REAL_DIR / "after-followup.json"
    summary = load_json(verified_summary)
    before_results = load_json(before)
    after_results = load_json(after)
    before_cases = {case.get("id"): case for case in before_results.get("cases", [])}
    after_cases = {case.get("id"): case for case in after_results.get("cases", [])}
    status_changes: list[dict[str, Any]] = []
    for case_id in sorted(set(before_cases) | set(after_cases)):
        before_turn = (before_cases.get(case_id, {}).get("turns") or [{}])[0]
        after_turn = (after_cases.get(case_id, {}).get("turns") or [{}])[0]
        status_changes.append(
            {
                "case_id": case_id,
                "before_progress": before_turn.get("progress"),
                "after_progress": after_turn.get("progress"),
                "before_answer_prefix": str(before_turn.get("answer", ""))[:120],
                "after_answer_prefix": str(after_turn.get("answer", ""))[:120],
            }
        )
    return {
        "kind": "synthetic_agent_before_after",
        "status": "usable_with_strict_limits",
        "files": [
            file_record(verified_summary),
            file_record(before),
            file_record(after),
            file_record(before_followup),
            file_record(after_followup),
        ],
        "same_model_release": before_results.get("model_release")
        == after_results.get("model_release"),
        "status_changes": status_changes,
        "meter": summary.get("meter"),
        "interpretation": (
            "The paired Agent material is useful for frozen synthetic regression "
            "and status classification. It changes broader runtime/candidate "
            "conditions and does not isolate a bounded knowledge supplement."
        ),
    }


def build_report() -> dict[str, Any]:
    gap = inspect_gap_run()
    retrieval = inspect_retrieval_baseline()
    chain = inspect_complex_synthetic_chain()
    agent = inspect_real_agent_comparison()
    return {
        "schema": "supervisor-rag-gap-baseline-audit.v1",
        "generated_on": "2026-11-18",
        "execution_mode": "offline_read_only",
        "network_calls": 0,
        "model_calls": 0,
        "business_system_calls": 0,
        "reusable_entries": {
            "synthetic_gap_signal": True,
            "retrieval_before_after": True,
            "complex_evidence_failure_cases": True,
            "same_goal_supplement_benefit_comparison": False,
        },
        "evidence": {
            "gap_run": gap,
            "retrieval_baseline": retrieval,
            "complex_synthetic_chain": chain,
            "agent_before_after": agent,
        },
        "blockers": [
            {
                "id": "B1",
                "statement": (
                    "No existing artifact pairs the same original Goal before and "
                    "after a bounded supplement with a new Evidence revision."
                ),
                "impact": "Cannot prove supplement filled a concrete missing fact.",
            },
            {
                "id": "B2",
                "statement": (
                    "The available gap-loop trace uses a non-empty gap argument for "
                    "another original Goal, so it is not same-Goal supplementation."
                ),
                "impact": "Cannot use it as Supervisor supplement execution evidence.",
            },
            {
                "id": "B3",
                "statement": (
                    "The available retrieval and Agent before/after materials vary "
                    "retrieval/index or runtime conditions, rather than supplement "
                    "only."
                ),
                "impact": "A ranking or status change cannot be attributed to the "
                "supplement path.",
            },
            {
                "id": "B4",
                "statement": (
                    "No paired post-supplement citation catalog, Analysis hash, and "
                    "Delivery hash is present in the offline materials."
                ),
                "impact": "Cannot prove end-to-end governed delivery after supplement.",
            },
        ],
        "required_follow_up_authorization": [
            {
                "scope": "offline_synthetic",
                "request": (
                    "Authorize or provide one frozen same-Goal fixture containing "
                    "parent Evidence, explicit missing requirement, one bounded "
                    "supplement result, cumulative Evidence, Analysis and Delivery "
                    "hashes, plus a no-progress control."
                ),
                "needed_to_prove": [
                    "gap is typed and tied to original Goal",
                    "supplement result is new and source-bound",
                    "parent Evidence remains immutable",
                    "post-supplement Analysis/Delivery uses the new revision",
                    "no-progress and duplicate supplement stop",
                ],
            },
            {
                "scope": "real_benefit",
                "request": (
                    "Separate future authorization for real model/embedding/network "
                    "and approved source scope, with explicit request/token/time "
                    "budget, if formal switching evidence is required."
                ),
                "needed_to_prove": [
                    "real complex RAG adds a supported fact or removes repeated retrieval",
                    "benefit is isolated from index/runtime changes",
                    "citations and final user delivery remain correct",
                ],
            },
        ],
        "decision": {
            "current": "partial_offline_evidence_only",
            "switch_recommendation": "保留试验入口",
            "benefit_claim": "not established",
            "goal_completion_effect": (
                "This subtask advances evidence packaging but does not close the "
                "complex RAG benefit or Supervisor supplement acceptance criteria."
            ),
        },
    }


def write_outputs(report: dict[str, Any]) -> None:
    output_json = REPORT_DIR / "audit-result.json"
    output_md = REPORT_DIR / "report.md"
    output_json.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    lines = [
        "# Supervisor 复杂 RAG 缺项补查与基线对照离线审查",
        "",
        f"- 生成日期：{report['generated_on']}",
        "- 执行模式：只读离线；未调用真实模型、网络或业务系统。",
        "- 复核命令：`python docs/reports/2026-11-18-supervisor-rag-gap-baseline/audit_offline.py --check`。",
        "- 原始日志：`.tmp/verification/supervisor-rag-gap-baseline-audit.log`。",
        "- 覆盖边界：仅读取既有 JSON/XML/日志并计算 SHA-256；不启动应用、不写入生产代码。",
        "- 当前结论：已有可复用的 gap 信号、复杂证据边界和检索前后对照；尚无可证明的同一 Goal 补查收益对照。",
        "- 切换建议：保留试验入口。",
        "",
        "## 已形成的可审查材料",
        "",
        "| 材料 | 可证明内容 | 不能证明 |",
        "| --- | --- | --- |",
        "| 合成 gap-loop | 存在显式 gap 参数和多 Goal 继续执行痕迹 | 同一 Goal 补查、累计 Evidence、补查收益 |",
        "| 检索 before/after | 固定材料上的候选排名变化、负例仍可能有弱匹配 | 最终答案正确性、补查收益、减少重复取证 |",
        "| 复杂 RAG 合成链 | 缺证、冲突、时效和交付边界的失败/回归材料 | 补查后新证据闭合和真实收益 |",
        "| Agent before/after | 冻结合成 Agent 的状态与交付差异 | 将变化归因于 supplement |",
        "",
        "## 关键判定",
        "",
        f"- gap-loop 是否为同一 Goal 补查：`{report['evidence']['gap_run']['same_goal_gap_followup']}`。",
        f"- 固定检索对照问题数：`{report['evidence']['retrieval_baseline']['query_count']}`。",
        f"- 可复用的同一 Goal 补查收益对照：`{report['reusable_entries']['same_goal_supplement_benefit_comparison']}`。",
        "- 不计算收益百分比；排名改善不等于事实补齐，状态由 failed 变 refused 也不等于检索收益。",
        "",
        "## 阻断",
        "",
    ]
    for blocker in report["blockers"]:
        lines.append(f"- `{blocker['id']}`：{blocker['statement']} {blocker['impact']}")
    lines.extend(
        [
            "",
            "## 后续所需授权或材料",
            "",
            "- 离线优先：提供或批准一个同一 Goal 的冻结补查夹具，包含 parent Evidence、typed gap、一次补查、累计 Evidence、Analysis/Delivery 哈希和无进展控制。",
            "- 正式收益：另行批准真实模型/embedding/网络和来源范围、请求/Token/时间预算；当前批次不沿用旧额度。",
            "",
            "机器结果：`audit-result.json`。",
            "",
            "本报告没有把已有检索排名变化、模型状态变化或测试通过数包装成复杂 RAG 收益。",
        ]
    )
    output_md.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="write the audit outputs")
    args = parser.parse_args()
    report = build_report()
    if args.check:
        write_outputs(report)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
