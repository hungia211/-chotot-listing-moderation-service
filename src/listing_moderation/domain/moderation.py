import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass
from uuid import UUID

from listing_moderation.domain.enums import DecisionOutcome, ListingStatus
from listing_moderation.domain.listings import ListingInput


@dataclass(frozen=True, slots=True)
class JobLease:
    job_id: int
    listing_id: UUID
    token: UUID
    attempt: int
    expected_listing_version: int


@dataclass(frozen=True, slots=True)
class ModerationFacts:
    listing_id: UUID
    listing: ListingInput
    listing_version: int
    seller_trust_score: int
    seller_verified: bool
    category_median_price_vnd: int
    banned_terms: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ModerationDecision:
    status: ListingStatus
    outcome: DecisionOutcome
    reasons: tuple[dict[str, object], ...]


def duplicate_fingerprint(listing: ListingInput) -> bytes:
    """Hash an explicitly typed, stable representation of exact-match fields."""

    structured = {
        "schema": "listing-duplicate-v1",
        "seller_id": listing.seller_id,
        "category_id": listing.category_id,
        "price_vnd": listing.price_vnd,
        "title": listing.title,
        "description": listing.description,
    }
    canonical = json.dumps(
        structured,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(canonical).digest()


def first_banned_match(
    title: str, description: str, banned_terms: tuple[str, ...]
) -> str | None:
    haystack = unicodedata.normalize("NFC", f"{title}\n{description}")
    for original_term in banned_terms:
        term = unicodedata.normalize("NFC", original_term)
        pattern = rf"(?<![^\W_]){re.escape(term)}(?![^\W_])"
        if re.search(pattern, haystack, flags=re.IGNORECASE):
            return original_term
    return None


def decide_moderation(
    facts: ModerationFacts,
    *,
    duplicate_exists: bool,
) -> ModerationDecision:
    """Evaluate triggered rules in the agreed precedence order."""

    reasons: list[dict[str, object]] = []
    banned_term = first_banned_match(
        facts.listing.title,
        facts.listing.description,
        facts.banned_terms,
    )
    if banned_term is not None:
        reasons.append(
            {
                "rule_id": "R1",
                "message": f'Listing contains banned term "{banned_term}".',
                "detail": {"matched_term": banned_term},
            }
        )

    if duplicate_exists:
        reasons.append(
            {
                "rule_id": "R3",
                "message": "An active exact duplicate already exists for this seller.",
            }
        )

    if banned_term is not None or duplicate_exists:
        return ModerationDecision(
            status=ListingStatus.AUTO_REJECTED,
            outcome=DecisionOutcome.REJECTED,
            reasons=tuple(reasons),
        )

    if not facts.seller_verified:
        return ModerationDecision(
            status=ListingStatus.NEEDS_HUMAN,
            outcome=DecisionOutcome.ESCALATED,
            reasons=(
                {
                    "rule_id": "R5",
                    "message": "Seller is not verified and requires human review.",
                },
            ),
        )

    if facts.seller_trust_score >= 80:
        return ModerationDecision(
            status=ListingStatus.PUBLISHED,
            outcome=DecisionOutcome.APPROVED,
            reasons=(
                {
                    "rule_id": "R4",
                    "message": "Verified trusted seller bypasses the price-anomaly rule.",
                    "detail": {"trust_score": facts.seller_trust_score},
                },
            ),
        )

    median = facts.category_median_price_vnd
    price = facts.listing.price_vnd
    if price > median * 3 or price * 3 < median:
        return ModerationDecision(
            status=ListingStatus.NEEDS_HUMAN,
            outcome=DecisionOutcome.ESCALATED,
            reasons=(
                {
                    "rule_id": "R2",
                    "message": "Price is outside the allowed category median range.",
                    "detail": {
                        "price_vnd": price,
                        "median_price_vnd": median,
                    },
                },
            ),
        )

    return ModerationDecision(
        status=ListingStatus.PUBLISHED,
        outcome=DecisionOutcome.APPROVED,
        reasons=(),
    )
