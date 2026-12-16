"""Knowledge-base registry (P2 dispatch item 2, minimal).

A KB binds a logical `kb_id` to a vector `collection_name` (mirrors V1's
KnowledgeRegistry intent). In-memory for P2 dev; a persistent registry lands
with real storage. Kept tiny on purpose — KB lifecycle is not where the risk
is; the D5 work is in table_facts/."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

ReleaseId = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=256),
]


def _now() -> datetime:
    return datetime.now(timezone.utc)


class KnowledgeBaseClassificationStatus(str, Enum):
    PENDING = "PENDING"
    CONFIRMED = "CONFIRMED"
    SPLIT_REQUIRED = "SPLIT_REQUIRED"
    EXCLUDED = "EXCLUDED"


class KnowledgeBase(BaseModel):
    # This is the existing mutable registry aggregate. Immutable release/version
    # DTOs live in the dedicated knowledge-base contract modules.
    model_config = ConfigDict(extra="forbid")

    kb_id: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=256)
    owner_actor_id: str | None = Field(default=None, max_length=256)
    owner_display_name: str | None = Field(default=None, max_length=256)
    collection_name: str = Field(min_length=1, max_length=128)
    created_at: datetime | None = None
    updated_at: datetime | None = None
    active_release_id: ReleaseId | None = None
    row_version: int = Field(default=0, ge=0)
    emergency_disabled: bool = False
    migration_state: Literal["legacy", "release_v1"] = "legacy"
    owner_department_id: str | None = Field(default=None, max_length=64)
    classification_status: KnowledgeBaseClassificationStatus = (
        KnowledgeBaseClassificationStatus.PENDING
    )
    governance_revision: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def _migration_state_matches_release_pointer(self) -> "KnowledgeBase":
        if self.migration_state == "legacy" and self.active_release_id is not None:
            raise ValueError("legacy knowledge base cannot have active_release_id")
        if self.migration_state == "release_v1" and self.active_release_id is None:
            raise ValueError("release_v1 knowledge base requires active_release_id")
        if (
            self.classification_status is KnowledgeBaseClassificationStatus.CONFIRMED
            and self.owner_department_id is None
        ):
            raise ValueError("confirmed_owner_department_required")
        return self


class DuplicateKnowledgeBase(ValueError):
    pass


class InMemoryKnowledgeRegistry:
    def __init__(self) -> None:
        self._kbs: dict[str, KnowledgeBase] = {}
        self._archived: dict[str, KnowledgeBase] = {}

    def create(
        self,
        kb_id: str,
        name: str,
        *,
        owner_actor_id: str | None = None,
        owner_display_name: str | None = None,
    ) -> KnowledgeBase:
        if kb_id in self._kbs or kb_id in self._archived:
            raise DuplicateKnowledgeBase(kb_id)
        now = _now()
        kb = KnowledgeBase(
            kb_id=kb_id,
            name=name,
            owner_actor_id=owner_actor_id,
            owner_display_name=owner_display_name,
            collection_name=f"kb_{kb_id}",
            created_at=now,
            updated_at=now,
        )
        self._kbs[kb_id] = kb
        return kb

    def get(self, kb_id: str) -> KnowledgeBase | None:
        return self._kbs.get(kb_id)

    def list(self) -> list[KnowledgeBase]:
        return list(self._kbs.values())

    def archived(self) -> list[tuple[KnowledgeBase, bool]]:
        return [(kb, False) for kb in self._archived.values()]

    def delete(self, kb_id: str) -> bool:
        kb = self._kbs.pop(kb_id, None)
        if kb is None:
            return False
        kb.updated_at = _now()
        kb.row_version += 1
        self._archived[kb_id] = kb
        return True

    def restore(self, kb_id: str, version: int) -> bool:
        kb = self._archived.get(kb_id)
        if not kb or kb.row_version != version:
            return False
        kb.updated_at = _now()
        kb.row_version += 1
        self._kbs[kb_id] = self._archived.pop(kb_id)
        return True
