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
    cases = ["0.1", "0.2", "54.20", "1,234.5", "1234", "0", "", "abc", "1.234", "12,34", "-5", "99,999,999.99"]
    program = (
        f"const m = require({json.dumps(str(SCRIPT))});"
        f"const cases = {json.dumps(cases)};"
        "console.log(JSON.stringify({"
        "  parsed: cases.map(m.parseCents),"
        "  sum: m.parseCents('0.1') + m.parseCents('0.2'),"
        "  formatted: [0, 5, 5420, 123450, 9999999999, -525].map(m.formatCents)"
        "}));"
    )
    out = json.loads(subprocess.run(["node", "-e", program], capture_output=True, text=True, check=True).stdout)
    assert out["parsed"] == [10, 20, 5420, 123450, 123400, 0, None, None, None, None, None, 9999999999]
    assert out["sum"] == 30  # exact, unlike 0.1 + 0.2 in floating point
    assert out["formatted"] == ["0.00", "0.05", "54.20", "1,234.50", "99,999,999.99", "-5.25"]
