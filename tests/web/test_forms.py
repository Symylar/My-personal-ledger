from werkzeug.datastructures import MultiDict

from ledger.entries import Line
from ledger.web.forms import parse_entry_form, typed_totals


def _form(rows, date="2026-12-12", description="Groceries"):
    data = MultiDict([("date", date), ("description", description)])
    for account_id, debit, credit in rows:
        data.add("account_id", account_id)
        data.add("debit", debit)
        data.add("credit", credit)
    return data


def test_valid_form_gives_lines():
    f = parse_entry_form(_form([("6", "54.20", ""), ("1", "", "54.20")]))
    assert f.ok
    assert f.lines == [Line(6, debit=5420), Line(1, credit=5420)]
    assert f.date == "2026-12-12"


def test_blank_rows_are_ignored_but_kept_for_display():
    f = parse_entry_form(_form([("6", "1", ""), ("", "", ""), ("1", "", "1"), ("", " ", "")]))
    assert f.ok and len(f.lines) == 2 and len(f.rows) == 4


def test_both_sides_on_one_row():
    f = parse_entry_form(_form([("6", "1", "1"), ("1", "", "1")]))
    assert f.row_error(0) == "Fill in Debit or Credit, not both." and f.lines == []


def test_neither_side_on_a_row_with_an_account():
    f = parse_entry_form(_form([("6", "", ""), ("1", "", "1")]))
    assert f.row_error(0) == "Enter an amount in Debit or Credit."


def test_amount_without_account():
    f = parse_entry_form(_form([("", "5", ""), ("1", "", "5")]))
    assert f.row_error(0) == "Choose an account."


def test_bad_amounts():
    f = parse_entry_form(_form([("6", "1.234", ""), ("1", "", "abc"), ("2", "0", ""), ("3", "", "-5")]))
    assert "isn't a valid amount" in f.row_error(0)
    assert "isn't a valid amount" in f.row_error(1)
    assert f.row_error(2) == "Amounts must be more than zero."
    assert f.row_error(3) == "Amounts must be more than zero."


def test_never_parses_amounts_as_floats():
    # 0.1 + 0.2 as floats is 0.30000000000000004; as text -> cents it is exact.
    f = parse_entry_form(_form([("6", "0.1", ""), ("7", "0.2", ""), ("1", "", "0.3")]))
    assert sum(l.debit for l in f.lines) == sum(l.credit for l in f.lines) == 30


def test_bad_date_and_missing_description():
    f = parse_entry_form(_form([("6", "1", ""), ("1", "", "1")], date="12/12/2026", description=" "))
    assert f.errors["date"] == "Enter a date as YYYY-MM-DD."
    assert f.errors["description"] == "Enter a description."
    assert f.lines == []


def test_no_lines_at_all():
    f = parse_entry_form(_form([("", "", ""), ("", "", "")]))
    assert f.errors == {"form": "Add at least one line."}


def test_unbalanced_lines_still_parse():
    # Balance is checked when posting, not when parsing (drafts may be unbalanced).
    f = parse_entry_form(_form([("6", "50", ""), ("1", "", "45")]))
    assert f.ok and len(f.lines) == 2


def test_typed_totals_ignore_bad_values():
    rows = [{"account_id": "", "debit": "10", "credit": ""}, {"account_id": "", "debit": "x", "credit": "2.50"}]
    assert typed_totals(rows) == (1000, 250)


def test_indian_grouping_and_rupee_sign_accepted():
    f = parse_entry_form(_form([("6", "₹1,00,000", ""), ("1", "", "100,000.00")]))
    assert f.ok
    assert f.lines == [Line(6, debit=10000000), Line(1, credit=10000000)]
    assert typed_totals(f.rows) == (10000000, 10000000)


def test_badly_grouped_amount_is_explained():
    f = parse_entry_form(_form([("6", "1,00,00", ""), ("1", "", "1")]))
    assert "1,00,000" in f.row_error(0)
