from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    LargeBinary,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from listing_moderation.domain.enums import JobState, ListingStatus
from listing_moderation.infrastructure.database.base import Base


class Seller(Base):
    __tablename__ = "sellers"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    trust_score: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    verified: Mapped[bool] = mapped_column(Boolean, nullable=False)
    note: Mapped[str | None] = mapped_column(Text)
    loaded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        CheckConstraint(
            "trust_score BETWEEN 0 AND 100", name="trust_score_range"
        ),
    )


class Category(Base):
    __tablename__ = "categories"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    median_price_vnd: Mapped[int] = mapped_column(BigInteger, nullable=False)
    loaded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        CheckConstraint("median_price_vnd > 0", name="positive_median_price"),
    )


class BannedKeyword(Base):
    __tablename__ = "banned_keywords"

    term: Mapped[str] = mapped_column(Text, primary_key=True)
    loaded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        CheckConstraint("char_length(term) > 0", name="nonempty_term"),
    )


class Listing(Base):
    __tablename__ = "listings"

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, default=uuid4
    )
    seller_id: Mapped[str] = mapped_column(
        Text, ForeignKey("sellers.id"), nullable=False
    )
    category_id: Mapped[str] = mapped_column(
        Text, ForeignKey("categories.id"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(String(5000), nullable=False)
    price_vnd: Mapped[int] = mapped_column(BigInteger, nullable=False)
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default=ListingStatus.PENDING.value
    )
    decision_outcome: Mapped[str | None] = mapped_column(String(16))
    decision_reasons: Mapped[list[dict[str, object]] | None] = mapped_column(JSONB)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    version: Mapped[int] = mapped_column(
        BigInteger, nullable=False, server_default=text("0")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    __table_args__ = (
        CheckConstraint(
            "char_length(title) BETWEEN 1 AND 200", name="title_length"
        ),
        CheckConstraint("price_vnd >= 0", name="nonnegative_price"),
        CheckConstraint(
            "status IN ('pending', 'auto_approved', 'auto_rejected', "
            "'needs_human', 'published', 'rejected', 'expired')",
            name="valid_status",
        ),
        CheckConstraint(
            "decision_outcome IS NULL OR decision_outcome IN "
            "('approved', 'rejected', 'escalated')",
            name="valid_decision_outcome",
        ),
        CheckConstraint(
            "decision_reasons IS NULL OR "
            "jsonb_typeof(decision_reasons) = 'array'",
            name="decision_reasons_array",
        ),
        CheckConstraint(
            "((status = 'pending' AND decision_outcome IS NULL "
            "AND decision_reasons IS NULL AND decided_at IS NULL) OR "
            "(status <> 'pending' AND decision_outcome IS NOT NULL "
            "AND decision_reasons IS NOT NULL AND decided_at IS NOT NULL))",
            name="decision_presence_matches_status",
        ),
        CheckConstraint(
            "(status = 'pending') OR "
            "(status IN ('auto_rejected', 'rejected') "
            "AND decision_outcome = 'rejected') OR "
            "(status = 'needs_human' AND decision_outcome = 'escalated') OR "
            "(status IN ('auto_approved', 'published', 'expired') "
            "AND decision_outcome = 'approved')",
            name="outcome_matches_status",
        ),
        CheckConstraint("version >= 0", name="nonnegative_version"),
        Index("ix_listings_created_at_id", created_at.desc(), id.desc()),
        Index(
            "ix_listings_seller_created_at_id",
            seller_id,
            created_at.desc(),
            id.desc(),
        ),
        Index(
            "ix_listings_status_created_at_id",
            status,
            created_at.desc(),
            id.desc(),
        ),
    )


class IdempotencyKey(Base):
    __tablename__ = "idempotency_keys"

    key: Mapped[str] = mapped_column(String(255), primary_key=True)
    request_fingerprint: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    listing_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("listings.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        CheckConstraint("char_length(key) BETWEEN 1 AND 255", name="key_length"),
        CheckConstraint(
            "octet_length(request_fingerprint) = 32", name="fingerprint_length"
        ),
    )


class DuplicateClaim(Base):
    __tablename__ = "duplicate_claims"

    fingerprint: Mapped[bytes] = mapped_column(LargeBinary, primary_key=True)
    owner_listing_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("listings.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    seller_id: Mapped[str] = mapped_column(
        Text, ForeignKey("sellers.id"), nullable=False
    )
    category_id: Mapped[str] = mapped_column(
        Text, ForeignKey("categories.id"), nullable=False
    )
    price_vnd: Mapped[int] = mapped_column(BigInteger, nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(String(5000), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        CheckConstraint(
            "octet_length(fingerprint) = 32", name="fingerprint_length"
        ),
        CheckConstraint("price_vnd >= 0", name="nonnegative_price"),
        CheckConstraint(
            "char_length(title) BETWEEN 1 AND 200", name="title_length"
        ),
    )


class ModerationJob(Base):
    __tablename__ = "moderation_jobs"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    listing_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("listings.id", ondelete="CASCADE"),
        nullable=False,
    )
    state: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default=JobState.QUEUED.value
    )
    attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    available_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    lease_token: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True))
    lease_owner: Mapped[str | None] = mapped_column(Text)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    __table_args__ = (
        CheckConstraint(
            "state IN ('queued', 'leased', 'retry', 'completed', 'failed')",
            name="valid_state",
        ),
        CheckConstraint("attempts >= 0", name="nonnegative_attempts"),
        CheckConstraint(
            "((state = 'leased' AND lease_token IS NOT NULL "
            "AND lease_owner IS NOT NULL AND lease_expires_at IS NOT NULL) OR "
            "(state <> 'leased' AND lease_token IS NULL "
            "AND lease_owner IS NULL AND lease_expires_at IS NULL))",
            name="lease_matches_state",
        ),
        CheckConstraint(
            "((state = 'completed' AND completed_at IS NOT NULL) OR "
            "(state <> 'completed' AND completed_at IS NULL))",
            name="completion_matches_state",
        ),
        Index(
            "ix_moderation_jobs_available",
            available_at,
            id,
            postgresql_where=state.in_([JobState.QUEUED.value, JobState.RETRY.value]),
        ),
        Index(
            "ix_moderation_jobs_expired_lease",
            lease_expires_at,
            id,
            postgresql_where=state == JobState.LEASED.value,
        ),
        UniqueConstraint("listing_id", name="uq_moderation_jobs_listing_id"),
    )

