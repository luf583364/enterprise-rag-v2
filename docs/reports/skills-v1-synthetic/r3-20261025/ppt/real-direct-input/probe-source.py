"""One opt-in synthetic multipage assay; retain tool arguments only in this fixture."""

from datetime import UTC, datetime
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[5]
sys.path[:0] = [str(ROOT / "apps/api"), str(ROOT / "scripts")]

from app.infrastructure.llm.model_access_generator import PublishedModelGenerator
import skills_v1_real_agent_probe as probe

IMAGE = "sha256:4a174128ca57b186f0e5d08a22c4d4776fdcfaeb0370e1a162262fdc985fde38"


def main():
    if sys.argv[1:] not in (["--execute"], ["--execute-direct-input"]):
        raise SystemExit("An explicit fixed synthetic experiment is required.")
    output = Path(__file__).parent / ("real-direct-input" if sys.argv[1:] == ["--execute-direct-input"] else "real-multipage")
    if output.exists():
        raise SystemExit("Evidence directory already exists; never retry or overwrite it.")
    output.mkdir(parents=True)
    (output / 'probe-source.py').write_bytes(Path(__file__).read_bytes())
    original = PublishedModelGenerator.complete_tool_turn
    seen = set()

    def observed(generator, request, *, timeout, usage_sink=None):
        entry = {"started_at": datetime.now(UTC).isoformat(), "purpose": generator._binding.purpose_id,
                 "synthetic_only": True, "recent_tool_results": []}
        for message in request.messages:
            if message.role == "tool" and message.tool_call_id not in seen:
                seen.add(message.tool_call_id)
                entry["recent_tool_results"].append({"tool_call_id": message.tool_call_id,
                                                     "content": message.content})
        try:
            response = original(generator, request, timeout=timeout, usage_sink=usage_sink)
            entry["assistant"] = response["choices"][0]["message"]
            return response
        except BaseException as exc:
            entry["error_type"] = type(exc).__name__
            raise
        finally:
            entry["finished_at"] = datetime.now(UTC).isoformat()
            data = json.dumps(entry, ensure_ascii=False)
            if len(data.encode()) > 2 * 1024 * 1024:
                raise RuntimeError("Synthetic tool observation budget exceeded")
            with (output / "synthetic-tool-records.jsonl").open("a", encoding="utf-8") as stream:
                stream.write(data + "\n")

    PublishedModelGenerator.complete_tool_turn = observed
    sys.argv = [str(ROOT / "scripts/skills_v1_real_agent_probe.py"), "--execute", "--kind", "source_report",
                "--format", "pptx", "--report-multipage", "--image", IMAGE, "--output", str(output)]
    try:
        return probe.main()
    finally:
        PublishedModelGenerator.complete_tool_turn = original


if __name__ == "__main__":
    raise SystemExit(main())
