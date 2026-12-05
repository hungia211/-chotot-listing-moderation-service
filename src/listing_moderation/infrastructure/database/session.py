from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from listing_moderation.config import get_settings


engine = create_engine(
    get_settings().database_url,
    isolation_level="READ COMMITTED",
    pool_pre_ping=True,
)

SessionFactory = sessionmaker(
    bind=engine,
    class_=Session,
    autoflush=False,
    expire_on_commit=False,
)


@contextmanager
def session_scope() -> Iterator[Session]:
    """Provide one explicit transaction and always close the session."""

    with SessionFactory() as session, session.begin():
        yield session

