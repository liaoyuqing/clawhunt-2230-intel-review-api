from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Integer, JSON, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from .clock import db_now


class Base(DeclarativeBase):
    pass


class OrgScopedMixin:
    """Columns every business table in this platform carries."""

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    org_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    site_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(), nullable=False, default=db_now)
    created_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(), nullable=False, default=db_now, onupdate=db_now)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(), nullable=True)


class IntelItem(OrgScopedMixin, Base):
    """An intel brief captured by the crawler and queued for human review."""

    __tablename__ = "intel_item"

    title: Mapped[str] = mapped_column(String(300), nullable=False)
    institution: Mapped[str | None] = mapped_column(String(200), nullable=True)
    published_on: Mapped[date | None] = mapped_column(Date(), nullable=True)
    source_url: Mapped[str] = mapped_column(String(1000), nullable=False)
    raw_text: Mapped[str] = mapped_column(Text(), nullable=False, default="")
    summary: Mapped[str] = mapped_column(Text(), nullable=False, default="")
    audience: Mapped[str | None] = mapped_column(String(200), nullable=True)
    key_conditions: Mapped[list] = mapped_column(JSON(), nullable=False, default=list)
    deadline: Mapped[date | None] = mapped_column(Date(), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending_review")
    summary_version: Mapped[int] = mapped_column(Integer(), nullable=False, default=1)

    # review lock: one row, three columns, 30 minute lease, database backed
    lock_holder_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    lock_holder_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    lock_acquired_at: Mapped[datetime | None] = mapped_column(DateTime(), nullable=True)
    lock_expires_at: Mapped[datetime | None] = mapped_column(DateTime(), nullable=True)

    # submit gate inputs
    link_check_status: Mapped[str | None] = mapped_column(String(16), nullable=True)
    link_checked_at: Mapped[datetime | None] = mapped_column(DateTime(), nullable=True)
    link_check_detail: Mapped[str | None] = mapped_column(String(300), nullable=True)
    needs_human_resolved_at: Mapped[datetime | None] = mapped_column(DateTime(), nullable=True)
    needs_human_resolved_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    needs_human_note: Mapped[str | None] = mapped_column(String(300), nullable=True)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(), nullable=True)
    rejected_at: Mapped[datetime | None] = mapped_column(DateTime(), nullable=True)
    reject_reason: Mapped[str | None] = mapped_column(String(300), nullable=True)


class IntelCheckItem(OrgScopedMixin, Base):
    """One field level assertion extracted by AI, tied to a summary version."""

    __tablename__ = "intel_check_item"

    item_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("intel_item.id", ondelete="CASCADE"), nullable=False, index=True
    )
    field: Mapped[str] = mapped_column(String(64), nullable=False)
    field_label: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    extracted_value: Mapped[str] = mapped_column(Text(), nullable=False, default="")
    source_sentence: Mapped[str] = mapped_column(Text(), nullable=False, default="")
    result: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    corrected_value: Mapped[str | None] = mapped_column(Text(), nullable=True)
    note: Mapped[str | None] = mapped_column(Text(), nullable=True)
    reviewed_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(), nullable=True)
    summary_version: Mapped[int] = mapped_column(Integer(), nullable=False, default=1)
    is_active: Mapped[bool] = mapped_column(Boolean(), nullable=False, default=True)
    superseded_at: Mapped[datetime | None] = mapped_column(DateTime(), nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer(), nullable=False, default=0)

    __table_args__ = (UniqueConstraint("item_id", "field", "summary_version", name="uq_check_item_version"),)


class IntelTag(OrgScopedMixin, Base):
    __tablename__ = "intel_tag"

    item_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("intel_item.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(32), nullable=False)
    source: Mapped[str] = mapped_column(String(16), nullable=False, default="ai")
    needs_human_resolved_at: Mapped[datetime | None] = mapped_column(DateTime(), nullable=True)
    needs_human_resolved_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    needs_human_note: Mapped[str | None] = mapped_column(String(300), nullable=True)

    __table_args__ = (UniqueConstraint("item_id", "name", name="uq_tag_item_name"),)


class IntelMatch(OrgScopedMixin, Base):
    __tablename__ = "intel_match"

    item_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("intel_item.id", ondelete="CASCADE"), nullable=False, index=True
    )
    member_id: Mapped[str] = mapped_column(String(64), nullable=False)
    member_name: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    score: Mapped[int] = mapped_column(Integer(), nullable=False, default=0)
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(), nullable=True)
    removed_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    remove_reason: Mapped[str | None] = mapped_column(String(300), nullable=True)
