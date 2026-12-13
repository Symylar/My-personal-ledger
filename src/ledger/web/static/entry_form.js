/* Entry form helpers: add/remove lines, live totals, one side per line.
 *
 * Progressive enhancement only: the form works without this script, and the
 * server re-checks everything. Amounts are parsed to integer cents with string
 * arithmetic, never floating point (0.1 + 0.2 must be exactly 0.30).
 */
(function () {
  "use strict";

  // Plain, Western (100,000) or Indian (1,00,000) grouping; same rules as parse_inr_amount.
  var RUPEE = "\u20B9"; // the rupee sign, escaped so the file stays plain ASCII
  var AMOUNT_RE = /^(?:\d{1,3}(?:,\d{3})+|\d{1,2}(?:,\d{2})+,\d{3}|\d+)(?:\.\d{1,2})?$/;

  /** "1,234.5" or "1,00,000" (optionally after the rupee sign) -> integer paise; returns null for blank or invalid text. */
  function parseCents(text) {
    var s = String(text || "").trim();
    if (s.charAt(0) === RUPEE) s = s.slice(1).trim();
    if (!s || !AMOUNT_RE.test(s)) return null;
    var parts = s.replace(/,/g, "").split(".");
    var cents = (parts[1] || "").padEnd(2, "0");
    return parseInt(parts[0], 10) * 100 + parseInt(cents, 10);
  }

  /** 10000000 -> rupee sign + "1,00,000.00" (Indian grouping, like the server's money filter) */
  function formatCents(cents) {
    var sign = cents < 0 ? "-" : "";
    var abs = Math.abs(cents);
    var digits = String(Math.floor(abs / 100));
    var whole = digits.length <= 3 ? digits
      : digits.slice(0, -3).replace(/\B(?=(\d{2})+$)/g, ",") + "," + digits.slice(-3);
    return sign + RUPEE + whole + "." + String(abs % 100).padStart(2, "0");
  }

  if (typeof module !== "undefined" && module.exports) {
    module.exports = { parseCents: parseCents, formatCents: formatCents };
    return; // running under Node for tests: no DOM
  }

  var form = document.getElementById("entry-form");
  if (!form) return;
  var body = document.getElementById("line-rows");
  var debitTotal = document.getElementById("debit-total");
  var creditTotal = document.getElementById("credit-total");
  var status = document.getElementById("balance-status");
  var postButton = document.getElementById("post-button");
  var addButton = document.getElementById("add-line");
  var MIN_ROWS = 2;

  function rows() { return Array.prototype.slice.call(body.querySelectorAll(".line-row")); }

  function relabel() {
    var all = rows();
    all.forEach(function (row, i) {
      var n = i + 1;
      row.querySelector('select[name="account_id"]').setAttribute("aria-label", "Account, line " + n);
      row.querySelector('input[name="debit"]').setAttribute("aria-label", "Debit, line " + n);
      row.querySelector('input[name="credit"]').setAttribute("aria-label", "Credit, line " + n);
      var remove = row.querySelector(".remove-line");
      remove.hidden = false;
      remove.disabled = all.length <= MIN_ROWS;
      remove.setAttribute("aria-label", "Remove line " + n);
    });
  }

  function recalc() {
    var debits = 0, credits = 0;
    rows().forEach(function (row) {
      debits += parseCents(row.querySelector('input[name="debit"]').value) || 0;
      credits += parseCents(row.querySelector('input[name="credit"]').value) || 0;
    });
    debitTotal.textContent = formatCents(debits);
    creditTotal.textContent = formatCents(credits);
    var balanced = debits === credits && debits > 0;
    status.textContent = balanced ? "Balanced"
      : (debits !== credits ? "Difference " + formatCents(Math.abs(debits - credits)) : "");
    status.classList.toggle("is-balanced", balanced);
    postButton.disabled = !balanced;
    postButton.title = balanced ? "" : "Debits and credits must be equal to post";
  }

  function clearRowErrors(row) {
    row.querySelectorAll(".field-error").forEach(function (el) { el.remove(); });
    row.querySelectorAll('[aria-invalid="true"]').forEach(function (el) { el.removeAttribute("aria-invalid"); });
  }

  function addRow() {
    var template = rows()[rows().length - 1];
    var row = template.cloneNode(true);
    clearRowErrors(row);
    row.querySelector("select").selectedIndex = 0;
    row.querySelectorAll("input").forEach(function (input) { input.value = ""; });
    body.appendChild(row);
    relabel();
    recalc();
    row.querySelector("select").focus();
  }

  addButton.addEventListener("click", function (event) {
    event.preventDefault(); // add the row here instead of a round trip
    addRow();
  });

  body.addEventListener("click", function (event) {
    var button = event.target.closest(".remove-line");
    if (!button || button.disabled) return;
    var row = button.closest(".line-row");
    var next = row.nextElementSibling || row.previousElementSibling;
    row.remove();
    relabel();
    recalc();
    if (next) next.querySelector("select").focus();
  });

  body.addEventListener("input", function (event) {
    var input = event.target;
    if (input.name === "debit" || input.name === "credit") {
      if (input.value.trim()) { // typing on one side clears the other
        var other = input.closest(".line-row").querySelector(
          'input[name="' + (input.name === "debit" ? "credit" : "debit") + '"]');
        other.value = "";
      }
      recalc();
    }
  });

  relabel();
  recalc();
})();
