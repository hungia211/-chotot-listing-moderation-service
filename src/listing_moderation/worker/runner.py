import logging
import signal
from threading import Event
from types import FrameType

from sqlalchemy import text

from listing_moderation.config import get_settings
from listing_moderation.infrastructure.database.session import engine


logger = logging.getLogger(__name__)


def run() -> None:
    """Run the Sprint 3 worker shell without claiming moderation jobs."""

    settings = get_settings()
    stop_event = Event()

    def request_stop(_signum: int, _frame: FrameType | None) -> None:
        logger.info("worker shutdown requested")
        stop_event.set()

    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)

    with engine.connect() as connection:
        connection.execute(text("SELECT 1"))

    logger.info(
        "worker initialized; moderation processing is not implemented in Sprint 3"
    )
    while not stop_event.wait(settings.poll_interval_seconds):
        pass

    engine.dispose()
    logger.info("worker stopped")

