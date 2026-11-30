"""Exact fixed-scale Decimal values stored as SQLite integers."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation

from sqlalchemy import Integer
from sqlalchemy.types import TypeDecorator

from backend.app.money import _decimal_from_scaled_integer, _decimal_to_scaled_integer


class ScaledInteger(TypeDecorator[Decimal]):
    """Persist a finite fixed-scale Decimal as its integer minor units."""

    impl = Integer
    cache_ok = True
    scale = 0
    maximum = (1 << 63) - 1
    label = "value"

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        if isinstance(value, float):
            raise ValueError(f"{self.label} must not be supplied as a binary float.")
        try:
            decimal_value = value if isinstance(value, Decimal) else Decimal(str(value))
        except (InvalidOperation, TypeError, ValueError) as exc:
            raise ValueError(f"{self.label} must be a finite decimal value.") from exc
        if not decimal_value.is_finite():
            raise ValueError(f"{self.label} must be a finite decimal value.")
        return _decimal_to_scaled_integer(
            decimal_value,
            self.scale,
            self.label,
            maximum=self.maximum,
            allow_negative=True,
        )

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        return _decimal_from_scaled_integer(int(value), self.scale)


class MoneyCents(ScaledInteger):
    """Currency amount stored as integer lisente (two decimal places)."""

    cache_ok = True
    scale = 2
    label = "Money amount"


class QuantityMilli(ScaledInteger):
    """Inventory quantity stored as integer thousandths."""

    cache_ok = True
    scale = 3
    maximum = 99_999_999_999_999
    label = "Quantity"
