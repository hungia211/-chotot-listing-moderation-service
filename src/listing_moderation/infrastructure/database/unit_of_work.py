from types import TracebackType

from sqlalchemy.orm import Session, sessionmaker

from listing_moderation.infrastructure.database.repositories import (
    SqlAlchemyDuplicateClaimRepository,
    SqlAlchemyIdempotencyRepository,
    SqlAlchemyListingRepository,
    SqlAlchemyModerationJobRepository,
    SqlAlchemyReferenceRepository,
)
from listing_moderation.config import get_settings
from listing_moderation.infrastructure.database.moderation import (
    SqlAlchemyModerationRepository,
)
from listing_moderation.infrastructure.database.session import SessionFactory


class SqlAlchemyListingUnitOfWork:
    def __init__(self, session_factory: sessionmaker[Session] = SessionFactory) -> None:
        self._session_factory = session_factory

    def __enter__(self) -> "SqlAlchemyListingUnitOfWork":
        self.session = self._session_factory()
        self.references = SqlAlchemyReferenceRepository(self.session)
        self.listings = SqlAlchemyListingRepository(self.session)
        self.idempotency = SqlAlchemyIdempotencyRepository(self.session)
        self.jobs = SqlAlchemyModerationJobRepository(self.session)
        self.duplicate_claims = SqlAlchemyDuplicateClaimRepository(self.session)
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        try:
            if self.session.in_transaction():
                self.session.rollback()
        finally:
            self.session.close()

    def commit(self) -> None:
        self.session.commit()

    def rollback(self) -> None:
        self.session.rollback()


class SqlAlchemyModerationUnitOfWork:
    def __init__(self, session_factory: sessionmaker[Session] = SessionFactory) -> None:
        self._session_factory = session_factory

    def __enter__(self) -> "SqlAlchemyModerationUnitOfWork":
        settings = get_settings()
        self.session = self._session_factory()
        self.moderation = SqlAlchemyModerationRepository(
            self.session,
            lease_seconds=settings.worker_lease_seconds,
            max_attempts=settings.worker_max_attempts,
        )
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        try:
            if self.session.in_transaction():
                self.session.rollback()
        finally:
            self.session.close()

    def commit(self) -> None:
        self.session.commit()

    def rollback(self) -> None:
        self.session.rollback()

