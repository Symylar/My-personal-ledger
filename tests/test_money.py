import pytest

from ledger.errors import InvalidAmountError
from ledger.money import format_amount, parse_amount, require_int_amount


@pytest.mark.parametrize(
    "text, expected",
    [
        ("12.34", 1234),
        ("12.3", 1230),
        ("12", 1200),
        ("0.01", 1),
        ("0", 0),
        ("  7.50 ", 750),
        ("1,234.56", 123456),
        ("1,234,567", 123456700),
        ("-5.25", -525),
    ],
)
def test_parse_amount(text, expected):
    assert parse_amount(text) == expected


def test_decimal_text_adds_exactly():
    # The classic float trap: 0.1 + 0.2 != 0.3. In minor units it is exact.
    assert parse_amount("0.10") + parse_amount("0.20") == parse_amount("0.30") == 30


@pytest.mark.parametrize(
    "text", ["1.234", "abc", "", "  ", "1.2.3", "12,34", "1,23,456", ".5", "5.", "1e3", "--1"]
)
def test_parse_amount_rejects_bad_text(text):
    with pytest.raises(InvalidAmountError):
        parse_amount(text)


@pytest.mark.parametrize("value", [12.34, 1234, None, True])
def test_parse_amount_requires_text(value):
    with pytest.raises(InvalidAmountError):
        parse_amount(value)


@pytest.mark.parametrize(
    "minor, expected",
    [(1234, "12.34"), (5, "0.05"), (0, "0.00"), (100, "1.00"), (-525, "-5.25"), (123456789, "1234567.89")],
)
def test_format_amount(minor, expected):
    assert format_amount(minor) == expected


def test_format_amount_with_thousands():
    assert format_amount(123456789, thousands=True) == "1,234,567.89"
    assert format_amount(-100000, thousands=True) == "-1,000.00"


@pytest.mark.parametrize("value", [12.34, 12.0, True, False, "1234", None])
def test_format_amount_rejects_non_integers(value):
    with pytest.raises(InvalidAmountError):
        format_amount(value)


@pytest.mark.parametrize("minor", [0, 1, 99, 100, 1234, 123456789, -1, -987654])
def test_round_trip(minor):
    assert parse_amount(format_amount(minor)) == minor
    assert parse_amount(format_amount(minor, thousands=True)) == minor


def test_require_int_amount_rejects_bool_and_float():
    assert require_int_amount(5) == 5
    for bad in (True, 5.0):
        with pytest.raises(InvalidAmountError):
            require_int_amount(bad)
