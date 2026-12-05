from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from listing_moderation.infrastructure.database.session import engine


def database_is_ready() -> bool:
    """Check schema and seed readiness without mutating application data."""

    try:
        with engine.connect() as connection:
            schema_ready = connection.execute(
                text(
                    "SELECT "
                    "to_regclass('public.sellers') IS NOT NULL "
                    "AND to_regclass('public.categories') IS NOT NULL "
                    "AND to_regclass('public.banned_keywords') IS NOT NULL "
                    "AND to_regclass('public.listings') IS NOT NULL "
                    "AND to_regclass('public.idempotency_keys') IS NOT NULL "
                    "AND to_regclass('public.duplicate_claims') IS NOT NULL "
                    "AND to_regclass('public.moderation_jobs') IS NOT NULL"
                )
            ).scalar_one()
            if not schema_ready:
                return False

            alembic_revision = connection.execute(
                text("SELECT version_num FROM alembic_version LIMIT 1")
            ).scalar_one_or_none()
            if alembic_revision != "0001_initial":
                return False

            seed_ready = connection.execute(
                text(
                    "SELECT "
                    "EXISTS (SELECT 1 FROM sellers) "
                    "AND EXISTS (SELECT 1 FROM categories) "
                    "AND EXISTS (SELECT 1 FROM banned_keywords)"
                )
            ).scalar_one()
            return bool(seed_ready)
    except SQLAlchemyError:
        return False

