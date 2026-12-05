from fastapi import APIRouter
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from listing_moderation.api.schemas import HealthResponse
from listing_moderation.infrastructure.health import database_is_ready


router = APIRouter(tags=["health"])


@router.get("/livez", response_model=HealthResponse)
async def liveness() -> HealthResponse:
    return HealthResponse(status="ok")


@router.get(
    "/readyz",
    response_model=HealthResponse,
    responses={503: {"description": "Service is not ready"}},
)
async def readiness() -> HealthResponse | JSONResponse:
    if await run_in_threadpool(database_is_ready):
        return HealthResponse(status="ok")
    return JSONResponse(status_code=503, content={"status": "not_ready"})

