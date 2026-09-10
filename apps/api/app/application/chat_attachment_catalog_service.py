"""Bounded personal catalog queries over existing session authorization."""

import base64
import json
import re
from hashlib import sha256

from app.domain.context.chat_attachment import ChatAttachmentNotFound, ChatAttachmentStore
from app.domain.context.chat_attachment_catalog import AttachmentCatalogRepository, CatalogEntry
from app.schemas.chat_attachment_catalog import CatalogItem, CatalogPage, CatalogQuery


def item_dto(entry: CatalogEntry) -> CatalogItem:
    r = entry.record
    return CatalogItem(
        attachment_ref=r.attachment_ref,
        file_name=r.file_name,
        content_type=r.content_type,
        source_type=r.source_type,
        size_bytes=r.size_bytes,
        created_at=r.created_at,
        source_session_id=r.session_id,
        source_session_title=entry.session_title or "未命名会话",
        status=entry.state,
    )


class ChatAttachmentCatalogService:
    def __init__(self, catalog: AttachmentCatalogRepository, store: ChatAttachmentStore) -> None:
        self.catalog, self.store = catalog, store

    def listing(self, actor_id: str, query: CatalogQuery) -> CatalogPage:
        filters = query.model_dump(exclude={"cursor", "limit"})
        binding = sha256(json.dumps([actor_id, filters], sort_keys=True).encode()).hexdigest()
        after = None
        if query.cursor:
            try:
                value = json.loads(base64.b64decode(query.cursor, altchars=b"-_", validate=True))
                stamp, ref, fingerprint = value
                if (
                    fingerprint != binding
                    or not isinstance(stamp, str)
                    or len(stamp) > 64
                    or not isinstance(ref, str)
                    or re.fullmatch(r"att_[0-9a-f]{32}", ref) is None
                ):
                    raise ValueError("invalid cursor")
                after = (stamp, ref)
            except (TypeError, ValueError) as exc:
                raise ValueError("invalid catalog cursor") from exc
        entries = self.catalog.list_entries(actor_id, **filters, after=after, limit=query.limit + 1)
        cursor = None
        if len(entries) > query.limit:
            r = entries[query.limit - 1].record
            cursor = base64.urlsafe_b64encode(
                json.dumps([r.created_at, r.attachment_ref, binding]).encode()
            ).decode()
        return CatalogPage(items=[item_dto(e) for e in entries[: query.limit]], next_cursor=cursor)

    def get(self, ref: str, actor_id: str) -> CatalogEntry:
        entry = self.catalog.get(ref, actor_id)
        if entry is None or entry.state not in {"ready", "unavailable"}:
            raise ChatAttachmentNotFound(ref)
        return entry

    def content(self, ref: str, actor_id: str, *, preview: bool = False):
        item = self.get(ref, actor_id)
        result = self.store.read_owned_original(
            ref, actor_id=actor_id, session_id=item.record.session_id
        )
        self.catalog.audit(
            actor_id, "ATTACHMENT_PREVIEW" if preview else "ATTACHMENT_DOWNLOAD", ref
        )
        return result

    def delete(self, ref: str, actor_id: str) -> bool:
        entry = self.catalog.get(ref, actor_id, live=False)
        if entry is None or entry.state == "staging":
            raise ChatAttachmentNotFound(ref)
        if entry.state == "deleted":
            return True
        self.store.delete_owned(ref, actor_id=actor_id, session_id=entry.record.session_id)
        result = self.catalog.get(ref, actor_id, live=False)
        return result is not None and result.state == "deleted"
