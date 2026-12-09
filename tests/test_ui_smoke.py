"""Each Streamlit page renders without errors, empty and with the demo household,
and the Household and Accounts forms write through to the database."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from app.db import init_db, make_engine, make_session_factory
from app.models import Household
from app.services import ledger
from tests.conftest import load_fixture

UI = Path(__file__).resolve().parent.parent / "app" / "ui"
PAGES = ["pages/household.py", "pages/accounts.py", "pages/net_worth.py"]


@pytest.fixture
def db_url(tmp_path, monkeypatch) -> str:
    url = f"sqlite:///{tmp_path / 'ui.db'}"
    monkeypatch.setenv("FI_DATABASE_URL", url)
    return url


def _session(url: str):
    engine = make_engine(url)
    init_db(engine)
    return make_session_factory(engine)()


def _run(page: str) -> AppTest:
    at = AppTest.from_file(str(UI / page), default_timeout=30)
    at.run()
    assert not at.exception, at.exception
    return at


@pytest.mark.parametrize("page", PAGES)
def test_pages_render_empty(db_url, page):
    _run(page)


@pytest.mark.parametrize("page", PAGES)
def test_pages_render_with_demo_data(db_url, page):
    with _session(db_url) as s:
        load_fixture(s)
    _run(page)


def test_entry_point_renders(db_url):
    _run("app.py")


def test_net_worth_page_shows_demo_figures(db_url):
    with _session(db_url) as s:
        load_fixture(s)
    at = _run("pages/net_worth.py")
    at.date_input[0].set_value(date(2026, 12, 9)).run()
    assert not at.exception
    metrics = {m.label: m.value for m in at.metric}
    assert metrics["Net worth"] == "₹43.4 lakh"
    assert metrics["Liquid"] == "₹18.1 lakh"
    assert metrics["Locked"] == "₹25.3 lakh"
    assert metrics["Insurance cover (not counted)"] == "₹1.0 crore"
    captions = " ".join(c.value for c in at.caption)
    assert "₹43,38,889 · as of 31 Mar 2026 · ⚠ includes stale values" in captions


def test_household_and_account_forms_write_to_db(db_url):
    at = _run("pages/household.py")
    at.text_input[0].input("Form Household")
    at.button[0].click().run()
    assert not at.exception

    member_input = [t for t in at.text_input if t.label == "Name"][-1]
    member_input.input("Test Member")
    next(b for b in at.button if b.label == "Add member").click().run()
    assert not at.exception

    acc = _run("pages/accounts.py")
    fields = {t.label: t for t in acc.text_input}
    fields["Account name"].input("Form Savings")
    fields["Institution"].input("Form Bank")
    fields["Amount (₹)"].input("1,23,456.78")
    next(b for b in acc.button if b.label == "Add account").click().run()
    assert not acc.exception

    with _session(db_url) as s:
        household = s.query(Household).one()
        assert household.name == "Form Household"
        assert [m.name for m in household.members] == ["Test Member"]
        (account,) = ledger.list_accounts(s, household.id)
        assert account.name == "Form Savings"
        assert account.holdings[0].value_paise == 12_345_678
