from pathlib import Path

from sqlalchemy import func, inspect, select

from listing_moderation.infrastructure.database.models import (
    BannedKeyword,
    Category,
    Seller,
)
from listing_moderation.infrastructure.database.session import engine, session_scope
from listing_moderation.infrastructure.seed_loader import load_seed_data


APPLICATION_TABLES = {
    "sellers",
    "categories",
    "banned_keywords",
    "listings",
    "idempotency_keys",
    "duplicate_claims",
    "moderation_jobs",
}


def _seed_counts() -> tuple[int, int, int]:
    with session_scope() as session:
        return (
            session.scalar(select(func.count()).select_from(Seller)) or 0,
            session.scalar(select(func.count()).select_from(Category)) or 0,
            session.scalar(select(func.count()).select_from(BannedKeyword)) or 0,
        )


def test_initial_migration_creates_exactly_seven_application_tables() -> None:
    tables = set(inspect(engine).get_table_names())
    assert APPLICATION_TABLES <= tables
    assert tables - {"alembic_version"} == APPLICATION_TABLES


def test_database_uses_read_committed() -> None:
    with engine.connect() as connection:
        assert connection.get_isolation_level() == "READ COMMITTED"


def test_required_uniqueness_and_queue_indexes_exist() -> None:
    inspector = inspect(engine)
    idempotency_unique = {
        constraint["name"]
        for constraint in inspector.get_unique_constraints("idempotency_keys")
    }
    duplicate_unique = {
        constraint["name"]
        for constraint in inspector.get_unique_constraints("duplicate_claims")
    }
    job_unique = {
        constraint["name"]
        for constraint in inspector.get_unique_constraints("moderation_jobs")
    }
    job_indexes = {index["name"] for index in inspector.get_indexes("moderation_jobs")}

    assert "uq_idempotency_keys_listing_id" in idempotency_unique
    assert "uq_duplicate_claims_owner_listing_id" in duplicate_unique
    assert "uq_moderation_jobs_listing_id" in job_unique
    assert {
        "ix_moderation_jobs_available",
        "ix_moderation_jobs_expired_lease",
    } <= job_indexes


def test_seed_data_is_complete_and_idempotent() -> None:
    expected = (8, 5, 6)
    assert _seed_counts() == expected

    with session_scope() as session:
        load_seed_data(session, Path("seed"))
    with session_scope() as session:
        load_seed_data(session, Path("seed"))

    assert _seed_counts() == expected


def test_seed_boundary_records_are_preserved() -> None:
    with session_scope() as session:
        exact_threshold = session.get(Seller, "s-1006")
        unverified_trusted = session.get(Seller, "s-1005")

        assert exact_threshold is not None
        assert exact_threshold.trust_score == 80
        assert exact_threshold.verified is True
        assert unverified_trusted is not None
        assert unverified_trusted.trust_score == 88
        assert unverified_trusted.verified is False

