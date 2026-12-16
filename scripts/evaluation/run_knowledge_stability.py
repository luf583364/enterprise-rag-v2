"""Compare fresh and continuous turns using the original PP questions and automatic routing."""

import argparse
from collections import Counter, defaultdict
from datetime import datetime
import json
from uuid import uuid4

from scripts.evaluation import run_business_quality as baseline
from scripts.verification.runtime_identity import verify_local_source


QUESTIONS = ("X01", "X02", "X03", "X04")


def schedule(repeats):
    for i in range(repeats):
        for key in QUESTIONS:
            yield "fresh", i + 1, key
        # Reverse alternate cycles so that the same question also immediately repeats.
        for key in QUESTIONS[::-1] if i % 2 else QUESTIONS:
            yield "continuous", i + 1, key


def signature(row):
    refs = {r["citation_id"]: (r["file_id"], r.get("page"), r.get("source_span"))
            for r in row["history_citations"]}
    blocks = []
    for block in row["answer_blocks"]:
        columns = tuple((col["label"], col.get("unit")) for col in block.get("columns", []))
        cells = tuple(tuple((cell.get("formatted_value"), cell.get("status"), tuple(refs[r] for r in cell["citation_ids"]))
                            for cell in data["cells"]) for data in block.get("rows", []))
        blocks.append((block["kind"], block.get("label"), block.get("body"), columns, cells,
                       tuple(refs[r] for r in block["citation_ids"])))
    return row["answer"], tuple(refs.values()), tuple(blocks)


def snapshot(client):
    catalog = baseline.read_json(client.get("/api/knowledge-bases/accessible"))
    releases = {k["kb_id"]: k["active_release_id"] for k in catalog["knowledge_bases"]}
    if not releases.get("PP"):
        raise baseline.Blocked("预期知识库不可用")
    return releases, catalog["authorization_revision"]


def run(client, folder, cases, method, repeats, identity):
    preference = baseline.model_preference(client, method)
    releases, revision = snapshot(client)
    previous = continuous = None
    variants = defaultdict(set)
    counts = Counter()
    previous_rejection = False
    mismatches = 0
    seen = set()
    with (folder / "results.jsonl").open("x", encoding="utf-8") as output:
        for mode, iteration, key in schedule(repeats):
            if snapshot(client) != (releases, revision):
                raise baseline.Blocked("发布版本或授权变化，已停止")
            if key == QUESTIONS[0] and mode == "fresh" and verify_local_source(5100) != identity:
                raise baseline.Blocked("服务版本变化，已停止")
            if mode == "fresh" or continuous is None:
                session = baseline.new_session(client, preference, f"稳定性 · {mode} · {iteration} · {key}")
                if session["session_id"] in seen:
                    raise baseline.Blocked("新会话标识重复")
                seen.add(session["session_id"])
                if mode == "continuous":
                    continuous = session
            else:
                session = continuous
            row = dict(case_id=key, step=key, iteration=iteration, mode=mode, method=method,
                       question=cases[key]["query"], attachment=None, expected_kb_ids=["PP"],
                       expected_releases={"PP": releases["PP"]}, auth_revision=revision,
                       fresh_session=mode == "fresh" or previous is None,
                       time=datetime.now().astimezone().isoformat())
            if not row["fresh_session"]:
                row.update(prior_request_id=previous["request_id"], prior_revision=previous["session_revision"])
            try:
                baseline.send(client, session, row, automatic_scope=True)
                issues = baseline.check(row)
                if not row["answer_blocks"] or not row.get("history_view_hash"):
                    issues.append("缺交付视图")
                previous_rejection = False
                if mode == "continuous":
                    if previous and "answer" in previous:
                        old = baseline.history(client, session["session_id"], previous["request_id"])
                        if (old["content"] != previous["answer"]
                                or old.get("citations") != previous["history_citations"]):
                            issues.append("上轮历史发生变化")
                    previous = row
                variants[key].add(signature(row))
                counts[mode, key] += 1
                if issues and issues != ["交付状态 partial"]:
                    mismatches += 1
                row.update(status="需复核" if issues else "初筛符合", notes=" / ".join(issues))
            except Exception as exc:
                row.update(status="运行异常", notes=str(exc) if isinstance(exc, baseline.Blocked) else type(exc).__name__)
                # Only a confirmed terminal refusal permits the next independent turn. Never retry a send.
                if (previous_rejection or not isinstance(exc, baseline.Blocked)
                        or row.get("error") != "MODEL_PROVIDER_REJECTED"
                        or row.get("history_error") != row["error"]
                        or row.get("task", {}).get("status") != "failed"):
                    raise
                previous_rejection = True
                if mode == "continuous":
                    previous = row
            finally:
                row["delivery_outcome"] = baseline.delivery_outcome(row)
                print(json.dumps(row, ensure_ascii=False), file=output, flush=True)
                print(mode, iteration, key, row.get("seconds"), row.get("notes"), flush=True)
    if verify_local_source(5100) != identity or snapshot(client) != (releases, revision):
        raise baseline.Blocked("结束时服务、发布或授权已变化")
    print("已保存轮次", counts, "正文及来源结构版本数", {k: len(v) for k, v in variants.items()})
    if mismatches or sum(counts.values()) != len(QUESTIONS) * repeats * 2:
        raise baseline.Blocked("存在未完成或核验异常的轮次，请查看明细")
    if any(len(v) != 1 for v in variants.values()):
        raise baseline.Blocked("存在回答差异，请查看明细")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", action="store_true")
    parser.add_argument("--method", choices=["cloud", "intranet"], required=True)
    parser.add_argument("--repeats", choices=range(1, 6), type=int, default=5)
    args = parser.parse_args()
    print("自动选库，独立会话和同一连续会话，共", args.repeats * 8, "次提问")
    if not args.run:
        return
    cases = {c["case_id"]: c for c in map(json.loads, baseline.CASES.read_text(encoding="utf-8").splitlines())
             if c["case_id"] in QUESTIONS}
    if set(cases) != set(QUESTIONS) or not all(c["scope"] == "数据相关 · PP" for c in cases.values()):
        raise baseline.Blocked("用例缺失或范围不一致")
    identity = verify_local_source(5100)
    folder = baseline.OUTPUT / (datetime.now().strftime("%Y%m%d-%H%M%S-stability-") + uuid4().hex[:6])
    folder.mkdir(parents=True)
    print(folder, identity, flush=True)
    (folder / "identity.json").write_text(json.dumps(identity), encoding="utf-8")
    with baseline.direct_client(5100) as client:
        baseline.login(client)
        try:
            run(client, folder, cases, args.method, args.repeats, identity)
        finally:
            client.post("/api/auth/logout", json={})
            if (folder / "results.jsonl").exists():
                baseline.workbook(folder, cases)


if __name__ == "__main__":
    main()
