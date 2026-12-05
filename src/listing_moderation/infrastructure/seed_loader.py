import json
import logging
from pathlib import Path
from typing import Any

from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from listing_moderation.config import get_settings
from listing_moderation.infrastructure.database.models import (
    BannedKeyword,
    Category,
    Seller,
)
from listing_moderation.infrastructure.database.session import session_scope


logger = logging.getLogger(__name__)


def _read_json_array(path: Path) -> list[Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError(f"seed file must contain a JSON array: {path}")
    return data


def load_seed_data(session: Session, seed_dir: Path) -> dict[str, int]:
    """Upsert the supplied seed data without creating duplicate rows."""

    sellers = _read_json_array(seed_dir / "sellers.json")
    categories = _read_json_array(seed_dir / "categories.json")
    keywords = _read_json_array(seed_dir / "banned_keywords.json")

    seller_insert = insert(Seller).values(sellers)
    session.execute(
        seller_insert.on_conflict_do_update(
            index_elements=[Seller.id],
            set_={
                "name": seller_insert.excluded.name,
                "trust_score": seller_insert.excluded.trust_score,
                "verified": seller_insert.excluded.verified,
                "note": seller_insert.excluded.note,
                "loaded_at": func.now(),
            },
        )
    )

    category_insert = insert(Category).values(categories)
    session.execute(
        category_insert.on_conflict_do_update(
            index_elements=[Category.id],
            set_={
                "name": category_insert.excluded.name,
                "median_price_vnd": category_insert.excluded.median_price_vnd,
                "loaded_at": func.now(),
            },
        )
    )

    keyword_rows = [{"term": keyword} for keyword in keywords]
    session.execute(
        insert(BannedKeyword)
        .values(keyword_rows)
        .on_conflict_do_nothing(index_elements=[BannedKeyword.term])
    )

    return {
        "sellers": len(sellers),
        "categories": len(categories),
        "banned_keywords": len(keywords),
    }


def main() -> None:
    settings = get_settings()
    logging.basicConfig(
        level=settings.log_level,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    with session_scope() as session:
        counts = load_seed_data(session, settings.seed_dir)
    logger.info("seed data loaded", extra={"seed_counts": counts})


if __name__ == "__main__":
    main()

