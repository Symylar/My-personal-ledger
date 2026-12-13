"""Rupee display and Indian digit grouping (ledger.inr)."""

import pytest

from ledger.errors import InvalidAmountError
from ledger.inr import format_inr, group_indian, parse_inr_amount


@pytest.mark.parametrize(
    "text, paise",
    [
        ("1,00,000", 10000000),
        ("10,00,000", 100000000),
        ("12,34,567.50", 123456750),
        ("1,23,45,678.9", 1234567890),
        ("100,000", 10000000),  # Western grouping still works
        ("1,000", 100000),
        ("100000", 10000000),
        ("54.20", 5420),
        ("₹500", 50000),
        ("₹ 1,00,000", 10000000),
        ("  ₹54.20  ", 5420),
    ],
)
def test_parses_indian_and_western_grouping(text, paise):
    assert parse_inr_amount(text) == paise


@pytest.mark.parametrize(
    "text",
    ["1,00,00", "123,45,678", "1,0,000", ",100", "1,00,000.123", "₹", "", "abc", "12.5.0", "₹₹5", "5₹"],
)
def test_rejects_badly_grouped_or_invalid_text(text):
    with pytest.raises(InvalidAmountError, match="not a valid amount"):
        parse_inr_amount(text)


@pytest.mark.parametrize("value", [500, 5.0, None, b"500"])
def test_rejects_non_text(value):
    with pytest.raises(InvalidAmountError):
        parse_inr_amount(value)


def test_error_message_quotes_what_was_typed():
    with pytest.raises(InvalidAmountError, match=r"'₹1,00,00'"):
        parse_inr_amount("₹1,00,00")


@pytest.mark.parametrize(
    "whole, text",
    [(0, "0"), (999, "999"), (1000, "1,000"), (99999, "99,999"), (100000, "1,00,000"),
     (1234567, "12,34,567"), (123456789, "12,34,56,789")],
)
def test_group_indian(whole, text):
    assert group_indian(whole) == text


def test_format_inr():
    assert format_inr(10000000) == "₹1,00,000.00"
    assert format_inr(5) == "₹0.05"
    assert format_inr(-50000) == "-₹500.00"
    assert format_inr(123456789, symbol=False) == "12,34,567.89"


@pytest.mark.parametrize("value", [1.5, True, "100"])
def test_format_inr_needs_an_int(value):
    with pytest.raises(InvalidAmountError):
        format_inr(value)


@pytest.mark.parametrize("paise", [0, 1, 99, 100, 5420, 10000000, 123456789, 10**15])
def test_round_trip(paise):
    assert parse_inr_amount(format_inr(paise)) == paise
