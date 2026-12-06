from collections.abc import Callable
from types import TracebackType
from typing import Protocol, Self
from uuid import UUID

from listing_moderation.domain.enums import ListingStatus
from listing_moderation.domain.listings import (
    IdempotencyRecord,
    ListingInput,
    ListingSnapshot,
)
from listing_moderation.domain.moderation import (
    JobLease,
    ModerationDecision,
    ModerationFacts,
)


class ReferenceRepository(Protocol):
    def seller_exists(self, seller_id: str) -> bool: ...

    def category_exists(self, category_id: str) -> bool: ...


class ListingRepository(Protocol):
    def add(self, listing_id: UUID, listing: ListingInput) -> None: ...

    def get(self, listing_id: UUID) -> ListingSnapshot | None: ...

    def get_for_update(self, listing_id: UUID) -> ListingSnapshot | None: ...

    def apply_human_decision(
        self,
        listing_id: UUID,
        *,
        approved: bool,
        reason: dict[str, object],
    ) -> ListingSnapshot: ...

    def list(
        self,
        *,
        seller_id: str | None,
        status: ListingStatus | None,
        limit: int,
    ) -> list[ListingSnapshot]: ...


class IdempotencyRepository(Protocol):
    def try_claim(
        self, *, key: str, request_fingerprint: bytes, listing_id: UUID
    ) -> bool: ...

    def get(self, key: str) -> IdempotencyRecord | None: ...


class ModerationJobRepository(Protocol):
    def add(self, listing_id: UUID) -> None: ...


class DuplicateClaimRepository(Protocol):
    def release_by_owner(self, listing_id: UUID) -> None: ...


class ListingUnitOfWork(Protocol):
    references: ReferenceRepository
    listings: ListingRepository
    idempotency: IdempotencyRepository
    jobs: ModerationJobRepository
    duplicate_claims: DuplicateClaimRepository

    def __enter__(self) -> Self: ...

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None: ...

    def commit(self) -> None: ...

    def rollback(self) -> None: ...


UnitOfWorkFactory = Callable[[], ListingUnitOfWork]


class ModerationRepository(Protocol):
    def claim_next(self, *, worker_id: str) -> JobLease | None: ...

    def load_locked_facts(self, lease: JobLease) -> ModerationFacts: ...

    def has_duplicate(self, facts: ModerationFacts) -> bool: ...

    def claim_duplicate(self, facts: ModerationFacts) -> bool: ...

    def apply_decision(
        self, facts: ModerationFacts, decision: ModerationDecision
    ) -> None: ...

    def complete_job(self, lease: JobLease) -> bool: ...

    def record_failure(self, lease: JobLease, error: str) -> bool: ...


class ModerationUnitOfWork(Protocol):
    moderation: ModerationRepository

    def __enter__(self) -> Self: ...

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None: ...

    def commit(self) -> None: ...

    def rollback(self) -> None: ...


ModerationUnitOfWorkFactory = Callable[[], ModerationUnitOfWork]

