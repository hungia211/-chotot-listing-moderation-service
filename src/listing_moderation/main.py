from fastapi import FastAPI

from listing_moderation.api.errors import install_error_handlers
from listing_moderation.api.routes.health import router as health_router
from listing_moderation.api.routes.listings import router as listings_router


def create_app() -> FastAPI:
    app = FastAPI(
        title="Listing Moderation Service",
        version="1.0.0",
    )
    install_error_handlers(app)
    app.include_router(health_router)
    app.include_router(listings_router)
    return app


app = create_app()

