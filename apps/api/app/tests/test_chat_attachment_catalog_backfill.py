import importlib.util
import json
from pathlib import Path

from app.application.conversation.chat_attachment_service import ChatAttachmentService
from app.infrastructure.storage.chat_attachment_store import FileChatAttachmentStore
from app.schemas.chat_attachment_catalog import CatalogQuery
from app.tests import test_chat_attachment_catalog_v1 as catalog_fixtures
from app.tests.test_chat_attachments_v1 import _FakeRouter

rig = catalog_fixtures.rig

script = Path(__file__).resolve().parents[4] / "scripts/maintenance/chat_attachment_catalog.py"
spec = importlib.util.spec_from_file_location("attachment_catalog_maintenance", script)
maintenance = importlib.util.module_from_spec(spec)
spec.loader.exec_module(maintenance)


def test_dry_run_apply_repeat_and_tombstone_never_resurrect(rig):
    legacy = FileChatAttachmentStore(rig.root)
    record = ChatAttachmentService(store=legacy, parser_router=_FakeRouter()).upload(
        actor_id="a",
        session_id="a1",
        file_name="制度截图.png",
        content_type="image/png",
        data=b"\x89PNG\r\n\x1a\nfixture",
    )
    report = maintenance.backfill(rig.catalog, legacy, rig.sessions)
    assert report["eligible"] == 1 and not rig.service.listing("a", CatalogQuery()).items
    assert maintenance.backfill(rig.catalog, legacy, rig.sessions, apply=True)["imported"] == 1
    assert maintenance.backfill(rig.catalog, legacy, rig.sessions, apply=True)["existing"] == 1
    rig.catalog.revoke(record.attachment_ref, "a")
    assert maintenance.backfill(rig.catalog, legacy, rig.sessions, apply=True)["existing"] == 1
    assert not rig.service.listing("a", CatalogQuery()).items
    assert (rig.root / record.attachment_ref / "original.png").exists()


def test_bad_metadata_is_isolated_without_moving_files(rig):
    ref = "att_" + "e" * 32
    rig.store.blobs.create(ref)
    rig.store.blobs.write(ref, "metadata.json", json.dumps({"file_name": "secret"}).encode())
    result = maintenance.backfill(rig.catalog, rig.store, rig.sessions, apply=True)
    assert result["isolated"] == [{"attachment_ref": ref, "reason": "TypeError"}]
    assert (rig.root / ref / "metadata.json").exists()
    assert "secret" not in json.dumps(result)


def test_early_attachments_without_manifest_remain_downloadable(rig):
    legacy = FileChatAttachmentStore(rig.root)
    record = ChatAttachmentService(store=legacy, parser_router=_FakeRouter()).upload(
        actor_id="a",
        session_id="a1",
        file_name="制度截图.png",
        content_type="image/png",
        data=b"\x89PNG\r\n\x1a\nfixture",
    )
    (rig.root / record.attachment_ref / "analysis_manifest.json").unlink()
    result = maintenance.backfill(rig.catalog, legacy, rig.sessions, apply=True)
    assert result["missing_derived"] == 1 and result["imported"] == 1 and not result["isolated"]
    assert rig.service.content(record.attachment_ref, "a")[1] == b"\x89PNG\r\n\x1a\nfixture"
