"""Money is exact: integer paise in, integer paise out, never a float."""

import ast
from decimal import Decimal
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.services.money import format_inr, format_inr_short, paise_to_rupee_text, parse_rupees

APP_DIR = Path(__file__).resolve().parent.parent / "app"


@pytest.mark.parametrize(
    ("text", "paise"),
    [
        ("12,34,567.89", 123_456_789),
        ("₹1,000", 100_000),
        (" 0.1 ", 10),
        ("0.10", 10),
        ("-500", -50_000),
        ("Rs.250.5", 25_050),
        ("1234567", 123_456_700),
        (42, 4_200),
        (Decimal("0.01"), 1),
    ],
)
def test_parse_rupees(text, paise):
    result = parse_rupees(text)
    assert result == paise
    assert type(result) is int


@pytest.mark.parametrize("bad", ["", "abc", "1.234", "1e3x", "NaN", "Infinity"])
def test_parse_rupees_rejects_bad_text(bad):
    with pytest.raises(ValueError):
        parse_rupees(bad)


@pytest.mark.parametrize("bad", [0.1, 1.0, True])
def test_floats_and_bools_are_refused(bad):
    with pytest.raises(TypeError):
        parse_rupees(bad)
    with pytest.raises(TypeError):
        format_inr(bad)
    with pytest.raises(TypeError):
        format_inr_short(bad)


def test_point_one_plus_point_two_is_exact():
    # The classic float failure: 0.1 + 0.2 != 0.3.
    assert parse_rupees("0.1") + parse_rupees("0.2") == parse_rupees("0.3")


@given(st.lists(st.integers(min_value=-(10**15), max_value=10**15), max_size=50))
def test_sums_are_exact_and_round_trip(values):
    total = sum(values)
    assert type(total) is int
    assert parse_rupees(format_inr(total, show_paise=True)) == total
    assert sum(parse_rupees(paise_to_rupee_text(v)) for v in values) == total


def _float_uses(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(), filename=str(path))
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, float):
            found.append(f"{path.name}:{node.lineno} float literal {node.value!r}")
        if not isinstance(node, ast.Call):
            continue
        name = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
        if name == "float":
            found.append(f"{path.name}:{node.lineno} float() call")
        elif name == "number_input":
            found.append(f"{path.name}:{node.lineno} st.number_input returns floats")
    return found


def test_app_code_never_uses_floats():
    offenders = [hit for py in APP_DIR.rglob("*.py") for hit in _float_uses(py)]
    assert offenders == []
