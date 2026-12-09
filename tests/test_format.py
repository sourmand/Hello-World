import pytest

from app.services.money import format_inr, format_inr_short, group_indian

R = 100  # paise per rupee


@pytest.mark.parametrize(
    ("rupees", "text"),
    [
        (0, "₹0"),
        (5, "₹5"),
        (999, "₹999"),
        (1_000, "₹1,000"),
        (99_999, "₹99,999"),
        (1_00_000, "₹1,00,000"),
        (12_34_567, "₹12,34,567"),
        (1_00_00_000, "₹1,00,00,000"),
        (12_34_56_78_901, "₹12,34,56,78,901"),
        (-999, "-₹999"),
        (-1_00_000, "-₹1,00,000"),
        (-1_00_00_000, "-₹1,00,00,000"),
    ],
)
def test_format_inr(rupees, text):
    assert format_inr(rupees * R) == text


@pytest.mark.parametrize(
    ("paise", "text"),
    [
        (123_456_789, "₹12,34,567.89"),
        (5, "₹0.05"),
        (-5, "-₹0.05"),
        (-100_000_01, "-₹1,00,000.01"),
    ],
)
def test_format_inr_with_paise(paise, text):
    assert format_inr(paise, show_paise=True) == text


@pytest.mark.parametrize(
    ("paise", "text"),
    [
        (49, "₹0"),  # rounds to zero rupees, no '-₹0'
        (50, "₹1"),
        (-49, "₹0"),
        (-50, "-₹1"),
        (123_456_789, "₹12,34,568"),
    ],
)
def test_format_inr_rounds_half_away_from_zero(paise, text):
    assert format_inr(paise) == text


@pytest.mark.parametrize(
    ("rupees", "text"),
    [
        (999, "₹999"),
        (99_999, "₹99,999"),
        (1_00_000, "₹1.0 lakh"),
        (12_34_567, "₹12.3 lakh"),
        (12_35_000, "₹12.4 lakh"),  # half rounds up
        (99_94_999, "₹99.9 lakh"),
        (99_95_000, "₹1.0 crore"),  # would be 100.0 lakh
        (1_00_00_000, "₹1.0 crore"),
        (1_23_45_678, "₹1.2 crore"),
        (5_40_00_000, "₹5.4 crore"),
        (12_345_00_00_000, "₹12,345.0 crore"),
        (-999, "-₹999"),
        (-1_00_000, "-₹1.0 lakh"),
        (-1_23_45_678, "-₹1.2 crore"),
    ],
)
def test_format_inr_short(rupees, text):
    assert format_inr_short(rupees * R) == text


def test_short_form_switches_to_lakh_when_rounding_reaches_one_lakh():
    assert format_inr_short(99_999_50) == "₹1.0 lakh"
    assert format_inr_short(99_999_49) == "₹99,999"


@pytest.mark.parametrize(
    ("n", "text"),
    [(0, "0"), (100, "100"), (1000, "1,000"), (100000, "1,00,000"), (10000000, "1,00,00,000")],
)
def test_group_indian(n, text):
    assert group_indian(n) == text
