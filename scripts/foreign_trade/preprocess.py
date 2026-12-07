"""Rebuild bounded dashboard observations from source records, without network access."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import UTC, datetime
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

CODE_ROOT = Path(__file__).resolve().parent
BUCKETS = {
    "raw_material_candidate": "原料候选",
    "finished_product_candidate": "制品候选",
    "review_required": "待复核",
    "outside_pp_default": "默认范围外",
}


def array_items(path: Path):
    """Read one object at a time; reject truncated arrays and trailing data."""
    decoder = json.JSONDecoder()
    with path.open(encoding="utf-8-sig") as stream:
        buffer, pos, eof = "", 0, False

        def refill():
            nonlocal buffer, pos, eof
            chunk = stream.read(1024 * 1024)
            buffer, pos, eof = buffer[pos:] + chunk, 0, not chunk

        def next_char():
            nonlocal pos
            while True:
                pos = re.match(r"\s*", buffer[pos:]).end() + pos
                if pos < len(buffer):
                    return buffer[pos]
                if eof:
                    raise ValueError("Unexpected end of source array")
                refill()

        if next_char() != "[":
            raise ValueError("Expected source array")
        pos += 1
        first = True
        while True:
            char = next_char()
            if char == "]":
                if (buffer[pos + 1:] + stream.read()).strip():
                    raise ValueError("Trailing source data")
                return
            if not first:
                if char != ",":
                    raise ValueError("Expected comma")
                pos += 1
                if next_char() == "]":
                    raise ValueError("Trailing comma")
            while True:
                try:
                    row, end = decoder.raw_decode(buffer, pos)
                    pos = end
                    break
                except json.JSONDecodeError:
                    if eof:
                        raise
                    refill()
            if not isinstance(row, dict):
                raise ValueError("Expected source object")
            yield row
            first = False


def file_hash(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def entity_key(source, entity):
    # Names are exact normalized matching candidates, never verified legal entities.
    value = entity.get("source_id") or entity.get("name_matching")
    return (source, "id" if entity.get("source_id") else "name", value) if value else None


def summarize(path: Path, source_hash: str, source_name: str):
    groups = {}
    total, dates, rules, seen = 0, [], set(), set()
    for bucket, label in BUCKETS.items():
        groups[bucket] = dict(label=label, records=0, missing_date=0, missing_buyer=0,
                              months=Counter(), buyers={}, countries=Counter())
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            row = json.loads(line)
            identity = row["source"], row["id"]
            if identity in seen:
                raise ValueError("Duplicate source identity; publication stopped")
            seen.add(identity)
            if row["human_verified"] is not False:
                raise ValueError("Machine observations cannot claim human verification")
            rules.add(row["rule_hash"])
            group = groups[row["bucket"]]
            group["records"] += 1
            total += 1
            day = row["date"]
            if day:
                dates.append(day)
                group["months"][day[:7]] += 1
            else:
                group["missing_date"] += 1
            group["countries"][row["origin"] or "未知"] += 1
            key = entity_key(row["source"], row["buyer"])
            if key is None:
                group["missing_buyer"] += 1
                continue
            buyer = group["buyers"].setdefault(key, dict(
                key=hashlib.sha256("\0".join(key).encode()).hexdigest()[:24],
                name=row["buyer"].get("name_original") or "名称未提供",
                identity_basis=key[1], logistics_hint=False, records=0,
                first_date=None, last_date=None, months=Counter(), suppliers=set(), evidence=[],
            ))
            buyer["records"] += 1
            buyer["logistics_hint"] |= bool(row["buyer"].get("logistics_name_hint"))
            if day:
                buyer["first_date"] = min(buyer["first_date"] or day, day)
                buyer["last_date"] = max(buyer["last_date"] or day, day)
                buyer["months"][day[:7]] += 1
            supplier = entity_key(row["source"], row["supplier"])
            if supplier:
                buyer["suppliers"].add(supplier)
            description = row["description"]
            if len(description) > 2000:
                description = description[:1960] + "…（描述节选，完整原文见源记录）"
            evidence = dict(record_id=row["id"], source_index=row["source_index"], date=day,
                            supplier=row["supplier"].get("name_original") or "未提供",
                            product=row["product"], description=description,
                            hs_code=row["hs_code"], bill=row["bill"])
            buyer["evidence"] = sorted(
                [*buyer["evidence"], evidence],
                key=lambda item: (item["date"] or "", item["record_id"]), reverse=True,
            )[:3]
    if total == 0 or len(rules) != 1:
        raise ValueError("Empty source or mixed rule versions")
    cohorts = []
    for bucket, group in groups.items():
        buyers = list(group.pop("buyers").values())
        repeat = sum(len(buyer["months"]) >= 2 for buyer in buyers)
        for buyer in buyers:
            buyer["active_months"] = len(buyer["months"])
            buyer["months"] = [dict(month=k, records=v) for k, v in sorted(buyer["months"].items())]
            buyer["supplier_count"] = len(buyer.pop("suppliers"))
        ranked = sorted(buyers, key=lambda b: (b["last_date"] or "", b["records"], b["key"]), reverse=True)
        cohorts.append(dict(
            id=bucket, **group, buyer_count=len(buyers), repeat_buyers=repeat,
            buyers=ranked[:100], displayed_buyers=min(len(buyers), 100),
        ))
        cohorts[-1]["months"] = [dict(month=k, records=v) for k, v in sorted(group["months"].items())]
        cohorts[-1]["countries"] = [dict(country=k, records=v) for k, v in group["countries"].most_common(8)]
    return dict(
        schema_version="foreign-trade-snapshot.v1", source_id="foreign_trade_local",
        source_file=source_name, source_sha256=source_hash, rule_hash=rules.pop(),
        generated_at=datetime.now(UTC).isoformat(), records=total,
        period_start=min(dates) if dates else None, period_end=max(dates) if dates else None,
        cohorts=cohorts,
        limitations=[
            "仅覆盖本地已采集的美国海运 PP 关键词记录，不代表中国或全球市场全量。",
            "产品分类及采购方身份均为候选；收货方可能是货代，不等于已确认终端客户。",
            "记录数不等于独立提单数、订单数或贸易量；主分单未合并，不汇总重量、金额或市场份额。",
            "重复活跃采购方指同一候选身份出现在至少两个自然月；不能证明实际复购。",
            "买方优先按来源及平台 ID 分组，缺失时按规范化名称匹配，可能存在同名和别名。",
            "首尾月份和未采集月份可能不完整；缺失月份不补零，不计算增长率。",
            "每类仅展示最近有记录的前 100 个采购方及各自最近 3 条证据；搜索只作用于该列表。",
        ],
    )


def run(data_root: Path):
    source = data_root / "soho_pp_all_records.json"
    output = data_root / "data" / "foreign_trade"
    output.mkdir(parents=True, exist_ok=True)
    before = source.stat()
    source_hash = file_hash(source)
    rule_hash = subprocess.run(
        ["node", "-e", "process.stdout.write(require('./clean_records.cjs').ruleHash)"],
        cwd=CODE_ROOT, check=True, capture_output=True, text=True, timeout=30,
    ).stdout.strip()
    if not re.fullmatch(r"[a-f0-9]{64}", rule_hash):
        raise ValueError("Invalid rule hash")
    snapshot_id = hashlib.sha256(
        (source_hash + rule_hash + file_hash(Path(__file__)) + file_hash(CODE_ROOT / "stream.cjs")).encode()
    ).hexdigest()
    version = output / snapshot_id
    if version.exists():
        manifest = json.loads((version / "integrity.json").read_text(encoding="ascii"))
        for name in ("dashboard.json", "records.jsonl"):
            if file_hash(version / name) != manifest[name]:
                raise ValueError("Existing snapshot integrity mismatch")
        sys.path.insert(0, str(CODE_ROOT.parents[1] / "apps" / "api"))
        from app.schemas.foreign_trade import ForeignTradeSnapshot
        cached = ForeignTradeSnapshot.model_validate_json((version / "dashboard.json").read_bytes())
        if cached.snapshot_id != snapshot_id or cached.source_sha256 != source_hash or cached.rule_hash != rule_hash:
            raise ValueError("Existing snapshot version mismatch")
        if file_hash(source) != source_hash:
            raise ValueError("Source changed during verification; publication stopped")
        publish_pointer(output, snapshot_id, manifest["dashboard.json"])
        print(json.dumps(dict(records=cached.records, snapshot_id=snapshot_id, reused=True)))
        return
    # Atomic publication leaves the prior complete snapshot intact on any failure.
    with tempfile.TemporaryDirectory(prefix="build-", dir=output) as temporary:
        stage = Path(temporary)
        normalized = stage / "records.jsonl"
        with normalized.open("w", encoding="utf-8") as target:
            process = subprocess.Popen(["node", str(CODE_ROOT / "stream.cjs")],
                                       stdin=subprocess.PIPE, stdout=target, text=True, encoding="utf-8")
            try:
                for row in array_items(source):
                    process.stdin.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")
                process.stdin.close()
                if process.wait() != 0:
                    raise RuntimeError("Classification failed")
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
        snapshot = summarize(normalized, source_hash, source.name)
        after = source.stat()
        if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns) or file_hash(source) != source_hash:
            raise ValueError("Source changed during processing; publication stopped")
        if snapshot["rule_hash"] != rule_hash:
            raise ValueError("Rules changed during processing; publication stopped")
        snapshot["snapshot_id"] = snapshot_id
        sys.path.insert(0, str(CODE_ROOT.parents[1] / "apps" / "api"))
        from app.schemas.foreign_trade import ForeignTradeSnapshot
        ForeignTradeSnapshot.model_validate(snapshot)
        snapshot_path = stage / "dashboard.json"
        snapshot_path.write_text(json.dumps(snapshot, ensure_ascii=False, allow_nan=False), encoding="utf-8")
        manifest = {name: file_hash(stage / name) for name in ("dashboard.json", "records.jsonl")}
        (stage / "integrity.json").write_text(json.dumps(manifest), encoding="ascii")
        stage.rename(version)
        for name, digest in manifest.items():
            if file_hash(version / name) != digest:
                raise ValueError("Published snapshot integrity mismatch")
        publish_pointer(output, snapshot_id, manifest["dashboard.json"])
        print(json.dumps(dict(records=snapshot["records"], snapshot_id=snapshot["snapshot_id"],
                              output=str(version)), ensure_ascii=False))


def publish_pointer(output: Path, snapshot_id: str, digest: str):
    with tempfile.NamedTemporaryFile(mode="w", encoding="ascii", dir=output, prefix="current-", suffix=".tmp", delete=False) as stream:
        pointer = Path(stream.name)
        json.dump(dict(snapshot_id=snapshot_id, sha256=digest), stream)
    try:
        pointer.replace(output / "current")
    finally:
        pointer.unlink(missing_ok=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, required=True)
    run(parser.parse_args().data_root.resolve(strict=True))
