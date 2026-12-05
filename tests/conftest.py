from collections.abc import Iterator

import pytest
from sqlalchemy import delete

from listing_moderation.infrastructure.database.models import Listing
from listing_moderation.infrastructure.database.session import session_scope


def _delete_test_listings() -> None:
    with session_scope() as session:
        session.execute(delete(Listing))


@pytest.fixture(autouse=True)
def clean_listing_data() -> Iterator[None]:
    _delete_test_listings()
    yield
    _delete_test_listings()

