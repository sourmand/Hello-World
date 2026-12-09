from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy.exc import IntegrityError

from app.models import AssetType, Holding, Kind, Liquidity, Snapshot, Source
from app.services import ledger

ON = date(2026, 12, 9)


@pytest.fixture
def member(session, household):
    return ledger.add_member(session, household.id, "Test Person")


@pytest.fixture
def savings(session, household, member):
    return ledger.add_account(
        session,
        household_id=household.id,
        holder_member_id=member.id,
        name="Savings",
        institution="Test Bank",
        asset_type=AssetType.SAVINGS,
    )


def test_every_claude_md_asset_type_has_a_kind():
    expected = {
        "savings", "fd", "rd", "mutual_fund", "stock_etf_reit", "bond_gsec", "epf_vpf",
        "ppf", "nps", "insurance", "property", "gold", "esop", "credit_card", "loan",
    }  # fmt: skip
    assert {t.value for t in AssetType} == expected
    assert AssetType.INSURANCE.kind == Kind.INSURANCE
    assert AssetType.CREDIT_CARD.kind == Kind.LIABILITY
    assert AssetType.LOAN.kind == Kind.LIABILITY
    assert all(
        t.kind == Kind.ASSET
        for t in AssetType
        if t.value not in {"insurance", "credit_card", "loan"}
    )


@pytest.mark.parametrize(
    ("asset_type", "field"),
    [
        (AssetType.GOLD, "value_paise"),
        (AssetType.CREDIT_CARD, "outstanding_paise"),
        (AssetType.LOAN, "outstanding_paise"),
        (AssetType.INSURANCE, "cover_amount_paise"),
    ],
)
def test_amount_goes_to_the_right_column(session, household, member, asset_type, field):
    account = ledger.add_account(
        session,
        household_id=household.id,
        holder_member_id=member.id,
        name="a",
        institution="i",
        asset_type=asset_type,
    )
    h = ledger.add_holding(
        session, account_id=account.id, instrument_name="x", amount_paise=12_345, as_of=ON
    )
    assert getattr(h, field) == 12_345
    others = {"value_paise", "outstanding_paise", "cover_amount_paise"} - {field}
    assert all(getattr(h, f) is None for f in others)


def test_holding_records_provenance(session, savings):
    h = ledger.add_holding(
        session, account_id=savings.id, instrument_name="Balance", amount_paise=100, as_of=ON
    )
    assert h.source == Source.MANUAL
    assert h.source_ref.startswith("manual entry ")
    assert h.as_of == ON
    snap = h.snapshots[0]
    assert (snap.source, snap.source_ref, snap.as_of) == (h.source, h.source_ref, ON)
    assert snap.month == date(2026, 12, 1)


def test_edit_updates_value_and_snapshot(session, savings):
    h = ledger.add_holding(
        session, account_id=savings.id, instrument_name="Balance", amount_paise=100, as_of=ON
    )
    ledger.update_holding(session, h.id, amount_paise=250, instrument_name="Main balance")
    assert h.value_paise == 250
    assert h.instrument_name == "Main balance"
    assert [s.value_paise for s in h.snapshots] == [250]

    ledger.update_holding(session, h.id, amount_paise=300, as_of=date(2027, 1, 5))
    assert [(s.month, s.value_paise) for s in h.snapshots] == [
        (date(2026, 12, 1), 250),
        (date(2027, 1, 1), 300),
    ]


def test_delete_account_cascades(session, savings):
    h = ledger.add_holding(
        session, account_id=savings.id, instrument_name="b", amount_paise=1, as_of=ON
    )
    ledger.delete_account(session, savings.id)
    assert session.get(Holding, h.id) is None
    assert session.query(Snapshot).count() == 0


def test_delete_holding(session, savings):
    h = ledger.add_holding(
        session, account_id=savings.id, instrument_name="b", amount_paise=1, as_of=ON
    )
    ledger.delete_holding(session, h.id)
    assert savings.holdings == []


def test_update_account_fields(session, savings, household):
    other = ledger.add_member(session, household.id, "Other")
    ledger.update_account(
        session,
        savings.id,
        name="Renamed",
        holder_member_id=other.id,
        liquidity=Liquidity.LOCKED,
        unlock_date=date(2030, 1, 1),
    )
    assert (savings.name, savings.holder.name) == ("Renamed", "Other")
    assert savings.unlock_date == date(2030, 1, 1)
    ledger.update_account(session, savings.id, liquidity=Liquidity.LIQUID)
    assert savings.unlock_date is None


def test_cannot_change_kind_with_holdings(session, savings):
    ledger.add_holding(
        session, account_id=savings.id, instrument_name="b", amount_paise=1, as_of=ON
    )
    with pytest.raises(ledger.LedgerError):
        ledger.update_account(session, savings.id, asset_type=AssetType.LOAN)
    ledger.update_account(session, savings.id, asset_type=AssetType.FD)  # same kind is fine
    assert savings.asset_type == AssetType.FD


def test_unlock_date_requires_locked(session, household, member):
    with pytest.raises(ledger.LedgerError):
        ledger.add_account(
            session,
            household_id=household.id,
            holder_member_id=member.id,
            name="x",
            institution="y",
            asset_type=AssetType.SAVINGS,
            unlock_date=date(2030, 1, 1),
        )


def test_holder_must_be_in_household(session, household):
    other = ledger.create_household(session, "Other")
    stranger = ledger.add_member(session, other.id, "Stranger")
    with pytest.raises(ledger.LedgerError):
        ledger.add_account(
            session,
            household_id=household.id,
            holder_member_id=stranger.id,
            name="x",
            institution="y",
            asset_type=AssetType.SAVINGS,
        )


def test_required_text_fields(session, household, member):
    with pytest.raises(ledger.LedgerError):
        ledger.add_member(session, household.id, "   ")
    with pytest.raises(ledger.LedgerError):
        ledger.add_member(session, household.id, "Test Person")  # duplicate


def test_member_with_accounts_cannot_be_deleted(session, savings, member):
    with pytest.raises(ledger.LedgerError):
        ledger.delete_member(session, member.id)


def test_negative_insurance_cover_rejected(session, household, member):
    acc = ledger.add_account(
        session,
        household_id=household.id,
        holder_member_id=member.id,
        name="Term",
        institution="i",
        asset_type=AssetType.INSURANCE,
    )
    with pytest.raises(ledger.LedgerError):
        ledger.add_holding(
            session, account_id=acc.id, instrument_name="t", amount_paise=-1, as_of=ON
        )


def test_db_refuses_two_amounts_on_one_holding(session, savings):
    h = ledger.add_holding(
        session, account_id=savings.id, instrument_name="b", amount_paise=1, as_of=ON
    )
    h.outstanding_paise = 5
    with pytest.raises(IntegrityError):
        session.flush()


def test_units_must_be_decimal(session, savings):
    with pytest.raises(TypeError):
        ledger.add_holding(
            session,
            account_id=savings.id,
            instrument_name="b",
            amount_paise=1,
            as_of=ON,
            units=1.5,
        )
    h = ledger.add_holding(
        session,
        account_id=savings.id,
        instrument_name="b",
        amount_paise=1,
        as_of=ON,
        units=Decimal("12.345678"),
    )
    session.commit()
    session.refresh(h)
    assert h.units == Decimal("12.345678")


@pytest.mark.parametrize(("days", "stale"), [(0, False), (89, False), (90, False), (91, True)])
def test_stale_after_90_days(days, stale):
    on = date(2026, 12, 9)
    as_of = date.fromordinal(on.toordinal() - days)
    assert ledger.is_stale(Source.MANUAL, as_of, on) is stale


def test_only_manual_values_go_stale():
    old = date(2020, 1, 1)
    assert ledger.is_stale(Source.UPLOAD, old, date(2026, 12, 9)) is False
    assert ledger.is_stale(Source.AA, old, date(2026, 12, 9)) is False
