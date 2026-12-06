import logging

from listing_moderation.application.ports import ModerationUnitOfWorkFactory
from listing_moderation.domain.errors import StaleWorkerError
from listing_moderation.domain.moderation import (
    JobLease,
    decide_moderation,
    first_banned_match,
)


logger = logging.getLogger(__name__)


class ModerationService:
    def __init__(self, unit_of_work_factory: ModerationUnitOfWorkFactory) -> None:
        self._unit_of_work_factory = unit_of_work_factory

    def claim_next(self, worker_id: str) -> JobLease | None:
        with self._unit_of_work_factory() as unit_of_work:
            lease = unit_of_work.moderation.claim_next(worker_id=worker_id)
            unit_of_work.commit()
            return lease

    def process(self, lease: JobLease) -> None:
        with self._unit_of_work_factory() as unit_of_work:
            facts = unit_of_work.moderation.load_locked_facts(lease)
            banned = first_banned_match(
                facts.listing.title,
                facts.listing.description,
                facts.banned_terms,
            )
            if banned is not None:
                duplicate_exists = unit_of_work.moderation.has_duplicate(facts)
            else:
                duplicate_exists = unit_of_work.moderation.claim_duplicate(facts)

            decision = decide_moderation(
                facts,
                duplicate_exists=duplicate_exists,
            )
            unit_of_work.moderation.apply_decision(facts, decision)
            if not unit_of_work.moderation.complete_job(lease):
                raise StaleWorkerError("lease expired before job completion")
            unit_of_work.commit()

    def record_failure(self, lease: JobLease, error: BaseException) -> bool:
        with self._unit_of_work_factory() as unit_of_work:
            recorded = unit_of_work.moderation.record_failure(lease, str(error))
            unit_of_work.commit()
            return recorded

    def run_once(self, worker_id: str) -> bool:
        lease = self.claim_next(worker_id)
        if lease is None:
            return False

        try:
            self.process(lease)
        except StaleWorkerError:
            logger.info(
                "stale moderation attempt ignored job=%s attempt=%s",
                lease.job_id,
                lease.attempt,
            )
        except Exception as error:
            recorded = self.record_failure(lease, error)
            logger.exception(
                "moderation attempt failed job=%s attempt=%s recorded=%s",
                lease.job_id,
                lease.attempt,
                recorded,
            )
        return True
