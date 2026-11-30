"""Exact LSL fixed-point conversion and overflow-safe line calculations."""

from decimal import Decimal, InvalidOperation


MAX_INT64 = (1 << 63) - 1
MAX_PRICE_CENTS = 999_999_999_999  # Existing NUMERIC(12, 2) API range.
MAX_QUANTITY_MILLI = 99_999_999_999_999  # Existing NUMERIC(14, 3) API range.


class MonetaryRangeError(ValueError):
    """A cent value or exact line calculation exceeds the supported range."""


def _decimal_to_scaled_integer(
    value: Decimal,
    scale: int,
    label: str,
    *,
    maximum: int = MAX_INT64,
    allow_negative: bool = False,
) -> int:
    """Convert a Decimal tuple exactly, without using the active context."""
    if not isinstance(value, Decimal) or not value.is_finite():
        raise ValueError(f"{label} must be a finite nonnegative Decimal.")

    sign, digits, exponent = value.as_tuple()
    if sign and any(digits) and not allow_negative:
        raise ValueError(f"{label} must be a finite nonnegative Decimal.")

    # Decimal.as_tuple() exposes the coefficient and exponent without applying
    # the caller's precision, rounding mode, or signal settings.
    if not any(digits):
        return 0

    shift = exponent + scale
    if shift < 0:
        discarded = -shift
        if discarded >= len(digits) or any(digits[-discarded:]):
            raise ValueError(f"{label} has more than {scale} decimal places.")
        digits = digits[:-discarded]
        shift = 0

    significant_digits = digits
    while significant_digits and significant_digits[0] == 0:
        significant_digits = significant_digits[1:]
    if not significant_digits:
        return 0

    # Bound the conversion before constructing a potentially enormous integer
    # from a Decimal with an extreme positive exponent.
    if len(significant_digits) + shift > len(str(maximum)):
        raise ValueError(f"{label} is outside the supported range.")

    integral = int("".join(str(digit) for digit in significant_digits)) * (10**shift)
    if integral > maximum:
        raise ValueError(f"{label} is outside the supported range.")
    return -integral if sign else integral


def _positive_scaled_integer(value: Decimal, scale: int, label: str, maximum: int) -> int:
    if not isinstance(value, Decimal) or not value.is_finite() or value < 0:
        raise ValueError(f"{label} must be a finite nonnegative Decimal.")
    return _decimal_to_scaled_integer(value, scale, label, maximum=maximum)


def _decimal_from_scaled_integer(value: int, scale: int) -> Decimal:
    """Build a fixed-scale Decimal directly, without context-sensitive math."""
    sign = 1 if value < 0 else 0
    digits = tuple(int(digit) for digit in str(abs(value)))
    return Decimal((sign, digits, -scale))


def quantity_milli(quantity: Decimal) -> int:
    return _positive_scaled_integer(quantity, 3, "Quantity", MAX_QUANTITY_MILLI)


def price_cents(unit_price: Decimal) -> int:
    return _positive_scaled_integer(unit_price, 2, "Unit price", MAX_PRICE_CENTS)


def line_total_cents(quantity: Decimal, unit_price: Decimal) -> int:
    """Return Decimal ROUND_HALF_UP line cents without overflowing int64.

    For q thousandths and p cents, cents = round_half_up(q*p/1000).
    Split q into 1000*a+r, so a*p is the final-scale term and r*p is
    bounded by 999 * MAX_PRICE_CENTS. Check the final range before a*p.
    """
    quantity_units = quantity_milli(quantity)
    unit_cents = price_cents(unit_price)
    quotient, remainder = divmod(quantity_units, 1000)
    remainder_cents = (remainder * unit_cents + 500) // 1000
    if unit_cents and quotient > (MAX_INT64 - remainder_cents) // unit_cents:
        raise MonetaryRangeError("Sale line total exceeds the supported 64-bit cent range.")
    total = quotient * unit_cents + remainder_cents
    if total > MAX_INT64:
        raise MonetaryRangeError("Sale line total exceeds the supported 64-bit cent range.")
    return total


def sale_total_cents(lines: list[tuple[Decimal, Decimal]]) -> int:
    total = 0
    for quantity, unit_price in lines:
        total += line_total_cents(quantity, unit_price)
        if total > MAX_INT64:
            raise MonetaryRangeError("Sale total exceeds the supported 64-bit cent range.")
    return total


def decimal_from_cents(cents: int) -> Decimal:
    if not isinstance(cents, int) or cents < 0 or cents > MAX_INT64:
        raise MonetaryRangeError("Money value is outside the supported 64-bit cent range.")
    return _decimal_from_scaled_integer(cents, 2)


def cents_from_decimal(value: Decimal) -> int:
    try:
        cents = _decimal_to_scaled_integer(value, 2, "Money amount", maximum=MAX_INT64)
    except (InvalidOperation, ValueError) as exc:
        raise MonetaryRangeError(str(exc)) from exc
    return cents
