"""Domain exceptions. Adapters translate storage errors into these."""

from __future__ import annotations


class BlokkolError(Exception):
    """Base class for every error the core raises on purpose."""


class ValidationError(BlokkolError):
    """The caller supplied data that breaks a domain rule."""


class NotFoundError(BlokkolError):
    """A referenced entity does not exist (or is soft-deleted)."""


class ConstraintViolation(BlokkolError):
    """The storage layer rejected a write (translated ``IntegrityError``)."""


class UnitMismatchError(ValidationError):
    """An item's unit is not in the same family as its product's base unit."""


class ReconciliationError(BlokkolError):
    """Items plus adjustment do not agree with the transaction amount.

    ``difference_minor`` is ``amount - adjustment - sum(items)``: positive when
    under-allocated, negative when items exceed the amount.
    """

    def __init__(self, message: str, difference_minor: int) -> None:
        super().__init__(message)
        self.difference_minor = difference_minor
