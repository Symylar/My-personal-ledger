"""The entry-form script: served, included, and its money maths is integer-exact.

DOM behaviour (add/remove lines, live totals) is checked by hand in a browser;
the form also works fully without JavaScript, which the other web tests cover.
"""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[2] / "src" / "ledger" / "web" / "static" / "entry_form.js"


def test_script_is_served(client):
    resp = client.get("/static/entry_form.js")
    assert resp.status_code == 200 and b"parseCents" in resp.data


def test_entry_form_includes_the_script(client):
    assert "entry_form.js" in client.get("/entries/new").get_data(as_text=True)


def test_other_pages_do_not_load_it(client):
    assert "entry_form.js" not in client.get("/accounts").get_data(as_text=True)


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js not installed")
def test_js_amount_maths_matches_python():
    cases = ["0.1", "0.2", "54.20", "1,234.5", "1234", "0", "", "abc", "1.234", "12,34", "-5", "99,999,999.99",
             "1,00,000", "12,34,567.50", "₹1,00,000", "₹ 54.20", "1,00,00", "123,45,678"]
    program = (
        f"const m = require({json.dumps(str(SCRIPT))});"
        f"const cases = {json.dumps(cases)};"
        "console.log(JSON.stringify({"
        "  parsed: cases.map(m.parseCents),"
        "  sum: m.parseCents('0.1') + m.parseCents('0.2'),"
        "  formatted: [0, 5, 5420, 123450, 9999999999, -525, 10000000].map(m.formatCents)"
        "}));"
    )
    out = json.loads(subprocess.run(["node", "-e", program], capture_output=True, text=True, encoding="utf-8", check=True).stdout)
    assert out["parsed"] == [10, 20, 5420, 123450, 123400, 0, None, None, None, None, None, 9999999999,
                             10000000, 123456750, 10000000, 5420, None, None]
    assert out["sum"] == 30  # exact, unlike 0.1 + 0.2 in floating point
    assert out["formatted"] == ["₹0.00", "₹0.05", "₹54.20", "₹1,234.50", "₹9,99,99,999.99", "-₹5.25",
                                "₹1,00,000.00"]
    # The same cases through Python give the same answers.
    from ledger.errors import InvalidAmountError
    from ledger.inr import format_inr, parse_inr_amount

    def py_parse(text):
        if not text.strip():
            return None
        try:
            value = parse_inr_amount(text)
        except InvalidAmountError:
            return None
        return value if value >= 0 else None  # the script has no negative amounts

    assert [py_parse(c) for c in cases] == out["parsed"]
    assert [format_inr(c) for c in [0, 5, 5420, 123450, 9999999999, -525, 10000000]] == out["formatted"]
