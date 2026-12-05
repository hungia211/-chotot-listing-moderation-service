class DomainError(Exception):
    """Base class for expected business errors."""


class UnknownReferenceError(DomainError):
    def __init__(self, reference_type: str, value: str) -> None:
        self.reference_type = reference_type
        self.value = value
        super().__init__(f"unknown {reference_type}: {value}")


class IdempotencyConflictError(DomainError):
    def __init__(self, key: str) -> None:
        self.key = key
        super().__init__("idempotency key was already used with a different request")


class ListingNotFoundError(DomainError):
    def __init__(self, listing_id: str) -> None:
        self.listing_id = listing_id
        super().__init__(f"listing not found: {listing_id}")

