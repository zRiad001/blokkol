"""What a view needs from the app shell. Views never touch ``ft.Page`` directly,
so they can be exercised in tests with a fake host."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Protocol

from blokkol.bootstrap import Services
from blokkol.core.domain.money import format_minor


class Host(Protocol):
    def update(self) -> None:
        """Re-render the page after a control changed."""
        ...

    def toast(self, message: str, *, error: bool = False) -> None: ...

    def confirm(self, title: str, message: str, on_yes: Callable[[], None]) -> None: ...

    def navigate(self, screen: str, **params: Any) -> None: ...


class Formatter:
    """Money formatting with per-currency exponents looked up once."""

    def __init__(self, services: Services) -> None:
        self._exponents = {c.code: c.exponent for c in services.catalog.list_currencies()}

    def exponent(self, currency: str) -> int:
        return self._exponents[currency]

    def money(self, minor: int, currency: str) -> str:
        return format_minor(minor, self._exponents[currency], currency)
