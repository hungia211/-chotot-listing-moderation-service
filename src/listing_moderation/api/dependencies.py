from typing import Annotated

from fastapi import Depends

from listing_moderation.application.listings import ListingService
from listing_moderation.infrastructure.database.unit_of_work import (
    SqlAlchemyListingUnitOfWork,
)


def get_listing_service() -> ListingService:
    return ListingService(SqlAlchemyListingUnitOfWork)


ListingServiceDependency = Annotated[ListingService, Depends(get_listing_service)]

