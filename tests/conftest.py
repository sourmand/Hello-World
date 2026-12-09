from __future__ import annotations

import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from app.db import init_db, make_engine, make_session_factory
from app.models import AssetType, Household
from app.services import ledger
from app.services.money import parse_rupees

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(autouse=True)
def _import_key(tmp_path_factory, monkeypatch):
    """Each test session hashes folio numbers with its own throwaway key."""
    key = tmp_path_factory.getbasetemp() / "import_key"
    monkeypatch.setenv("FI_IMPORT_KEY_PATH", str(key))


@pytest.fixture
def session() -> Session:
    engine = make_engine("sqlite://")
    init_db(engine)
    with make_session_factory(engine)() as s:
        yield s
    engine.dispose()


@pytest.fixture
def household(session: Session) -> Household:
    return ledger.create_household(session, "Test Household")


def load_fixture(session: Session, name: str = "demo_household.json") -> Household:
    """Enter a fixture household through the same services the UI uses."""
    data = json.loads((FIXTURES / name).read_text())
    household = ledger.create_household(session, data["household"])
    members = {n: ledger.add_member(session, household.id, n) for n in data["members"]}
    for acc in data["accounts"]:
        unlock = acc.get("unlock_date")
        account = ledger.add_account(
            session,
            household_id=household.id,
            holder_member_id=members[acc["holder"]].id,
            name=acc["name"],
            institution=acc["institution"],
            asset_type=AssetType(acc["asset_type"]),
            unlock_date=date.fromisoformat(unlock) if unlock else None,
        )
        for h in acc["holdings"]:
            ledger.add_holding(
                session,
                account_id=account.id,
                instrument_name=h["instrument"],
                amount_paise=parse_rupees(h["amount"]),
                as_of=date.fromisoformat(h["as_of"]),
                units=Decimal(h["units"]) if "units" in h else None,
                source_ref="fixture demo_household.json",
            )
    session.commit()
    return household


@pytest.fixture
def demo(session: Session) -> Household:
    return load_fixture(session)
