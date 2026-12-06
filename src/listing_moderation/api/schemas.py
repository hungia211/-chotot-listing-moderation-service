from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from listing_moderation.domain.enums import DecisionOutcome, ListingStatus
from listing_moderation.domain.listings import ListingSnapshot


class HealthResponse(BaseModel):
    status: str


class ListingRequest(BaseModel):
    seller_id: str
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(max_length=5000)
    price_vnd: int = Field(ge=0)
    category_id: str

    model_config = ConfigDict(extra="ignore")


class ListingAccepted(BaseModel):
    id: str
    status: ListingStatus


class HumanDecisionRequest(BaseModel):
    decision: Literal["approve", "reject"]
    moderator_id: str
    note: str | None = None

    model_config = ConfigDict(extra="ignore")


class ReasonResponse(BaseModel):
    rule_id: str
    message: str
    detail: dict[str, object] | None = None


class DecisionResponse(BaseModel):
    outcome: DecisionOutcome
    reasons: list[ReasonResponse]


class ListingResponse(BaseModel):
    id: str
    seller_id: str
    title: str
    description: str
    price_vnd: int
    category_id: str
    status: ListingStatus
    created_at: datetime
    decided_at: datetime | None = None
    decision: DecisionResponse | None = None

    @classmethod
    def from_snapshot(cls, listing: ListingSnapshot) -> "ListingResponse":
        decision = None
        if listing.decision_outcome is not None:
            decision = DecisionResponse(
                outcome=DecisionOutcome(listing.decision_outcome),
                reasons=[
                    ReasonResponse.model_validate(reason)
                    for reason in listing.decision_reasons
                ],
            )
        return cls(
            id=listing.id,
            seller_id=listing.seller_id,
            title=listing.title,
            description=listing.description,
            price_vnd=listing.price_vnd,
            category_id=listing.category_id,
            status=listing.status,
            created_at=listing.created_at,
            decided_at=listing.decided_at,
            decision=decision,
        )


class ListingListResponse(BaseModel):
    items: list[ListingResponse]


class ErrorDetail(BaseModel):
    code: str
    message: str


class ErrorResponse(BaseModel):
    error: ErrorDetail

