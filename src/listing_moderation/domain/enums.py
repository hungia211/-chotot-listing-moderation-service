from enum import StrEnum


class ListingStatus(StrEnum):
    PENDING = "pending"
    AUTO_APPROVED = "auto_approved"
    AUTO_REJECTED = "auto_rejected"
    NEEDS_HUMAN = "needs_human"
    PUBLISHED = "published"
    REJECTED = "rejected"
    EXPIRED = "expired"


class DecisionOutcome(StrEnum):
    APPROVED = "approved"
    REJECTED = "rejected"
    ESCALATED = "escalated"


class JobState(StrEnum):
    QUEUED = "queued"
    LEASED = "leased"
    RETRY = "retry"
    COMPLETED = "completed"
    FAILED = "failed"

