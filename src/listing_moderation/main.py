from fastapi import FastAPI

from listing_moderation.api.routes.health import router as health_router


def create_app() -> FastAPI:
    app = FastAPI(
        title="Listing Moderation Service",
        version="1.0.0",
    )
    app.include_router(health_router)
    return app


app = create_app()

