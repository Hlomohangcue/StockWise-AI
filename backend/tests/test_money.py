from decimal import Decimal, ROUND_HALF_UP, localcontext

import pytest

from backend.app.money import (
    MAX_INT64,
    MAX_PRICE_CENTS,
    MAX_QUANTITY_MILLI,
    MonetaryRangeError,
    decimal_from_cents,
    line_total_cents,
    price_cents,
    quantity_milli,
    sale_total_cents,
)
from backend.app.scaled_types import MoneyCents, QuantityMilli


CENT = Decimal("0.01")


def _decimal_reference(quantity_milli: int, price_cents: int) -> int:
    quantity = Decimal(quantity_milli).scaleb(-3)
    price = Decimal(price_cents).scaleb(-2)
    return int((quantity * price).quantize(CENT, rounding=ROUND_HALF_UP) * 100)


def test_line_cents_matches_decimal_for_all_quantity_and_price_remainder_classes():
    # The exact rule depends on q_milli * price_cents modulo 1000. Exercise
    # every possible remainder pair, plus a nonzero quotient, systematically.
    for quantity_remainder in range(1000):
        quantity_milli_value = 1000 + quantity_remainder
        quantity = Decimal(quantity_milli_value).scaleb(-3)
        for price_cents_value in range(1000):
            price = Decimal(price_cents_value).scaleb(-2)
            actual = line_total_cents(quantity, price)
            assert actual == _decimal_reference(quantity_milli_value, price_cents_value)


@pytest.mark.parametrize(
    ("quantity", "price", "expected_cents"),
    [
        ("0.001", "4.99", 0),  # immediately below half a cent
        ("0.001", "5.00", 1),  # exact half-cent, ROUND_HALF_UP
        ("0.001", "5.01", 1),  # immediately above half a cent
        ("0.001", "0.01", 0),  # minimum nonzero values
        ("0.500", "2.01", 101),
    ],
)
def test_decimal_rounding_boundaries_and_minimum_values(quantity, price, expected_cents):
    assert line_total_cents(Decimal(quantity), Decimal(price)) == expected_cents


def test_maximum_quantity_and_maximum_price_are_supported_individually():
    maximum_quantity = Decimal(MAX_QUANTITY_MILLI).scaleb(-3)
    maximum_price = Decimal(MAX_PRICE_CENTS).scaleb(-2)
    assert line_total_cents(maximum_quantity, Decimal("0.01")) == _decimal_reference(
        MAX_QUANTITY_MILLI, 1
    )
    assert line_total_cents(Decimal("0.001"), maximum_price) == _decimal_reference(
        1, MAX_PRICE_CENTS
    )
    with pytest.raises(MonetaryRangeError, match="64-bit cent range"):
        line_total_cents(maximum_quantity, maximum_price)


def test_line_total_near_signed_64_bit_limit_and_first_overflow():
    price = MAX_PRICE_CENTS
    quantity_milli_value = (MAX_INT64 * 1000) // price
    while _decimal_reference(quantity_milli_value, price) > MAX_INT64:
        quantity_milli_value -= 1
    quantity = Decimal(quantity_milli_value).scaleb(-3)
    exact = line_total_cents(quantity, Decimal(price).scaleb(-2))
    assert exact <= MAX_INT64
    assert MAX_INT64 - exact < price

    with pytest.raises(MonetaryRangeError, match="64-bit cent range"):
        line_total_cents(Decimal(quantity_milli_value + 1).scaleb(-3), Decimal(price).scaleb(-2))


def test_sale_total_sums_individually_rounded_line_totals():
    lines = [(Decimal("0.001"), Decimal("2.49"))] * 3
    assert [line_total_cents(qty, price) for qty, price in lines] == [0, 0, 0]
    assert sale_total_cents(lines) == 0
    aggregate = (sum((qty * price for qty, price in lines), Decimal(0))).quantize(
        CENT, rounding=ROUND_HALF_UP
    )
    assert aggregate == Decimal("0.01")


@pytest.mark.parametrize(
    ("converter", "value", "label"),
    [
        (quantity_milli, Decimal("1." + "0" * 27 + "1"), "Quantity"),
        (price_cents, Decimal("1." + "0" * 27 + "1"), "Unit price"),
        (
            quantity_milli,
            Decimal("12345678901234567890." + "0" * 29 + "1"),
            "Quantity",
        ),
        (
            price_cents,
            Decimal("12345678901234567890." + "0" * 29 + "1"),
            "Unit price",
        ),
    ],
)
def test_shared_scalers_reject_long_coefficients_with_excess_precision(converter, value, label):
    with pytest.raises(ValueError, match=f"{label} has more than"):
        converter(value)


@pytest.mark.parametrize(
    ("scaled_type", "value", "label"),
    [
        (QuantityMilli, Decimal("1." + "0" * 27 + "1"), "Quantity"),
        (MoneyCents, Decimal("1." + "0" * 27 + "1"), "Money amount"),
        (
            QuantityMilli,
            Decimal("12345678901234567890." + "0" * 29 + "1"),
            "Quantity",
        ),
        (
            MoneyCents,
            Decimal("12345678901234567890." + "0" * 29 + "1"),
            "Money amount",
        ),
    ],
)
def test_scaled_type_bind_processors_reject_excess_precision(scaled_type, value, label):
    with pytest.raises(ValueError, match=f"{label} has more than"):
        scaled_type().process_bind_param(value, None)


@pytest.mark.parametrize("precision", [2, 7, 28, 60])
def test_precision_validation_is_independent_of_and_preserves_decimal_context(precision):
    excess = Decimal("1." + "0" * 27 + "1")
    with localcontext() as context:
        context.prec = precision
        original_flags = context.flags.copy()
        with pytest.raises(ValueError, match="more than"):
            quantity_milli(excess)
        with pytest.raises(ValueError, match="more than"):
            price_cents(excess)
        with pytest.raises(ValueError, match="more than"):
            QuantityMilli().process_bind_param(excess, None)
        with pytest.raises(ValueError, match="more than"):
            MoneyCents().process_bind_param(excess, None)

        assert quantity_milli(Decimal("1.234000")) == 1234
        assert price_cents(Decimal("1.2300")) == 123
        assert QuantityMilli().process_bind_param(Decimal("1.234"), None) == 1234
        assert MoneyCents().process_bind_param(Decimal("1.23"), None) == 123
        assert decimal_from_cents(MAX_INT64) == Decimal("92233720368547758.07")
        assert MoneyCents().process_result_value(MAX_INT64, None) == Decimal("92233720368547758.07")
        assert QuantityMilli().process_result_value(
            MAX_QUANTITY_MILLI, None
        ) == Decimal("99999999999.999")
        assert context.prec == precision
        assert context.flags == original_flags


def test_exact_scale_integer_trailing_zero_zero_and_boundary_values_remain_valid():
    assert quantity_milli(Decimal("12")) == 12_000
    assert quantity_milli(Decimal("1.234000")) == 1_234
    assert quantity_milli(Decimal("0E-100")) == 0
    assert quantity_milli(Decimal(MAX_QUANTITY_MILLI).scaleb(-3)) == MAX_QUANTITY_MILLI
    assert price_cents(Decimal("12")) == 1_200
    assert price_cents(Decimal("1.2300")) == 123
    assert price_cents(Decimal("0E-100")) == 0
    assert price_cents(Decimal(MAX_PRICE_CENTS).scaleb(-2)) == MAX_PRICE_CENTS

    assert QuantityMilli().process_bind_param(Decimal("0.001"), None) == 1
    assert QuantityMilli().process_bind_param(Decimal("0E-100"), None) == 0
    assert MoneyCents().process_bind_param(Decimal("0.01"), None) == 1
    assert MoneyCents().process_bind_param(Decimal("0E-100"), None) == 0


@pytest.mark.parametrize("value", [Decimal("NaN"), Decimal("Infinity"), Decimal("-Infinity")])
def test_shared_scalers_and_bind_processors_reject_non_finite_decimals(value):
    for converter in (quantity_milli, price_cents):
        with pytest.raises(ValueError, match="finite"):
            converter(value)
    for scaled_type in (QuantityMilli, MoneyCents):
        with pytest.raises(ValueError, match="finite"):
            scaled_type().process_bind_param(value, None)


def test_existing_invalid_type_contract_is_preserved():
    with pytest.raises(ValueError, match="Decimal"):
        quantity_milli(1.25)
    with pytest.raises(ValueError, match="binary float"):
        MoneyCents().process_bind_param(1.25, None)
