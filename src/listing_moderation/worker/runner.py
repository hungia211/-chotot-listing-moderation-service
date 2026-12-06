import logging
import os
import signal
import socket
from threading import Event
from types import FrameType
from uuid import uuid4

from listing_moderation.application.moderation import ModerationService
from listing_moderation.config import get_settings
from listing_moderation.infrastructure.database.session import engine
from listing_moderation.infrastructure.database.unit_of_work import (
    SqlAlchemyModerationUnitOfWork,
)


logger = logging.getLogger(__name__)


def run() -> None:
    """Poll and process durable moderation work until shutdown is requested."""

    settings = get_settings()
    stop_event = Event()

    def request_stop(_signum: int, _frame: FrameType | None) -> None:
        logger.info("worker shutdown requested")
        stop_event.set()

    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)

    worker_id = f"{socket.gethostname()}:{os.getpid()}:{uuid4()}"
    service = ModerationService(SqlAlchemyModerationUnitOfWork)
    logger.info("moderation worker started worker=%s", worker_id)
    while not stop_event.is_set():
        processed = service.run_once(worker_id)
        if not processed:
            stop_event.wait(settings.poll_interval_seconds)

    engine.dispose()
    logger.info("moderation worker stopped worker=%s", worker_id)

