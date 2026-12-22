"""Count static rule signals, never execute the scanned code. Run from the repo root."""

import ast
import hashlib
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path("apps/api/app")
PATTERN_CALLS = {
    "compile",
    "search",
    "match",
    "fullmatch",
    "findall",
    "finditer",
    "split",
    "sub",
    "subn",
}


def main():
    totals = Counter()
    counts = defaultdict(Counter)
    duplicates = defaultdict(set)
    for path in sorted(ROOT.rglob("*.py")):
        relative = path.relative_to(ROOT)
        if "tests" in relative.parts or path.name.startswith("test_"):
            continue
        group = "/".join(relative.parts[: min(2, len(relative.parts) - 1)]) or "."
        count = counts[group]
        count["files"] += 1
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))):
            if isinstance(node, ast.Compare) and any(
                isinstance(op, (ast.In, ast.NotIn, ast.Eq, ast.NotEq)) for op in node.ops
            ):
                if any(
                    isinstance(v, ast.Constant)
                    and isinstance(v.value, str)
                    and any("\u4e00" <= c <= "\u9fff" for c in v.value)
                    for v in (node.left, *node.comparators)
                ):
                    count["comparisons"] += 1
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                continue
            fn = node.func
            if not (
                isinstance(fn.value, ast.Name) and fn.value.id == "re" and fn.attr in PATTERN_CALLS
            ):
                continue
            count["regex"] += 1
            if (
                node.args
                and isinstance(node.args[0], ast.Constant)
                and isinstance(node.args[0].value, str)
            ):
                duplicates[node.args[0].value].add(relative.as_posix())
    print("directory,files,re_calls,chinese_comparisons")
    for group, count in sorted(counts.items()):
        totals.update(count)
        print(f"{group},{count['files']},{count['regex']},{count['comparisons']}")
    print(f"TOTAL,{totals['files']},{totals['regex']},{totals['comparisons']}")
    print("pattern_sha256,distinct_files,paths")
    for pattern, paths in sorted(duplicates.items(), key=lambda pair: (-len(pair[1]), pair[0])):
        if len(paths) > 1:
            print(
                hashlib.sha256(pattern.encode()).hexdigest(),
                len(paths),
                "|".join(sorted(paths)),
                sep=",",
            )


if __name__ == "__main__":
    main()
