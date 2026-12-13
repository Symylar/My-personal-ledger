"""`python -m ledger.web` serves the UI on 127.0.0.1 only."""

from ledger.web import create_app

create_app().run(host="127.0.0.1", port=5000, debug=False)
