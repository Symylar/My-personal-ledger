"""SVG bar-chart geometry (pure)."""

import pytest

from ledger.web.charts import BAR_GAP, PLOT_H, TOP, bar_chart, income_spend_chart, nice_step, short_rupees

MONTHS = tuple(f"2026-{m:02d}" for m in range(1, 13))


@pytest.mark.parametrize(
    "maximum, step",
    [(0, 100_000), (400, 100), (1_000_000, 250_000), (2_300_000, 1_000_000), (523_000, 200_000), (10**10, 2_500_000_000)],
)
def test_nice_step_covers_the_maximum(maximum, step):
    assert nice_step(maximum) == step
    assert step * 4 >= maximum


@pytest.mark.parametrize(
    "paise, text",
    [(0, "₹0"), (50_000, "₹500"), (500_000, "₹5k"), (250_000, "₹2.5k"), (15_000_000, "₹1.5L"),
     (10_000_000, "₹1L"), (2_000_000_000, "₹2Cr")],
)
def test_short_rupees(paise, text):
    assert short_rupees(paise) == text


def test_bars_scale_to_the_tallest_tick():
    totals = (100_000, 0, 0, 0, 0, 400_000, 0, 0, 0, 0, 0, 200_000)
    c = bar_chart(MONTHS, totals)
    assert len(c.bars) == 12 and c.baseline == TOP + PLOT_H
    top = c.ticks[-1]
    assert c.bars[5].y == pytest.approx(top.y)  # the biggest month reaches the top tick (₹4k)
    assert c.bars[0].height == pytest.approx(PLOT_H / 4)
    assert c.bars[1].height == 0 and c.bars[1].path == ""
    assert [t.label for t in c.ticks] == ["₹0", "₹1k", "₹2k", "₹3k", "₹4k"]
    assert c.highlight is c.bars[-1] and c.highlight.value == "₹2,000.00"


def test_bars_do_not_overlap_and_stay_in_the_plot():
    c = bar_chart(MONTHS, tuple(range(1, 13)))
    for a, b in zip(c.bars, c.bars[1:]):
        assert a.x + a.width < b.x
    assert c.bars[0].x >= c.left and c.bars[-1].x + c.bars[-1].width <= c.right_edge


def test_negative_month_draws_no_bar():
    c = bar_chart(MONTHS[:2], (-500, 1000))
    assert c.bars[0].height == 0 and c.bars[0].value == "-₹5.00"


def test_labels_and_tooltips():
    c = bar_chart(("2025-12", "2026-01", "2026-02"), (100, 200, 300))
    assert [b.label for b in c.bars] == ["Dec '25", "Jan '26", "Feb"]
    assert c.bars[2].title == "February 2026: ₹3.00"


def test_rounded_top_path():
    c = bar_chart(MONTHS[:1], (1000,))
    assert c.bars[0].path.startswith("M") and "Q" in c.bars[0].path


# --- income beside spend ---------------------------------------------------------------

def test_income_spend_chart_shares_one_scale():
    income = (400_000,) + (0,) * 11
    spend = (100_000,) * 12
    c = income_spend_chart(MONTHS, income, spend)
    assert len(c.slots) == 12 and [t.label for t in c.ticks] == ["₹0", "₹1k", "₹2k", "₹3k", "₹4k"]
    first = c.slots[0]
    assert first.income.y == pytest.approx(c.ticks[-1].y)  # biggest value reaches the top tick
    assert first.spend.height == pytest.approx(PLOT_H / 4)
    assert c.slots[1].income.height == 0 and c.slots[1].income.path == ""


def test_income_bar_comes_first_with_a_gap():
    c = income_spend_chart(MONTHS, (1,) * 12, (1,) * 12)
    for slot in c.slots:
        assert slot.income.x + slot.income.width + BAR_GAP == pytest.approx(slot.spend.x)
        assert slot.spend.x + slot.spend.width == pytest.approx(slot.x + slot.width)
    for a, b in zip(c.slots, c.slots[1:]):
        assert a.x + a.width < b.x  # months don't touch
    assert c.slots[0].x >= c.left and c.slots[-1].x + c.slots[-1].width <= c.right_edge


def test_income_spend_tooltips_and_labels():
    c = income_spend_chart(("2025-12", "2026-01"), (850_000, 0), (523_000, -500))
    assert c.slots[0].title == "December 2025: income ₹8,500.00, spend ₹5,230.00, net ₹3,270.00"
    assert [s.label for s in c.slots] == ["Dec '25", "Jan '26"]
    assert c.slots[1].spend.height == 0 and c.slots[1].spend.value == "-₹5.00"  # net refund: no bar


def test_income_spend_chart_all_zero():
    c = income_spend_chart(MONTHS, (0,) * 12, (0,) * 12)
    assert all(s.income.path == s.spend.path == "" for s in c.slots)
    assert [t.label for t in c.ticks] == ["₹0", "₹1k"]


def test_income_spend_chart_needs_equal_lengths():
    with pytest.raises(ValueError):
        income_spend_chart(MONTHS, (0,), (0,) * 12)
