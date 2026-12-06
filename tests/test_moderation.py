from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import timedelta
from threading import Barrier
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, update

from listing_moderation.application.moderation import ModerationService
from listing_moderation.domain.enums import DecisionOutcome, ListingStatus
from listing_moderation.domain.errors import StaleWorkerError
from listing_moderation.domain.listings import ListingInput
from listing_moderation.domain.moderation import (
    ModerationFacts,
    decide_moderation,
    duplicate_fingerprint,
    first_banned_match,
)
from listing_moderation.infrastructure.database.models import (
    DuplicateClaim,
    Listing,
    ModerationJob,
)
from listing_moderation.infrastructure.database.moderation import (
    SqlAlchemyModerationRepository,
)
from listing_moderation.infrastructure.database.session import session_scope
from listing_moderation.infrastructure.database.unit_of_work import (
    SqlAlchemyModerationUnitOfWork,
)
from listing_moderation.main import app


client = TestClient(app)
service = ModerationService(SqlAlchemyModerationUnitOfWork)

BASE_BODY = {
    "seller_id": "s-1002",
    "title": "Clean phone",
    "description": "Used carefully with original charger.",
    "price_vnd": 6_000_000,
    "category_id": "c-phones",
}


def _facts(
    *,
    seller_id: str = "s-1002",
    title: str = "Clean phone",
    description: str = "Used carefully.",
    price_vnd: int = 6_000_000,
    trust_score: int = 64,
    verified: bool = True,
) -> ModerationFacts:
    return ModerationFacts(
        listing_id=UUID("00000000-0000-0000-0000-000000000001"),
        listing=ListingInput(
            seller_id=seller_id,
            title=title,
            description=description,
            price_vnd=price_vnd,
            category_id="c-phones",
        ),
        listing_version=0,
        seller_trust_score=trust_score,
        seller_verified=verified,
        category_median_price_vnd=6_000_000,
        banned_terms=("fake", "hang gia", "replica"),
    )


def _submit(body: dict[str, object] | None = None) -> UUID:
    response = client.post("/v1/listings", json=body or BASE_BODY)
    assert response.status_code == 202
    return UUID(response.json()["id"])


def _claim(worker: str = "test-worker"):
    lease = service.claim_next(worker)
    assert lease is not None
    return lease


def _make_available(job_id: int) -> None:
    with session_scope() as session:
        session.execute(
            update(ModerationJob)
            .where(ModerationJob.id == job_id)
            .values(available_at=func.clock_timestamp() - timedelta(seconds=1))
        )


def test_banned_keyword_matching_uses_unicode_word_boundaries() -> None:
    terms = ("fake", "hang gia")
    assert first_banned_match("FAKE phone", "", terms) == "fake"
    assert first_banned_match("Phone", "This is hang gia.", terms) == "hang gia"
    assert first_banned_match("prefake phone", "", terms) is None
    assert first_banned_match("fake_case", "", terms) == "fake"


@pytest.mark.parametrize(
    ("facts", "duplicate", "status", "outcome", "rules"),
    [
        (
            _facts(title="Replica phone", trust_score=92),
            False,
            ListingStatus.AUTO_REJECTED,
            DecisionOutcome.REJECTED,
            ["R1"],
        ),
        (
            _facts(trust_score=92),
            True,
            ListingStatus.AUTO_REJECTED,
            DecisionOutcome.REJECTED,
            ["R3"],
        ),
        (
            _facts(trust_score=88, verified=False),
            False,
            ListingStatus.NEEDS_HUMAN,
            DecisionOutcome.ESCALATED,
            ["R5"],
        ),
        (
            _facts(price_vnd=100_000_000, trust_score=80),
            False,
            ListingStatus.PUBLISHED,
            DecisionOutcome.APPROVED,
            ["R4"],
        ),
        (
            _facts(price_vnd=18_000_001),
            False,
            ListingStatus.NEEDS_HUMAN,
            DecisionOutcome.ESCALATED,
            ["R2"],
        ),
        (
            _facts(),
            False,
            ListingStatus.PUBLISHED,
            DecisionOutcome.APPROVED,
            [],
        ),
    ],
)
def test_rule_outcomes_and_precedence(
    facts: ModerationFacts,
    duplicate: bool,
    status: ListingStatus,
    outcome: DecisionOutcome,
    rules: list[str],
) -> None:
    decision = decide_moderation(facts, duplicate_exists=duplicate)
    assert decision.status == status
    assert decision.outcome == outcome
    assert [reason["rule_id"] for reason in decision.reasons] == rules


def test_r1_wins_r3_conflict_but_both_reasons_are_reported() -> None:
    decision = decide_moderation(
        _facts(title="Replica phone"), duplicate_exists=True
    )
    assert decision.status == ListingStatus.AUTO_REJECTED
    assert [reason["rule_id"] for reason in decision.reasons] == ["R1", "R3"]
    assert "replica" in str(decision.reasons[0]["message"]).lower()


@pytest.mark.parametrize(
    ("price", "expected_rule"),
    [
        (18_000_000, None),
        (18_000_001, "R2"),
        (2_000_000, None),
        (1_999_999, "R2"),
    ],
)
def test_r2_strict_boundary_values(price: int, expected_rule: str | None) -> None:
    decision = decide_moderation(
        _facts(price_vnd=price), duplicate_exists=False
    )
    rules = [reason["rule_id"] for reason in decision.reasons]
    assert rules == ([] if expected_rule is None else [expected_rule])


def test_duplicate_fingerprint_is_exact_and_structured() -> None:
    original = _facts().listing
    assert duplicate_fingerprint(original) == duplicate_fingerprint(original)
    for changed in (
        replace(original, title="clean phone"),
        replace(original, description="Different"),
        replace(original, price_vnd=6_000_001),
        replace(original, category_id="c-laptops"),
        replace(original, seller_id="s-1003"),
    ):
        assert duplicate_fingerprint(changed) != duplicate_fingerprint(original)


@pytest.mark.parametrize(
    ("body", "expected_status", "expected_rule"),
    [
        (
            {**BASE_BODY, "seller_id": "s-1001", "title": "Replica phone"},
            "auto_rejected",
            "R1",
        ),
        (
            {**BASE_BODY, "price_vnd": 18_000_001},
            "needs_human",
            "R2",
        ),
        (
            {**BASE_BODY, "seller_id": "s-1001", "price_vnd": 100_000_000},
            "published",
            "R4",
        ),
        (
            {**BASE_BODY, "seller_id": "s-1005"},
            "needs_human",
            "R5",
        ),
    ],
)
def test_rules_commit_contract_decisions(
    body: dict[str, object], expected_status: str, expected_rule: str
) -> None:
    listing_id = _submit(body)
    assert service.run_once("rule-worker")

    response = client.get(f"/v1/listings/{listing_id}")
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == expected_status
    assert payload["decision"]["reasons"][0]["rule_id"] == expected_rule
    assert payload["decided_at"]


def test_end_to_end_submission_to_default_approval() -> None:
    listing_id = _submit()
    assert service.run_once("e2e-worker")

    payload = client.get(f"/v1/listings/{listing_id}").json()
    assert payload["status"] == "published"
    assert payload["decision"] == {"outcome": "approved", "reasons": []}
    with session_scope() as session:
        job = session.scalar(
            select(ModerationJob).where(ModerationJob.listing_id == listing_id)
        )
        assert job is not None
        assert job.state == "completed"
        assert job.completed_at is not None
        assert session.scalar(
            select(func.count()).select_from(DuplicateClaim)
        ) == 1


def test_duplicate_listing_is_rejected_and_does_not_own_a_claim() -> None:
    first_id = _submit()
    assert service.run_once("first-worker")
    second_id = _submit()
    assert service.run_once("second-worker")

    second = client.get(f"/v1/listings/{second_id}").json()
    assert second["status"] == "auto_rejected"
    assert [reason["rule_id"] for reason in second["decision"]["reasons"]] == [
        "R3"
    ]
    with session_scope() as session:
        claims = list(session.scalars(select(DuplicateClaim)))
        assert len(claims) == 1
        assert claims[0].owner_listing_id == first_id


def test_concurrent_duplicate_moderation_has_one_active_winner() -> None:
    ids = {_submit(), _submit()}
    leases = [_claim("worker-a"), _claim("worker-b")]
    barrier = Barrier(2)

    def process(lease: object) -> None:
        barrier.wait()
        service.process(lease)  # type: ignore[arg-type]

    with ThreadPoolExecutor(max_workers=2) as executor:
        list(executor.map(process, leases))

    with session_scope() as session:
        rows = list(session.scalars(select(Listing).where(Listing.id.in_(ids))))
        assert sorted(row.status for row in rows) == ["auto_rejected", "published"]
        assert session.scalar(
            select(func.count()).select_from(DuplicateClaim)
        ) == 1


def test_concurrent_workers_claim_a_job_only_once() -> None:
    listing_id = _submit()
    barrier = Barrier(2)

    def claim(worker_id: str):
        barrier.wait()
        return service.claim_next(worker_id)

    with ThreadPoolExecutor(max_workers=2) as executor:
        leases = list(executor.map(claim, ["worker-a", "worker-b"]))

    winners = [lease for lease in leases if lease is not None]
    assert len(winners) == 1
    assert winners[0].listing_id == listing_id
    service.process(winners[0])


def test_explicit_failure_retries_with_incremented_attempt() -> None:
    _submit()
    first = _claim()
    assert service.record_failure(first, RuntimeError("transient"))
    with session_scope() as session:
        job = session.get(ModerationJob, first.job_id)
        assert job is not None
        assert job.state == "retry"
        assert job.attempts == 1
        assert job.lease_token is None

    _make_available(first.job_id)
    second = _claim("retry-worker")
    assert second.job_id == first.job_id
    assert second.attempt == 2
    service.process(second)


def test_expired_lease_is_reclaimed_after_restart() -> None:
    _submit()
    first = _claim("old-process")
    with session_scope() as session:
        session.execute(
            update(ModerationJob)
            .where(ModerationJob.id == first.job_id)
            .values(
                lease_expires_at=func.clock_timestamp() - timedelta(seconds=1)
            )
        )

    restarted_service = ModerationService(SqlAlchemyModerationUnitOfWork)
    second = restarted_service.claim_next("new-process")
    assert second is not None
    assert second.job_id == first.job_id
    assert second.attempt == 2
    assert second.token != first.token
    restarted_service.process(second)


def test_expired_fifth_attempt_becomes_failed_without_sixth_claim() -> None:
    _submit()
    lease = _claim()
    with session_scope() as session:
        session.execute(
            update(ModerationJob)
            .where(ModerationJob.id == lease.job_id)
            .values(
                attempts=5,
                lease_expires_at=func.clock_timestamp() - timedelta(seconds=1),
            )
        )

    assert service.claim_next("no-sixth-attempt") is None
    with session_scope() as session:
        job = session.get(ModerationJob, lease.job_id)
        assert job is not None
        assert job.state == "failed"
        assert job.attempts == 5
        assert job.lease_token is None


def test_explicit_fifth_failure_becomes_terminal() -> None:
    _submit()
    with session_scope() as session:
        session.execute(update(ModerationJob).values(attempts=4))
    fifth = _claim("fifth-attempt-worker")
    assert fifth.attempt == 5
    assert service.record_failure(fifth, RuntimeError("last failure"))
    assert service.claim_next("no-sixth-attempt") is None
    with session_scope() as session:
        job = session.get(ModerationJob, fifth.job_id)
        assert job is not None
        assert job.state == "failed"
        assert job.attempts == 5


def test_stale_worker_cannot_commit_after_reclaim() -> None:
    listing_id = _submit()
    stale = _claim("stale-worker")
    with session_scope() as session:
        session.execute(
            update(ModerationJob)
            .where(ModerationJob.id == stale.job_id)
            .values(
                lease_expires_at=func.clock_timestamp() - timedelta(seconds=1)
            )
        )
    current = _claim("current-worker")

    with pytest.raises(StaleWorkerError):
        service.process(stale)
    assert not service.record_failure(stale, RuntimeError("stale failure"))
    with session_scope() as session:
        listing = session.get(Listing, listing_id)
        job = session.get(ModerationJob, stale.job_id)
        assert listing is not None and listing.status == "pending"
        assert job is not None and job.lease_token == current.token

    service.process(current)


def test_result_transaction_rolls_back_and_job_recovers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    listing_id = _submit()
    first = _claim("failing-worker")

    with monkeypatch.context() as patcher:
        patcher.setattr(
            SqlAlchemyModerationRepository,
            "complete_job",
            lambda _repository, _lease: False,
        )
        with pytest.raises(StaleWorkerError):
            service.process(first)

    with session_scope() as session:
        listing = session.get(Listing, listing_id)
        job = session.get(ModerationJob, first.job_id)
        assert listing is not None and listing.status == "pending"
        assert job is not None and job.state == "leased"
        assert session.scalar(
            select(func.count()).select_from(DuplicateClaim)
        ) == 0

    assert service.record_failure(first, RuntimeError("commit failed"))
    _make_available(first.job_id)
    recovered = _claim("recovery-worker")
    service.process(recovered)

    with session_scope() as session:
        listing = session.get(Listing, listing_id)
        job = session.get(ModerationJob, first.job_id)
        assert listing is not None and listing.status == "published"
        assert job is not None and job.state == "completed"
