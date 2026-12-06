from uuid import UUID

from sqlalchemy import Select, delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from listing_moderation.domain.enums import ListingStatus
from listing_moderation.domain.listings import (
    IdempotencyRecord,
    ListingInput,
    ListingSnapshot,
)
from listing_moderation.infrastructure.database.models import (
    Category,
    DuplicateClaim,
    IdempotencyKey,
    Listing,
    ModerationJob,
    Seller,
)


def _to_snapshot(row: Listing) -> ListingSnapshot:
    reasons = tuple(dict(reason) for reason in (row.decision_reasons or []))
    return ListingSnapshot(
        id=str(row.id),
        seller_id=row.seller_id,
        title=row.title,
        description=row.description,
        price_vnd=row.price_vnd,
        category_id=row.category_id,
        status=ListingStatus(row.status),
        created_at=row.created_at,
        decided_at=row.decided_at,
        decision_outcome=row.decision_outcome,
        decision_reasons=reasons,
    )


class SqlAlchemyReferenceRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def seller_exists(self, seller_id: str) -> bool:
        return self._session.get(Seller, seller_id) is not None

    def category_exists(self, category_id: str) -> bool:
        return self._session.get(Category, category_id) is not None


class SqlAlchemyListingRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def add(self, listing_id: UUID, listing: ListingInput) -> None:
        self._session.add(
            Listing(
                id=listing_id,
                seller_id=listing.seller_id,
                title=listing.title,
                description=listing.description,
                price_vnd=listing.price_vnd,
                category_id=listing.category_id,
                status=ListingStatus.PENDING.value,
            )
        )
        # The listing row must exist before the immediate idempotency FK insert.
        self._session.flush()

    def get(self, listing_id: UUID) -> ListingSnapshot | None:
        row = self._session.get(Listing, listing_id)
        return _to_snapshot(row) if row is not None else None

    def get_for_update(self, listing_id: UUID) -> ListingSnapshot | None:
        row = self._session.scalar(
            select(Listing)
            .where(Listing.id == listing_id)
            .with_for_update()
        )
        return _to_snapshot(row) if row is not None else None

    def apply_human_decision(
        self,
        listing_id: UUID,
        *,
        approved: bool,
        reason: dict[str, object],
    ) -> ListingSnapshot:
        row = self._session.get(Listing, listing_id)
        if row is None:
            raise RuntimeError("locked listing disappeared")
        row.status = (
            ListingStatus.PUBLISHED.value
            if approved
            else ListingStatus.REJECTED.value
        )
        row.decision_outcome = "approved" if approved else "rejected"
        row.decision_reasons = [reason]
        row.decided_at = func.clock_timestamp()
        row.version += 1
        row.updated_at = func.clock_timestamp()
        self._session.flush()
        self._session.refresh(row)
        return _to_snapshot(row)

    def list(
        self,
        *,
        seller_id: str | None,
        status: ListingStatus | None,
        limit: int,
    ) -> list[ListingSnapshot]:
        statement: Select[tuple[Listing]] = select(Listing)
        if seller_id is not None:
            statement = statement.where(Listing.seller_id == seller_id)
        if status is not None:
            statement = statement.where(Listing.status == status.value)
        statement = statement.order_by(
            Listing.created_at.desc(), Listing.id.desc()
        ).limit(limit)
        return [_to_snapshot(row) for row in self._session.scalars(statement)]


class SqlAlchemyIdempotencyRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def try_claim(
        self, *, key: str, request_fingerprint: bytes, listing_id: UUID
    ) -> bool:
        statement = (
            insert(IdempotencyKey)
            .values(
                key=key,
                request_fingerprint=request_fingerprint,
                listing_id=listing_id,
            )
            .on_conflict_do_nothing(index_elements=[IdempotencyKey.key])
            .returning(IdempotencyKey.key)
        )
        return self._session.execute(statement).scalar_one_or_none() is not None

    def get(self, key: str) -> IdempotencyRecord | None:
        mapping = self._session.get(IdempotencyKey, key)
        if mapping is None:
            return None
        listing = self._session.get(Listing, mapping.listing_id)
        if listing is None:
            return None
        return IdempotencyRecord(
            request_fingerprint=mapping.request_fingerprint,
            listing_id=str(listing.id),
            status=ListingStatus(listing.status),
        )


class SqlAlchemyModerationJobRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def add(self, listing_id: UUID) -> None:
        self._session.add(ModerationJob(listing_id=listing_id))


class SqlAlchemyDuplicateClaimRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def release_by_owner(self, listing_id: UUID) -> None:
        self._session.execute(
            delete(DuplicateClaim).where(
                DuplicateClaim.owner_listing_id == listing_id
            )
        )

