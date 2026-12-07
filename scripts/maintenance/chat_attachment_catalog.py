"""Explicit, bounded catalog backfill/cleanup. Dry-run unless --apply is supplied."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from hashlib import sha256
from pathlib import Path

API_ROOT = Path(__file__).resolve().parents[2] / "apps" / "api"
sys.path.insert(0, str(API_ROOT))

from app.application.conversation.chat_attachment_service import _validate_upload  # noqa: E402
from app.core.config import get_settings  # noqa: E402
from app.domain.context.attachment_analysis import AttachmentAnalysisManifestV1  # noqa: E402
from app.domain.context.attachment_retrieval_index import AttachmentRetrievalIndexV1  # noqa: E402
from app.domain.context.chat_attachment import (  # noqa: E402
    ChatAttachmentRecord,
    ChatAttachmentNotFound,
    ChatAttachmentRejected,
)
from app.domain.context.temporary_attachment_scope import owner_session_binding_hash  # noqa: E402
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory  # noqa: E402
from app.infrastructure.persistence.sqlite_chat_attachment_catalog import (  # noqa: E402
    SqliteChatAttachmentCatalog,
)
from app.infrastructure.storage.catalog_chat_attachment_store import (  # noqa: E402
    CatalogChatAttachmentStore,
)
from app.infrastructure.storage.chat_attachment_providers import DEFAULT_ROOT  # noqa: E402


def backfill(catalog, store, sessions, *, apply=False, limit=100, after=""):
    report = {
        "scanned": 0,
        "imported": 0,
        "eligible": 0,
        "existing": 0,
        "isolated": [],
        "stale_indexes": 0,
        "missing_derived": 0,
        "next_after": None,
    }
    refs = [ref for ref in store.blobs.refs() if ref > after]
    for ref in refs[:limit]:
        report["scanned"] += 1
        try:
            record = ChatAttachmentRecord(
                **json.loads(store.blobs.read(ref, "metadata.json"))
            )
            if (
                record.attachment_ref != ref
                or datetime.fromisoformat(record.created_at).tzinfo is None
            ):
                raise ValueError("invalid metadata identity/time")
            catalog.require_session(record.actor_id, record.session_id)
            existing = catalog.get(ref, record.actor_id)
            if existing and existing.state in {"staging", "delete_pending", "deleted"}:
                report["existing"] += 1
                continue
            raw = store.blobs.read(
                ref, f"original{Path(record.file_name).suffix.lower()}"
            )
            name, _, mime = _validate_upload(record.file_name, record.content_type, raw)
            if (
                name != record.file_name
                or mime != record.content_type
                or len(raw) != record.size_bytes
                or record.source_type
                != ("image" if mime.startswith("image/") else "document")
            ):
                raise ValueError("invalid metadata content")
            digest = sha256(raw).hexdigest()
            manifest = None
            missing_derived = False
            try:
                manifest = AttachmentAnalysisManifestV1.model_validate_json(
                    store.blobs.read(ref, "analysis_manifest.json")
                )
                if manifest.attachment_ref != ref:
                    raise ValueError("manifest identity conflict")
            except FileNotFoundError:
                missing_derived = True
            try:
                store.blobs.read(ref, "content.txt").decode("utf-8")
            except FileNotFoundError:
                missing_derived = True
            report["missing_derived"] += int(missing_derived)
            catalog.verify_legacy(record, digest)
            try:
                index = AttachmentRetrievalIndexV1.model_validate_json(
                    store.indexes.read(ref)
                )
                if (
                    manifest is None
                    or index.attachment_ref != ref
                    or index.manifest_hash != manifest.manifest_hash
                    or index.owner_session_binding_hash
                    != owner_session_binding_hash(
                        actor_id=record.actor_id, session_id=record.session_id
                    )
                ):
                    report["stale_indexes"] += 1
            except FileNotFoundError:
                pass
            except ValueError:
                report["stale_indexes"] += 1
            if existing and (
                existing.record.session_id != record.session_id
                or existing.content_sha256 != digest
            ):
                raise ValueError("catalog conflict")
            if apply:
                outcome = catalog.import_legacy(record, digest)
                report[outcome] += 1
            else:
                report["existing" if existing else "eligible"] += 1
        except (
            FileNotFoundError,
            ValueError,
            TypeError,
            ChatAttachmentNotFound,
            ChatAttachmentRejected,
        ) as exc:
            # No raw exception messages, paths, names or document contents in the report.
            report["isolated"].append(
                {"attachment_ref": ref, "reason": type(exc).__name__}
            )
    if len(refs) > limit:
        report["next_after"] = refs[limit - 1]
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("backfill", "cleanup"))
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--apply", action="store_true")
    parser.add_argument("--limit", type=int, default=100)
    parser.add_argument("--after", default="")
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    if not 1 <= args.limit <= 1000:
        parser.error("limit must be 1..1000")
    # An operator must use the configured V2 attachment root, never a guessed legacy tree.
    if args.root.absolute() != DEFAULT_ROOT.absolute():
        parser.error("root must match the V2 configured attachment root")
    settings = get_settings()
    if settings.persistence_backend != "sqlite":
        parser.error("SQLite persistence required")
    engine = make_engine(settings.database_url)
    init_db(engine)
    sessions = make_session_factory(engine)
    catalog = SqliteChatAttachmentCatalog(sessions)
    store = CatalogChatAttachmentStore(catalog, args.root)
    if args.operation == "backfill":
        report = backfill(
            catalog,
            store,
            sessions,
            apply=args.apply,
            limit=args.limit,
            after=args.after,
        )
    else:
        recovered = catalog.recover_staging(args.limit) if args.apply else 0
        candidates = catalog.pending(args.limit)
        complete = (
            sum(store.cleanup(e.record.attachment_ref) for e in candidates)
            if args.apply
            else 0
        )
        report = {
            "recovered_staging": recovered,
            "eligible": len(candidates),
            "cleaned": complete,
        }
    report.update(
        {"mode": "apply" if args.apply else "dry-run", "operation": args.operation}
    )
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(report, ensure_ascii=True))
    engine.dispose()
    return 2 if report.get("isolated") or report.get("next_after") else 0


if __name__ == "__main__":
    raise SystemExit(main())
