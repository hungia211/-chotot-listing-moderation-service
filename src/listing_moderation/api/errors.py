from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from listing_moderation.domain.errors import (
    HumanDecisionConflictError,
    IdempotencyConflictError,
    ListingNotFoundError,
    UnknownReferenceError,
)


def _error(status_code: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={"error": {"code": code, "message": message}},
    )


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(
        _request: Request, exception: RequestValidationError
    ) -> JSONResponse:
        first_error = exception.errors()[0] if exception.errors() else {}
        location = ".".join(str(part) for part in first_error.get("loc", ()))
        detail = str(first_error.get("msg", "invalid request"))
        message = f"{location}: {detail}" if location else detail
        return _error(400, "invalid_request", message)

    @app.exception_handler(UnknownReferenceError)
    async def unknown_reference_handler(
        _request: Request, exception: UnknownReferenceError
    ) -> JSONResponse:
        return _error(
            422,
            "unknown_reference",
            f"Referenced {exception.reference_type} does not exist: {exception.value}",
        )

    @app.exception_handler(IdempotencyConflictError)
    async def idempotency_conflict_handler(
        _request: Request, _exception: IdempotencyConflictError
    ) -> JSONResponse:
        return _error(
            409,
            "idempotency_conflict",
            "Idempotency-Key was already used with a different request body",
        )

    @app.exception_handler(ListingNotFoundError)
    async def listing_not_found_handler(
        _request: Request, _exception: ListingNotFoundError
    ) -> JSONResponse:
        return _error(404, "listing_not_found", "Listing does not exist")

    @app.exception_handler(HumanDecisionConflictError)
    async def human_decision_conflict_handler(
        _request: Request, _exception: HumanDecisionConflictError
    ) -> JSONResponse:
        return _error(
            409,
            "listing_not_awaiting_human",
            "Listing is not awaiting human review",
        )

