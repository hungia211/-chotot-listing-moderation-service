from uuid import UUID, uuid4

from listing_moderation.application.ports import UnitOfWorkFactory
from listing_moderation.domain.enums import ListingStatus
from listing_moderation.domain.errors import (
    HumanDecisionConflictError,
    IdempotencyConflictError,
    ListingNotFoundError,
    UnknownReferenceError,
)
from listing_moderation.domain.listings import (
    ListingInput,
    ListingSnapshot,
    SubmissionResult,
    canonical_request_fingerprint,
)


class ListingService:
    def __init__(self, unit_of_work_factory: UnitOfWorkFactory) -> None:
        self._unit_of_work_factory = unit_of_work_factory

    def submit(
        self, listing: ListingInput, idempotency_key: str | None
    ) -> SubmissionResult:
        request_fingerprint = canonical_request_fingerprint(listing)
        listing_id = uuid4()
        claim_lost = False

        with self._unit_of_work_factory() as unit_of_work:
            if not unit_of_work.references.seller_exists(listing.seller_id):
                raise UnknownReferenceError("seller", listing.seller_id)
            if not unit_of_work.references.category_exists(listing.category_id):
                raise UnknownReferenceError("category", listing.category_id)

            unit_of_work.listings.add(listing_id, listing)

            if idempotency_key is not None:
                claim_lost = not unit_of_work.idempotency.try_claim(
                    key=idempotency_key,
                    request_fingerprint=request_fingerprint,
                    listing_id=listing_id,
                )

            if claim_lost:
                unit_of_work.rollback()
            else:
                unit_of_work.jobs.add(listing_id)
                unit_of_work.commit()

        if claim_lost:
            return self._resolve_replay(idempotency_key, request_fingerprint)

        return SubmissionResult(
            listing_id=str(listing_id),
            status=ListingStatus.PENDING,
            created=True,
        )

    def _resolve_replay(
        self, idempotency_key: str | None, request_fingerprint: bytes
    ) -> SubmissionResult:
        if idempotency_key is None:
            raise RuntimeError("idempotency replay requires a key")

        with self._unit_of_work_factory() as unit_of_work:
            record = unit_of_work.idempotency.get(idempotency_key)

        if record is None:
            raise RuntimeError("committed idempotency claim disappeared")
        if record.request_fingerprint != request_fingerprint:
            raise IdempotencyConflictError(idempotency_key)

        return SubmissionResult(
            listing_id=record.listing_id,
            status=record.status,
            created=False,
        )

    def get(self, listing_id: str) -> ListingSnapshot:
        try:
            parsed_id = UUID(listing_id)
        except ValueError as error:
            raise ListingNotFoundError(listing_id) from error

        with self._unit_of_work_factory() as unit_of_work:
            listing = unit_of_work.listings.get(parsed_id)

        if listing is None:
            raise ListingNotFoundError(listing_id)
        return listing

    def decide_human(
        self,
        listing_id: str,
        *,
        decision: str,
        moderator_id: str,
        note: str | None,
    ) -> ListingSnapshot:
        try:
            parsed_id = UUID(listing_id)
        except ValueError as error:
            raise ListingNotFoundError(listing_id) from error

        approved = decision == "approve"
        detail: dict[str, object] = {"moderator_id": moderator_id}
        if note is not None:
            detail["note"] = note
        reason: dict[str, object] = {
            "rule_id": "HUMAN",
            "message": (
                "Human moderator approved the listing."
                if approved
                else "Human moderator rejected the listing."
            ),
            "detail": detail,
        }

        with self._unit_of_work_factory() as unit_of_work:
            listing = unit_of_work.listings.get_for_update(parsed_id)
            if listing is None:
                raise ListingNotFoundError(listing_id)
            if listing.status != ListingStatus.NEEDS_HUMAN:
                raise HumanDecisionConflictError(
                    "listing is not awaiting human review"
                )
            resolved = unit_of_work.listings.apply_human_decision(
                parsed_id,
                approved=approved,
                reason=reason,
            )
            if not approved:
                unit_of_work.duplicate_claims.release_by_owner(parsed_id)
            unit_of_work.commit()
            return resolved

    def list(
        self,
        *,
        seller_id: str | None,
        status: ListingStatus | None,
        limit: int,
    ) -> list[ListingSnapshot]:
        with self._unit_of_work_factory() as unit_of_work:
            return unit_of_work.listings.list(
                seller_id=seller_id,
                status=status,
                limit=limit,
            )

