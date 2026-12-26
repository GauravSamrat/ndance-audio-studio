"""Errors raised by the Qt-free production document layer."""

from __future__ import annotations

from ..core.errors import ValidationError


class ProductionError(ValidationError):
    """A production document, template or command value is invalid."""
