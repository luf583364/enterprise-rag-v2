"""Managed Skills control-plane rows, registered by the app-state migration."""

from typing import Any

from sqlalchemy import (
    JSON,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    LargeBinary,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.persistence.db import Base


class ManagedSkillRow(Base):
    __tablename__ = "managed_skills"
    skill_id: Mapped[str] = mapped_column(String(256), primary_key=True)
    revision: Mapped[int] = mapped_column(Integer)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON)


class ManagedSkillVersionRow(Base):
    __tablename__ = "managed_skill_versions"
    skill_id: Mapped[str] = mapped_column(ForeignKey("managed_skills.skill_id"), primary_key=True)
    version_revision: Mapped[int] = mapped_column(Integer, primary_key=True)
    content_hash: Mapped[str] = mapped_column(String(64))
    state_revision: Mapped[int] = mapped_column(Integer)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON)
    state_payload: Mapped[dict[str, Any]] = mapped_column(JSON)


class ManagedSkillPackageFileRow(Base):
    __tablename__ = "managed_skill_package_files"
    __table_args__ = (
        ForeignKeyConstraint(
            ["skill_id", "version_revision"],
            ["managed_skill_versions.skill_id", "managed_skill_versions.version_revision"],
        ),
    )
    skill_id: Mapped[str] = mapped_column(String(256), primary_key=True)
    version_revision: Mapped[int] = mapped_column(Integer, primary_key=True)
    path: Mapped[str] = mapped_column(String(512), primary_key=True)
    content: Mapped[bytes] = mapped_column(LargeBinary)


class ManagedSkillGrantRow(Base):
    __tablename__ = "managed_skill_grants"
    skill_id: Mapped[str] = mapped_column(ForeignKey("managed_skills.skill_id"), primary_key=True)
    grant_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON)


class ManagedSkillRunRow(Base):
    __tablename__ = "managed_skill_runs"
    __table_args__ = (
        UniqueConstraint(
            "actor_id",
            "workspace_id",
            "session_id",
            "idempotency_key",
            name="uq_managed_skill_run_request",
        ),
        ForeignKeyConstraint(
            ["skill_id", "version_revision"],
            ["managed_skill_versions.skill_id", "managed_skill_versions.version_revision"],
        ),
    )
    run_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    skill_id: Mapped[str] = mapped_column(String(256), index=True)
    version_revision: Mapped[int] = mapped_column(Integer)
    actor_id: Mapped[str] = mapped_column(String(256), index=True)
    workspace_id: Mapped[str] = mapped_column(String(256))
    session_id: Mapped[str] = mapped_column(String(128))
    idempotency_key: Mapped[str] = mapped_column(String(128))
    revision: Mapped[int] = mapped_column(Integer)
    updated_at: Mapped[str] = mapped_column(String(64), index=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON)
