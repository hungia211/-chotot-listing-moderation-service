import hashlib
import json
from dataclasses import dataclass
from datetime import datetime

from listing_moderation.domain.enums import ListingStatus


@dataclass(frozen=True, slots=True)
class ListingInput:
    seller_id: str
    title: str
    description: str
    price_vnd: int
    category_id: str


@dataclass(frozen=True, slots=True)
class ListingSnapshot:
    id: str
    seller_id: str
    title: str
    description: str
    price_vnd: int
    category_id: str
    status: ListingStatus
    created_at: datetime
    decided_at: datetime | None
    decision_outcome: str | None
    decision_reasons: tuple[dict[str, object], ...]


@dataclass(frozen=True, slots=True)
class SubmissionResult:
    listing_id: str
    status: ListingStatus
    created: bool


@dataclass(frozen=True, slots=True)
class IdempotencyRecord:
    request_fingerprint: bytes
    listing_id: str
    status: ListingStatus


def canonical_request_fingerprint(listing: ListingInput) -> bytes:
    """Hash a stable JSON representation of the contract-defined fields."""

    payload = {
        "category_id": listing.category_id,
        "description": listing.description,
        "price_vnd": listing.price_vnd,
        "seller_id": listing.seller_id,
        "title": listing.title,
    }
    canonical_json = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(canonical_json).digest()

