from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, update

from listing_moderation.infrastructure.database.models import (
    IdempotencyKey,
    Listing,
    ModerationJob,
)
from listing_moderation.infrastructure.database.repositories import (
    SqlAlchemyModerationJobRepository,
)
from listing_moderation.infrastructure.database.session import session_scope
from listing_moderation.main import app


client = TestClient(app)

VALID_LISTING = {
    "seller_id": "s-1002",
    "title": "Used phone in good condition",
    "description": "One owner, includes the original charger.",
    "price_vnd": 5_500_000,
    "category_id": "c-phones",
}


def _database_counts() -> tuple[int, int, int]:
    with session_scope() as session:
        return (
            session.scalar(select(func.count()).select_from(Listing)) or 0,
            session.scalar(select(func.count()).select_from(ModerationJob)) or 0,
            session.scalar(select(func.count()).select_from(IdempotencyKey)) or 0,
        )


def _concurrent_post(
    barrier: Barrier, body: dict[str, object], key: str
) -> tuple[int, dict[str, object]]:
    barrier.wait()
    with TestClient(app) as thread_client:
        response = thread_client.post(
            "/v1/listings",
            json=body,
            headers={"Idempotency-Key": key},
        )
    return response.status_code, response.json()


def test_valid_submission_is_persisted_with_one_job() -> None:
    response = client.post("/v1/listings", json=VALID_LISTING)

    assert response.status_code == 202
    assert response.json()["status"] == "pending"
    listing_id = UUID(response.json()["id"])
    assert _database_counts() == (1, 1, 0)

    with session_scope() as session:
        listing = session.get(Listing, listing_id)
        job = session.scalar(
            select(ModerationJob).where(ModerationJob.listing_id == listing_id)
        )
        assert listing is not None
        assert listing.title == VALID_LISTING["title"]
        assert listing.status == "pending"
        assert job is not None
        assert job.state == "queued"


@pytest.mark.parametrize(
    "body",
    [
        {key: value for key, value in VALID_LISTING.items() if key != "title"},
        {**VALID_LISTING, "price_vnd": -1},
        {**VALID_LISTING, "title": "x" * 201},
    ],
)
def test_invalid_submission_returns_contract_error(body: dict[str, object]) -> None:
    response = client.post("/v1/listings", json=body)

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_request"
    assert response.json()["error"]["message"]
    assert _database_counts() == (0, 0, 0)


def test_malformed_json_returns_contract_error() -> None:
    response = client.post(
        "/v1/listings",
        content="{not-json",
        headers={"Content-Type": "application/json"},
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_request"


@pytest.mark.parametrize(
    ("field", "value"),
    [("seller_id", "s-unknown"), ("category_id", "c-unknown")],
)
def test_unknown_reference_returns_422(field: str, value: str) -> None:
    response = client.post("/v1/listings", json={**VALID_LISTING, field: value})

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "unknown_reference"
    assert _database_counts() == (0, 0, 0)


def test_listing_detail_and_not_found() -> None:
    created = client.post("/v1/listings", json=VALID_LISTING).json()

    response = client.get(f"/v1/listings/{created['id']}")
    assert response.status_code == 200
    assert response.json() == {
        "id": created["id"],
        **VALID_LISTING,
        "status": "pending",
        "created_at": response.json()["created_at"],
    }

    missing = client.get("/v1/listings/not-a-uuid")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "listing_not_found"


def test_listing_filtering_ordering_and_limit() -> None:
    bodies = [
        VALID_LISTING,
        {
            **VALID_LISTING,
            "seller_id": "s-1003",
            "title": "Laptop",
            "category_id": "c-laptops",
            "price_vnd": 17_000_000,
        },
        {
            **VALID_LISTING,
            "title": "Wooden table",
            "category_id": "c-furniture",
            "price_vnd": 2_000_000,
        },
    ]
    ids = [client.post("/v1/listings", json=body).json()["id"] for body in bodies]
    base_time = datetime(2026, 1, 1, tzinfo=UTC)
    with session_scope() as session:
        for offset, listing_id in enumerate(ids):
            session.execute(
                update(Listing)
                .where(Listing.id == UUID(listing_id))
                .values(created_at=base_time + timedelta(seconds=offset))
            )

    all_items = client.get("/v1/listings").json()["items"]
    assert [item["id"] for item in all_items] == list(reversed(ids))

    seller_items = client.get(
        "/v1/listings", params={"seller_id": "s-1002"}
    ).json()["items"]
    assert [item["id"] for item in seller_items] == [ids[2], ids[0]]

    status_items = client.get(
        "/v1/listings", params={"status": "pending", "limit": 2}
    ).json()["items"]
    assert [item["id"] for item in status_items] == [ids[2], ids[1]]

    assert client.get("/v1/listings", params={"limit": 0}).status_code == 400
    assert client.get(
        "/v1/listings", params={"status": "not-a-status"}
    ).status_code == 400


def test_idempotent_replay_returns_same_id_and_current_status() -> None:
    headers = {"Idempotency-Key": "submission-001"}
    first = client.post("/v1/listings", json=VALID_LISTING, headers=headers)
    listing_id = UUID(first.json()["id"])

    with session_scope() as session:
        session.execute(
            update(Listing)
            .where(Listing.id == listing_id)
            .values(
                status="published",
                decision_outcome="approved",
                decision_reasons=[],
                decided_at=func.now(),
                version=1,
            )
        )

    replay = client.post("/v1/listings", json=VALID_LISTING, headers=headers)
    assert first.status_code == 202
    assert replay.status_code == 200
    assert replay.json() == {"id": str(listing_id), "status": "published"}
    assert _database_counts() == (1, 1, 1)


def test_same_key_with_different_body_returns_409() -> None:
    headers = {"Idempotency-Key": "submission-conflict"}
    first = client.post("/v1/listings", json=VALID_LISTING, headers=headers)
    conflict = client.post(
        "/v1/listings",
        json={**VALID_LISTING, "title": "Different title"},
        headers=headers,
    )

    assert first.status_code == 202
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "idempotency_conflict"
    assert _database_counts() == (1, 1, 1)


def test_concurrent_same_key_and_body_creates_exactly_one_listing() -> None:
    request_count = 8
    barrier = Barrier(request_count)
    with ThreadPoolExecutor(max_workers=request_count) as executor:
        results = list(
            executor.map(
                lambda _index: _concurrent_post(
                    barrier, VALID_LISTING, "concurrent-same"
                ),
                range(request_count),
            )
        )

    statuses = [status for status, _body in results]
    ids = {body["id"] for _status, body in results}
    assert statuses.count(202) == 1
    assert statuses.count(200) == request_count - 1
    assert len(ids) == 1
    assert _database_counts() == (1, 1, 1)


def test_concurrent_same_key_and_different_body_has_one_winner() -> None:
    barrier = Barrier(2)
    bodies = [VALID_LISTING, {**VALID_LISTING, "title": "Concurrent alternative"}]
    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(
            executor.map(
                lambda body: _concurrent_post(barrier, body, "concurrent-different"),
                bodies,
            )
        )

    assert sorted(status for status, _body in results) == [202, 409]
    assert _database_counts() == (1, 1, 1)


def test_submissions_without_key_are_independent() -> None:
    first = client.post("/v1/listings", json=VALID_LISTING)
    second = client.post("/v1/listings", json=VALID_LISTING)

    assert first.status_code == second.status_code == 202
    assert first.json()["id"] != second.json()["id"]
    assert _database_counts() == (2, 2, 0)


def test_submission_rolls_back_listing_key_and_job_on_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail_job_insert(
        _repository: SqlAlchemyModerationJobRepository, _listing_id: UUID
    ) -> None:
        raise RuntimeError("injected job insert failure")

    monkeypatch.setattr(SqlAlchemyModerationJobRepository, "add", fail_job_insert)

    with pytest.raises(RuntimeError, match="injected job insert failure"):
        client.post(
            "/v1/listings",
            json=VALID_LISTING,
            headers={"Idempotency-Key": "rollback-test"},
        )

    assert _database_counts() == (0, 0, 0)


def test_generated_api_contract_contains_required_listing_operations() -> None:
    contract = app.openapi()
    paths = contract["paths"]

    assert {"get", "post"} <= set(paths["/v1/listings"])
    assert "get" in paths["/v1/listings/{id}"]
    assert {"200", "202", "400", "409", "422"} <= set(
        paths["/v1/listings"]["post"]["responses"]
    )
    assert {"200", "404"} <= set(
        paths["/v1/listings/{id}"]["get"]["responses"]
    )

