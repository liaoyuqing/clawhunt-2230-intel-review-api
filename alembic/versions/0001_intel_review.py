"""intel review tables

Revision ID: 0001_intel_review
Revises:
Create Date: 2026-12-04
"""
import sqlalchemy as sa
from alembic import op

revision = "0001_intel_review"
down_revision = None
branch_labels = None
depends_on = None


def _org_columns() -> list[sa.Column]:
    return [
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("org_id", sa.Uuid(), nullable=False, index=True),
        sa.Column("site_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("created_by", sa.String(length=64), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(), nullable=True),
    ]


def upgrade() -> None:
    op.create_table(
        "intel_item",
        *_org_columns(),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("institution", sa.String(length=200), nullable=True),
        sa.Column("published_on", sa.Date(), nullable=True),
        sa.Column("source_url", sa.String(length=1000), nullable=False),
        sa.Column("raw_text", sa.Text(), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("audience", sa.String(length=200), nullable=True),
        sa.Column("key_conditions", sa.JSON(), nullable=False),
        sa.Column("deadline", sa.Date(), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="pending_review"),
        sa.Column("summary_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("lock_holder_id", sa.String(length=64), nullable=True),
        sa.Column("lock_holder_name", sa.String(length=128), nullable=True),
        sa.Column("lock_acquired_at", sa.DateTime(), nullable=True),
        sa.Column("lock_expires_at", sa.DateTime(), nullable=True),
        sa.Column("link_check_status", sa.String(length=16), nullable=True),
        sa.Column("link_checked_at", sa.DateTime(), nullable=True),
        sa.Column("link_check_detail", sa.String(length=300), nullable=True),
        sa.Column("needs_human_resolved_at", sa.DateTime(), nullable=True),
        sa.Column("needs_human_resolved_by", sa.String(length=64), nullable=True),
        sa.Column("needs_human_note", sa.String(length=300), nullable=True),
        sa.Column("submitted_at", sa.DateTime(), nullable=True),
        sa.Column("rejected_at", sa.DateTime(), nullable=True),
        sa.Column("reject_reason", sa.String(length=300), nullable=True),
    )

    op.create_table(
        "intel_check_item",
        *_org_columns(),
        sa.Column("item_id", sa.Uuid(), sa.ForeignKey("intel_item.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("field", sa.String(length=64), nullable=False),
        sa.Column("field_label", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("extracted_value", sa.Text(), nullable=False),
        sa.Column("source_sentence", sa.Text(), nullable=False),
        sa.Column("result", sa.String(length=16), nullable=False, server_default="pending"),
        sa.Column("corrected_value", sa.Text(), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("reviewed_by", sa.String(length=64), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(), nullable=True),
        sa.Column("summary_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("superseded_at", sa.DateTime(), nullable=True),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.UniqueConstraint("item_id", "field", "summary_version", name="uq_check_item_version"),
    )

    op.create_table(
        "intel_tag",
        *_org_columns(),
        sa.Column("item_id", sa.Uuid(), sa.ForeignKey("intel_item.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("name", sa.String(length=32), nullable=False),
        sa.Column("source", sa.String(length=16), nullable=False, server_default="ai"),
        sa.Column("needs_human_resolved_at", sa.DateTime(), nullable=True),
        sa.Column("needs_human_resolved_by", sa.String(length=64), nullable=True),
        sa.Column("needs_human_note", sa.String(length=300), nullable=True),
        sa.UniqueConstraint("item_id", "name", name="uq_tag_item_name"),
    )

    op.create_table(
        "intel_match",
        *_org_columns(),
        sa.Column("item_id", sa.Uuid(), sa.ForeignKey("intel_item.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("member_id", sa.String(length=64), nullable=False),
        sa.Column("member_name", sa.String(length=128), nullable=False, server_default=""),
        sa.Column("score", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("removed_at", sa.DateTime(), nullable=True),
        sa.Column("removed_by", sa.String(length=64), nullable=True),
        sa.Column("remove_reason", sa.String(length=300), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("intel_match")
    op.drop_table("intel_tag")
    op.drop_table("intel_check_item")
    op.drop_table("intel_item")
