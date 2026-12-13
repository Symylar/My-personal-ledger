"""Jinja filters."""

from flask import Flask

from ledger.inr import format_inr


def money(minor: int) -> str:
    """1234567 -> '₹12,345.67'; 10000000 -> '₹1,00,000.00' (Indian grouping)."""
    return format_inr(minor)


def register_filters(app: Flask) -> None:
    app.add_template_filter(money, "money")
