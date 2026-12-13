"""Jinja filters."""

from flask import Flask

from ledger.money import format_amount


def money(minor: int) -> str:
    """1234567 -> '12,345.67'."""
    return format_amount(minor, thousands=True)


def register_filters(app: Flask) -> None:
    app.add_template_filter(money, "money")
