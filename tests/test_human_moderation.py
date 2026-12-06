from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from listing_moderation.application.moderation import ModerationService
from listing_moderation.domain.errors import StaleWorkerError
from listing_moderation.infrastructure.database.models import (
    DuplicateClaim,
    Listing,
)
from listing_moderation.infrastructure.database.session import session_scope
from listing_moderation.infrastructure.database.unit_of_work import (
    SqlAlchemyModerationUnitOfWork,
)
from listing_moderation.main import app


client = TestClient(app)
moderation = ModerationService(SqlAlchemyModerationUnitOfWork)

HUMAN_REVIEW_BODY = {
    "seller_id": "s-1005",
    "title": "Unverified seller phone",
    "description": "Clean listing requiring identity verification.",
    "price_vnd": 6_000_000,
    "category_id": "c-phones",
}


def _needs_human() -> tuple[UUID, object]:
    accepted = client.post("/v1/listings", json=HUMAN_REVIEW_BODY)
    listing_id = UUID(accepted.json()["id"])
    lease = moderation.claim_next("human-test-worker")
    assert lease is not None
    moderation.process(lease)
    assert client.get(f"/v1/listings/{listing_id}").json()["status"] == "needs_human"
    return listing_id, lease


def _claim_count(listing_id: UUID) -> int:
    with session_scope() as session:
        return session.scalar(
            select(func.count())
            .select_from(DuplicateClaim)
            .where(DuplicateClaim.owner_listing_id == listing_id)
        ) or 0


def test_human_approval_publishes_and_retains_duplicate_claim() -> None:
    listing_id, _lease = _needs_human()

    response = client.post(
        f"/v1/listings/{listing_id}/decision",
        json={
            "decision": "approve",
            "moderator_id": "moderator-1",
            "note": "Identity checked.",
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "published"
    assert payload["decision"]["outcome"] == "approved"
    assert payload["decision"]["reasons"] == [
        {
            "rule_id": "HUMAN",
            "message": "Human moderator approved the listing.",
            "detail": {
                "moderator_id": "moderator-1",
                "note": "Identity checked.",
            },
        }
    ]
    assert _claim_count(listing_id) == 1
    with session_scope() as session:
        listing = session.get(Listing, listing_id)
        assert listing is not None and listing.version == 2


def test_human_rejection_releases_duplicate_claim() -> None:
    listing_id, _lease = _needs_human()
    assert _claim_count(listing_id) == 1

    response = client.post(
        f"/v1/listings/{listing_id}/decision",
        json={"decision": "reject", "moderator_id": "moderator-2"},
    )

    assert response.status_code == 200
    assert response.json()["status"] == "rejected"
    assert response.json()["decision"]["outcome"] == "rejected"
    assert _claim_count(listing_id) == 0


def test_human_decision_requires_existing_needs_human_listing() -> None:
    missing = client.post(
        f"/v1/listings/{uuid4()}/decision",
        json={"decision": "approve", "moderator_id": "moderator"},
    )
    assert missing.status_code == 404

    pending = client.post("/v1/listings", json=HUMAN_REVIEW_BODY).json()["id"]
    conflict = client.post(
        f"/v1/listings/{pending}/decision",
        json={"decision": "approve", "moderator_id": "moderator"},
    )
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "listing_not_awaiting_human"

    invalid = client.post(
        f"/v1/listings/{pending}/decision",
        json={"decision": "invalid", "moderator_id": "moderator"},
    )
    assert invalid.status_code == 400


def test_only_one_concurrent_human_decision_succeeds() -> None:
    listing_id, _lease = _needs_human()
    barrier = Barrier(2)

    def decide(decision: str) -> tuple[int, dict[str, object]]:
        barrier.wait()
        with TestClient(app) as thread_client:
            response = thread_client.post(
                f"/v1/listings/{listing_id}/decision",
                json={
                    "decision": decision,
                    "moderator_id": f"moderator-{decision}",
                },
            )
        return response.status_code, response.json()

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(decide, ["approve", "reject"]))

    assert sorted(status for status, _payload in results) == [200, 409]
    winner = next(payload for status, payload in results if status == 200)
    with session_scope() as session:
        listing = session.get(Listing, listing_id)
        assert listing is not None
        assert listing.version == 2
        assert listing.status == winner["status"]
    expected_claims = 1 if winner["status"] == "published" else 0
    assert _claim_count(listing_id) == expected_claims


def test_repeated_decision_and_stale_worker_cannot_overwrite_human_result() -> None:
    listing_id, stale_lease = _needs_human()
    first = client.post(
        f"/v1/listings/{listing_id}/decision",
        json={"decision": "approve", "moderator_id": "moderator"},
    )
    second = client.post(
        f"/v1/listings/{listing_id}/decision",
        json={"decision": "reject", "moderator_id": "other"},
    )
    assert first.status_code == 200
    assert second.status_code == 409

    with pytest.raises(StaleWorkerError):
        moderation.process(stale_lease)  # type: ignore[arg-type]
    final = client.get(f"/v1/listings/{listing_id}").json()
    assert final["status"] == "published"
    assert final["decision"]["outcome"] == "approved"
