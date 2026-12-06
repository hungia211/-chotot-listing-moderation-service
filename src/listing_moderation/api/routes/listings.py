from typing import Annotated

from fastapi import APIRouter, Header, Query, Response, status as http_status

from listing_moderation.api.dependencies import ListingServiceDependency
from listing_moderation.api.schemas import (
    ErrorResponse,
    HumanDecisionRequest,
    ListingAccepted,
    ListingListResponse,
    ListingRequest,
    ListingResponse,
)
from listing_moderation.domain.enums import ListingStatus
from listing_moderation.domain.listings import ListingInput


router = APIRouter(prefix="/v1/listings", tags=["listings"])


@router.post(
    "",
    response_model=ListingAccepted,
    status_code=http_status.HTTP_202_ACCEPTED,
    responses={
        200: {"model": ListingAccepted, "description": "Idempotent replay"},
        400: {"model": ErrorResponse, "description": "Invalid request"},
        409: {"model": ErrorResponse, "description": "Idempotency conflict"},
        422: {"model": ErrorResponse, "description": "Unknown reference"},
    },
)
def submit_listing(
    request: ListingRequest,
    response: Response,
    service: ListingServiceDependency,
    idempotency_key: Annotated[
        str | None,
        Header(alias="Idempotency-Key", min_length=1, max_length=255),
    ] = None,
) -> ListingAccepted:
    result = service.submit(
        ListingInput(
            seller_id=request.seller_id,
            title=request.title,
            description=request.description,
            price_vnd=request.price_vnd,
            category_id=request.category_id,
        ),
        idempotency_key,
    )
    response.status_code = (
        http_status.HTTP_202_ACCEPTED if result.created else http_status.HTTP_200_OK
    )
    return ListingAccepted(id=result.listing_id, status=result.status)


@router.get("", response_model=ListingListResponse, response_model_exclude_none=True)
def list_listings(
    service: ListingServiceDependency,
    seller_id: Annotated[str | None, Query()] = None,
    status: Annotated[ListingStatus | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> ListingListResponse:
    listings = service.list(seller_id=seller_id, status=status, limit=limit)
    return ListingListResponse(
        items=[ListingResponse.from_snapshot(listing) for listing in listings]
    )


@router.post(
    "/{id}/decision",
    response_model=ListingResponse,
    response_model_exclude_none=True,
    responses={
        400: {"model": ErrorResponse, "description": "Invalid request"},
        404: {"model": ErrorResponse, "description": "Listing not found"},
        409: {
            "model": ErrorResponse,
            "description": "Listing is not awaiting human review",
        },
    },
)
def decide_listing(
    id: str,
    request: HumanDecisionRequest,
    service: ListingServiceDependency,
) -> ListingResponse:
    return ListingResponse.from_snapshot(
        service.decide_human(
            id,
            decision=request.decision,
            moderator_id=request.moderator_id,
            note=request.note,
        )
    )


@router.get(
    "/{id}",
    response_model=ListingResponse,
    response_model_exclude_none=True,
    responses={404: {"model": ErrorResponse, "description": "Listing not found"}},
)
def get_listing(
    id: str, service: ListingServiceDependency
) -> ListingResponse:
    return ListingResponse.from_snapshot(service.get(id))

