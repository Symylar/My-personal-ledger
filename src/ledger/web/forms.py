"""Parse the journal-entry form into Line objects, collecting friendly errors.

Pure functions: they take the submitted form (a MultiDict) and never touch
the database, so they are easy to unit test.
"""

from dataclasses import dataclass, field

from ledger.entries import Line, iso_date
from ledger.errors import InvalidAmountError, LedgerError
from ledger.inr import parse_inr_amount


def blank_row() -> dict:
    return {"account_id": "", "debit": "", "credit": ""}


@dataclass
class EntryForm:
    date: str = ""
    description: str = ""
    rows: list[dict] = field(default_factory=list)  # exactly as typed, for re-display
    lines: list[Line] = field(default_factory=list)  # only when there are no errors
    errors: dict = field(default_factory=dict)  # keys: date, description, form, rows {index: msg}

    @property
    def ok(self) -> bool:
        return not self.errors

    def row_error(self, index: int) -> str | None:
        return self.errors.get("rows", {}).get(index)


def _is_blank(row: dict) -> bool:
    return not any(value.strip() for value in row.values())


def _parse_row(row: dict) -> Line:
    account_text = row["account_id"].strip()
    if not account_text.isdigit():
        raise LedgerError("Choose an account.")
    debit_text, credit_text = row["debit"].strip(), row["credit"].strip()
    if debit_text and credit_text:
        raise LedgerError("Fill in Debit or Credit, not both.")
    if not debit_text and not credit_text:
        raise LedgerError("Enter an amount in Debit or Credit.")
    try:
        amount = parse_inr_amount(debit_text or credit_text)
    except InvalidAmountError:
        raise LedgerError(
            f"“{debit_text or credit_text}” isn't a valid amount. Use digits with up to 2 decimals, like 54.20 or 1,00,000."
        ) from None
    if amount <= 0:
        raise LedgerError("Amounts must be more than zero.")
    side = "debit" if debit_text else "credit"
    return Line(int(account_text), **{side: amount})


def parse_entry_form(form) -> EntryForm:
    """Read date, description and the account_id/debit/credit rows."""
    result = EntryForm(date=form.get("date", "").strip(), description=form.get("description", ""))
    columns = [form.getlist(name) for name in ("account_id", "debit", "credit")]
    for i in range(max((len(c) for c in columns), default=0)):
        result.rows.append(
            {name: (col[i] if i < len(col) else "") for name, col in zip(("account_id", "debit", "credit"), columns)}
        )

    try:
        result.date = iso_date(result.date)
    except LedgerError:
        result.errors["date"] = "Enter a date as YYYY-MM-DD."
    if not result.description.strip():
        result.errors["description"] = "Enter a description."

    lines, row_errors = [], {}
    for i, row in enumerate(result.rows):
        if _is_blank(row):
            continue
        try:
            lines.append(_parse_row(row))
        except LedgerError as err:
            row_errors[i] = str(err)
    if row_errors:
        result.errors["rows"] = row_errors
    if not result.errors and not lines:
        result.errors["form"] = "Add at least one line."
    if result.ok:
        result.lines = lines
    return result


def typed_totals(rows: list[dict]) -> tuple[int, int]:
    """Debit and credit totals of the amounts that parse; others are ignored."""
    totals = {"debit": 0, "credit": 0}
    for row in rows:
        for side in totals:
            try:
                totals[side] += max(parse_inr_amount(row[side]), 0) if row[side].strip() else 0
            except InvalidAmountError:
                pass
    return totals["debit"], totals["credit"]
