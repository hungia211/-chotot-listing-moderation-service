"""Create the initial seven-table schema.

Revision ID: 0001_initial
Revises: None
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "0001_initial"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "sellers",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("trust_score", sa.SmallInteger(), nullable=False),
        sa.Column("verified", sa.Boolean(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column(
            "loaded_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "trust_score BETWEEN 0 AND 100", name="ck_sellers_trust_score_range"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_sellers"),
    )

    op.create_table(
        "categories",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("median_price_vnd", sa.BigInteger(), nullable=False),
        sa.Column(
            "loaded_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "median_price_vnd > 0", name="ck_categories_positive_median_price"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_categories"),
    )

    op.create_table(
        "banned_keywords",
        sa.Column("term", sa.Text(), nullable=False),
        sa.Column(
            "loaded_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "char_length(term) > 0", name="ck_banned_keywords_nonempty_term"
        ),
        sa.PrimaryKeyConstraint("term", name="pk_banned_keywords"),
    )

    op.create_table(
        "listings",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("seller_id", sa.Text(), nullable=False),
        sa.Column("category_id", sa.Text(), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("description", sa.String(length=5000), nullable=False),
        sa.Column("price_vnd", sa.BigInteger(), nullable=False),
        sa.Column(
            "status",
            sa.String(length=32),
            server_default="pending",
            nullable=False,
        ),
        sa.Column("decision_outcome", sa.String(length=16), nullable=True),
        sa.Column("decision_reasons", postgresql.JSONB(), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("version", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "char_length(title) BETWEEN 1 AND 200",
            name="ck_listings_title_length",
        ),
        sa.CheckConstraint(
            "price_vnd >= 0", name="ck_listings_nonnegative_price"
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'auto_approved', 'auto_rejected', "
            "'needs_human', 'published', 'rejected', 'expired')",
            name="ck_listings_valid_status",
        ),
        sa.CheckConstraint(
            "decision_outcome IS NULL OR decision_outcome IN "
            "('approved', 'rejected', 'escalated')",
            name="ck_listings_valid_decision_outcome",
        ),
        sa.CheckConstraint(
            "decision_reasons IS NULL OR "
            "jsonb_typeof(decision_reasons) = 'array'",
            name="ck_listings_decision_reasons_array",
        ),
        sa.CheckConstraint(
            "((status = 'pending' AND decision_outcome IS NULL "
            "AND decision_reasons IS NULL AND decided_at IS NULL) OR "
            "(status <> 'pending' AND decision_outcome IS NOT NULL "
            "AND decision_reasons IS NOT NULL AND decided_at IS NOT NULL))",
            name="ck_listings_decision_presence_matches_status",
        ),
        sa.CheckConstraint(
            "(status = 'pending') OR "
            "(status IN ('auto_rejected', 'rejected') "
            "AND decision_outcome = 'rejected') OR "
            "(status = 'needs_human' AND decision_outcome = 'escalated') OR "
            "(status IN ('auto_approved', 'published', 'expired') "
            "AND decision_outcome = 'approved')",
            name="ck_listings_outcome_matches_status",
        ),
        sa.CheckConstraint("version >= 0", name="ck_listings_nonnegative_version"),
        sa.ForeignKeyConstraint(
            ["category_id"], ["categories.id"], name="fk_listings_category_id_categories"
        ),
        sa.ForeignKeyConstraint(
            ["seller_id"], ["sellers.id"], name="fk_listings_seller_id_sellers"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_listings"),
    )
    op.execute(
        "CREATE INDEX ix_listings_created_at_id "
        "ON listings (created_at DESC, id DESC)"
    )
    op.execute(
        "CREATE INDEX ix_listings_seller_created_at_id "
        "ON listings (seller_id, created_at DESC, id DESC)"
    )
    op.execute(
        "CREATE INDEX ix_listings_status_created_at_id "
        "ON listings (status, created_at DESC, id DESC)"
    )

    op.create_table(
        "idempotency_keys",
        sa.Column("key", sa.String(length=255), nullable=False),
        sa.Column("request_fingerprint", sa.LargeBinary(), nullable=False),
        sa.Column("listing_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "char_length(key) BETWEEN 1 AND 255",
            name="ck_idempotency_keys_key_length",
        ),
        sa.CheckConstraint(
            "octet_length(request_fingerprint) = 32",
            name="ck_idempotency_keys_fingerprint_length",
        ),
        sa.ForeignKeyConstraint(
            ["listing_id"],
            ["listings.id"],
            name="fk_idempotency_keys_listing_id_listings",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("key", name="pk_idempotency_keys"),
        sa.UniqueConstraint("listing_id", name="uq_idempotency_keys_listing_id"),
    )

    op.create_table(
        "duplicate_claims",
        sa.Column("fingerprint", sa.LargeBinary(), nullable=False),
        sa.Column("owner_listing_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("seller_id", sa.Text(), nullable=False),
        sa.Column("category_id", sa.Text(), nullable=False),
        sa.Column("price_vnd", sa.BigInteger(), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("description", sa.String(length=5000), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "octet_length(fingerprint) = 32",
            name="ck_duplicate_claims_fingerprint_length",
        ),
        sa.CheckConstraint(
            "price_vnd >= 0", name="ck_duplicate_claims_nonnegative_price"
        ),
        sa.CheckConstraint(
            "char_length(title) BETWEEN 1 AND 200",
            name="ck_duplicate_claims_title_length",
        ),
        sa.ForeignKeyConstraint(
            ["category_id"],
            ["categories.id"],
            name="fk_duplicate_claims_category_id_categories",
        ),
        sa.ForeignKeyConstraint(
            ["owner_listing_id"],
            ["listings.id"],
            name="fk_duplicate_claims_owner_listing_id_listings",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["seller_id"],
            ["sellers.id"],
            name="fk_duplicate_claims_seller_id_sellers",
        ),
        sa.PrimaryKeyConstraint("fingerprint", name="pk_duplicate_claims"),
        sa.UniqueConstraint(
            "owner_listing_id", name="uq_duplicate_claims_owner_listing_id"
        ),
    )

    op.create_table(
        "moderation_jobs",
        sa.Column("id", sa.BigInteger(), sa.Identity(), nullable=False),
        sa.Column("listing_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "state",
            sa.String(length=16),
            server_default="queued",
            nullable=False,
        ),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column(
            "available_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("lease_token", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("lease_owner", sa.Text(), nullable=True),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "state IN ('queued', 'leased', 'retry', 'completed', 'failed')",
            name="ck_moderation_jobs_valid_state",
        ),
        sa.CheckConstraint(
            "attempts >= 0", name="ck_moderation_jobs_nonnegative_attempts"
        ),
        sa.CheckConstraint(
            "((state = 'leased' AND lease_token IS NOT NULL "
            "AND lease_owner IS NOT NULL AND lease_expires_at IS NOT NULL) OR "
            "(state <> 'leased' AND lease_token IS NULL "
            "AND lease_owner IS NULL AND lease_expires_at IS NULL))",
            name="ck_moderation_jobs_lease_matches_state",
        ),
        sa.CheckConstraint(
            "((state = 'completed' AND completed_at IS NOT NULL) OR "
            "(state <> 'completed' AND completed_at IS NULL))",
            name="ck_moderation_jobs_completion_matches_state",
        ),
        sa.ForeignKeyConstraint(
            ["listing_id"],
            ["listings.id"],
            name="fk_moderation_jobs_listing_id_listings",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_moderation_jobs"),
        sa.UniqueConstraint("listing_id", name="uq_moderation_jobs_listing_id"),
    )
    op.create_index(
        "ix_moderation_jobs_available",
        "moderation_jobs",
        ["available_at", "id"],
        postgresql_where=sa.text("state IN ('queued', 'retry')"),
    )
    op.create_index(
        "ix_moderation_jobs_expired_lease",
        "moderation_jobs",
        ["lease_expires_at", "id"],
        postgresql_where=sa.text("state = 'leased'"),
    )


def downgrade() -> None:
    op.drop_index("ix_moderation_jobs_expired_lease", table_name="moderation_jobs")
    op.drop_index("ix_moderation_jobs_available", table_name="moderation_jobs")
    op.drop_table("moderation_jobs")
    op.drop_table("duplicate_claims")
    op.drop_table("idempotency_keys")
    op.drop_index("ix_listings_status_created_at_id", table_name="listings")
    op.drop_index("ix_listings_seller_created_at_id", table_name="listings")
    op.drop_index("ix_listings_created_at_id", table_name="listings")
    op.drop_table("listings")
    op.drop_table("banned_keywords")
    op.drop_table("categories")
    op.drop_table("sellers")

