"""Offset paging shared by every list query."""

from dataclasses import dataclass

DEFAULT_LIMIT = 50
MAX_LIMIT = 200


@dataclass(frozen=True, slots=True)
class Page[T]:
    items: list[T]
    total: int
    limit: int
    offset: int


def clamp(limit: int | None, offset: int | None) -> tuple[int, int]:
    """A limit between 1 and 200 (default 50) and a non-negative offset."""
    effective = DEFAULT_LIMIT if limit is None else max(1, min(MAX_LIMIT, limit))
    return effective, max(0, offset or 0)
