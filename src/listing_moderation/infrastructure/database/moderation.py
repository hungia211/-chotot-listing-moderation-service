from datetime import timedelta
from uuid import uuid4

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from listing_moderation.domain.enums import JobState, ListingStatus
from listing_moderation.domain.errors import (
    DuplicateClaimRaceError,
    DuplicateFingerprintCollisionError,
    StaleWorkerError,
)
from listing_moderation.domain.listings import ListingInput
from listing_moderation.domain.moderation import (
    JobLease,
    ModerationDecision,
    ModerationFacts,
    duplicate_fingerprint,
)
from listing_moderation.infrastructure.database.models import (
    BannedKeyword,
    Category,
    DuplicateClaim,
    Listing,
    ModerationJob,
    Seller,
)


ACTIVE_DUPLICATE_STATUSES = (
    ListingStatus.NEEDS_HUMAN.value,
    ListingStatus.AUTO_APPROVED.value,
    ListingStatus.PUBLISHED.value,
)


class SqlAlchemyModerationRepository:
    def __init__(
        self,
        session: Session,
        *,
        lease_seconds: int,
        max_attempts: int,
    ) -> None:
        self._session = session
        self._lease_seconds = lease_seconds
        self._max_attempts = max_attempts

    def claim_next(self, *, worker_id: str) -> JobLease | None:
        while True:
            expired = self._session.scalar(
                select(ModerationJob)
                .where(
                    ModerationJob.state == JobState.LEASED.value,
                    ModerationJob.lease_expires_at <= func.clock_timestamp(),
                )
                .order_by(ModerationJob.lease_expires_at, ModerationJob.id)
                .with_for_update(skip_locked=True)
                .limit(1)
            )
            if expired is not None:
                if expired.attempts >= self._max_attempts:
                    self._mark_exhausted(expired, "lease expired at maximum attempts")
                    self._session.flush()
                    continue
                return self._lease(expired, worker_id)

            exhausted = self._session.scalar(
                select(ModerationJob)
                .where(
                    ModerationJob.state.in_(
                        [JobState.QUEUED.value, JobState.RETRY.value]
                    ),
                    ModerationJob.attempts >= self._max_attempts,
                    ModerationJob.available_at <= func.clock_timestamp(),
                )
                .order_by(ModerationJob.available_at, ModerationJob.id)
                .with_for_update(skip_locked=True)
                .limit(1)
            )
            if exhausted is not None:
                self._mark_exhausted(exhausted, "maximum attempts reached")
                self._session.flush()
                continue

            available = self._session.scalar(
                select(ModerationJob)
                .where(
                    ModerationJob.state.in_(
                        [JobState.QUEUED.value, JobState.RETRY.value]
                    ),
                    ModerationJob.attempts < self._max_attempts,
                    ModerationJob.available_at <= func.clock_timestamp(),
                )
                .order_by(ModerationJob.available_at, ModerationJob.id)
                .with_for_update(skip_locked=True)
                .limit(1)
            )
            if available is None:
                return None
            return self._lease(available, worker_id)

    def _lease(self, job: ModerationJob, worker_id: str) -> JobLease:
        token = uuid4()
        attempt = job.attempts + 1
        job.state = JobState.LEASED.value
        job.attempts = attempt
        job.lease_token = token
        job.lease_owner = worker_id
        job.lease_expires_at = func.clock_timestamp() + timedelta(
            seconds=self._lease_seconds
        )
        job.updated_at = func.clock_timestamp()
        self._session.flush()

        listing_version = self._session.scalar(
            select(Listing.version).where(Listing.id == job.listing_id)
        )
        if listing_version is None:
            raise RuntimeError("moderation job references a missing listing")
        return JobLease(
            job_id=job.id,
            listing_id=job.listing_id,
            token=token,
            attempt=attempt,
            expected_listing_version=listing_version,
        )

    @staticmethod
    def _mark_exhausted(job: ModerationJob, message: str) -> None:
        job.state = JobState.FAILED.value
        job.lease_token = None
        job.lease_owner = None
        job.lease_expires_at = None
        job.last_error = message
        job.updated_at = func.clock_timestamp()

    def load_locked_facts(self, lease: JobLease) -> ModerationFacts:
        job = self._session.scalar(
            select(ModerationJob)
            .where(ModerationJob.id == lease.job_id)
            .with_for_update()
        )
        listing = self._session.scalar(
            select(Listing)
            .where(Listing.id == lease.listing_id)
            .with_for_update()
        )
        valid_lease = self._session.scalar(
            select(func.count())
            .select_from(ModerationJob)
            .where(
                ModerationJob.id == lease.job_id,
                ModerationJob.listing_id == lease.listing_id,
                ModerationJob.state == JobState.LEASED.value,
                ModerationJob.lease_token == lease.token,
                ModerationJob.attempts == lease.attempt,
                ModerationJob.lease_expires_at > func.clock_timestamp(),
            )
        )
        if (
            job is None
            or listing is None
            or valid_lease != 1
            or listing.status != ListingStatus.PENDING.value
            or listing.version != lease.expected_listing_version
        ):
            raise StaleWorkerError("moderation attempt is no longer valid")

        seller = self._session.get(Seller, listing.seller_id)
        category = self._session.get(Category, listing.category_id)
        if seller is None or category is None:
            raise RuntimeError("listing references missing seed data")
        banned_terms = tuple(
            self._session.scalars(
                select(BannedKeyword.term).order_by(BannedKeyword.term)
            )
        )
        return ModerationFacts(
            listing_id=listing.id,
            listing=ListingInput(
                seller_id=listing.seller_id,
                title=listing.title,
                description=listing.description,
                price_vnd=listing.price_vnd,
                category_id=listing.category_id,
            ),
            listing_version=listing.version,
            seller_trust_score=seller.trust_score,
            seller_verified=seller.verified,
            category_median_price_vnd=category.median_price_vnd,
            banned_terms=banned_terms,
        )

    def has_duplicate(self, facts: ModerationFacts) -> bool:
        fingerprint = duplicate_fingerprint(facts.listing)
        claim = self._session.scalar(
            select(DuplicateClaim).where(DuplicateClaim.fingerprint == fingerprint)
        )
        if claim is None or claim.owner_listing_id == facts.listing_id:
            return False
        self._verify_claim_matches(claim, facts.listing)
        return self._owner_is_active(claim.owner_listing_id)

    def claim_duplicate(self, facts: ModerationFacts) -> bool:
        fingerprint = duplicate_fingerprint(facts.listing)
        values = {
            "fingerprint": fingerprint,
            "owner_listing_id": facts.listing_id,
            "seller_id": facts.listing.seller_id,
            "category_id": facts.listing.category_id,
            "price_vnd": facts.listing.price_vnd,
            "title": facts.listing.title,
            "description": facts.listing.description,
        }
        for _attempt in range(3):
            inserted = self._session.execute(
                insert(DuplicateClaim)
                .values(**values)
                .on_conflict_do_nothing(
                    index_elements=[DuplicateClaim.fingerprint]
                )
                .returning(DuplicateClaim.fingerprint)
            ).scalar_one_or_none()
            if inserted is not None:
                return False

            claim = self._session.scalar(
                select(DuplicateClaim)
                .where(DuplicateClaim.fingerprint == fingerprint)
                .execution_options(populate_existing=True)
            )
            if claim is None:
                continue
            self._verify_claim_matches(claim, facts.listing)
            if claim.owner_listing_id == facts.listing_id:
                return False
            if self._owner_is_active(claim.owner_listing_id):
                return True
            raise RuntimeError("duplicate claim owner is not active")
        raise DuplicateClaimRaceError("duplicate claim disappeared repeatedly")

    def _owner_is_active(self, listing_id: object) -> bool:
        status = self._session.scalar(
            select(Listing.status).where(Listing.id == listing_id)
        )
        return status in ACTIVE_DUPLICATE_STATUSES

    @staticmethod
    def _verify_claim_matches(
        claim: DuplicateClaim, listing: ListingInput
    ) -> None:
        structured = (
            claim.seller_id,
            claim.category_id,
            claim.price_vnd,
            claim.title,
            claim.description,
        )
        expected = (
            listing.seller_id,
            listing.category_id,
            listing.price_vnd,
            listing.title,
            listing.description,
        )
        if structured != expected:
            raise DuplicateFingerprintCollisionError(
                "duplicate fingerprint matched different structured data"
            )

    def apply_decision(
        self, facts: ModerationFacts, decision: ModerationDecision
    ) -> None:
        listing = self._session.get(Listing, facts.listing_id)
        if (
            listing is None
            or listing.status != ListingStatus.PENDING.value
            or listing.version != facts.listing_version
        ):
            raise StaleWorkerError("listing state changed during moderation")
        listing.status = decision.status.value
        listing.decision_outcome = decision.outcome.value
        listing.decision_reasons = [dict(reason) for reason in decision.reasons]
        listing.decided_at = func.clock_timestamp()
        listing.version += 1
        listing.updated_at = func.clock_timestamp()
        self._session.flush()

    def complete_job(self, lease: JobLease) -> bool:
        result = self._session.execute(
            update(ModerationJob)
            .where(
                ModerationJob.id == lease.job_id,
                ModerationJob.listing_id == lease.listing_id,
                ModerationJob.state == JobState.LEASED.value,
                ModerationJob.lease_token == lease.token,
                ModerationJob.attempts == lease.attempt,
                ModerationJob.lease_expires_at > func.clock_timestamp(),
            )
            .values(
                state=JobState.COMPLETED.value,
                lease_token=None,
                lease_owner=None,
                lease_expires_at=None,
                completed_at=func.clock_timestamp(),
                updated_at=func.clock_timestamp(),
            )
            .execution_options(synchronize_session=False)
        )
        return result.rowcount == 1

    def record_failure(self, lease: JobLease, error: str) -> bool:
        terminal = lease.attempt >= self._max_attempts
        values: dict[str, object] = {
            "state": (
                JobState.FAILED.value if terminal else JobState.RETRY.value
            ),
            "lease_token": None,
            "lease_owner": None,
            "lease_expires_at": None,
            "last_error": error[:4000],
            "updated_at": func.clock_timestamp(),
        }
        if not terminal:
            backoff_seconds = min(2 ** (lease.attempt - 1), 30)
            values["available_at"] = func.clock_timestamp() + timedelta(
                seconds=backoff_seconds
            )
        result = self._session.execute(
            update(ModerationJob)
            .where(
                ModerationJob.id == lease.job_id,
                ModerationJob.listing_id == lease.listing_id,
                ModerationJob.state == JobState.LEASED.value,
                ModerationJob.lease_token == lease.token,
                ModerationJob.attempts == lease.attempt,
                ModerationJob.lease_expires_at > func.clock_timestamp(),
            )
            .values(**values)
            .execution_options(synchronize_session=False)
        )
        return result.rowcount == 1
