from datetime import date

import pytest

from app.models import AssetType, Liquidity
from app.services import ledger
from app.services.networth import net_worth

ON = date(2026, 12, 9)


@pytest.fixture
def member(session, household):
    return ledger.add_member(session, household.id, "Test Person")


def _account(session, household, member, asset_type, amount, as_of=ON, **kw):
    account = ledger.add_account(
        session,
        household_id=household.id,
        holder_member_id=member.id,
        name=f"{asset_type} account",
        institution="Test Institution",
        asset_type=asset_type,
        **kw,
    )
    ledger.add_holding(
        session, account_id=account.id, instrument_name="x", amount_paise=amount, as_of=as_of
    )
    return account


def test_assets_minus_liabilities_and_insurance_excluded(session, household, member):
    _account(session, household, member, AssetType.SAVINGS, 10_000_000)
    _account(session, household, member, AssetType.STOCK_ETF_REIT, 5_000_000)
    _account(session, household, member, AssetType.CREDIT_CARD, 1_234_500)
    _account(session, household, member, AssetType.LOAN, 2_000_000)
    _account(session, household, member, AssetType.INSURANCE, 500_000_000)

    nw = net_worth(session, household.id, ON)

    assert nw.assets.amount_paise == 15_000_000
    assert nw.liabilities.amount_paise == 3_234_500
    assert nw.total.amount_paise == 11_765_500
    assert nw.insurance_cover.amount_paise == 500_000_000
    assert AssetType.INSURANCE not in nw.by_asset_type


def test_insurance_only_household_has_zero_net_worth(session, household, member):
    _account(session, household, member, AssetType.INSURANCE, 100_000_000)
    nw = net_worth(session, household.id, ON)
    assert nw.total.amount_paise == 0
    assert nw.total.as_of is None


def test_epf_with_future_unlock_date_is_locked(session, household, member):
    _account(session, household, member, AssetType.SAVINGS, 1_000_000)
    _account(
        session, household, member, AssetType.EPF_VPF, 50_000_000, unlock_date=date(2045, 4, 1)
    )
    nw = net_worth(session, household.id, ON)
    assert nw.liquid.amount_paise == 1_000_000
    assert nw.locked.amount_paise == 50_000_000


def test_locked_value_becomes_liquid_once_unlock_date_passes(session, household, member):
    _account(
        session,
        household,
        member,
        AssetType.PPF,
        7_000_000,
        as_of=date(2026, 11, 1),
        unlock_date=date(2026, 12, 1),
    )
    assert net_worth(session, household.id, date(2026, 11, 30)).locked.amount_paise == 7_000_000
    nw = net_worth(session, household.id, ON)
    assert nw.locked.amount_paise == 0
    assert nw.liquid.amount_paise == 7_000_000


def test_epf_nps_ppf_default_to_locked(session, household, member):
    for t in (AssetType.EPF_VPF, AssetType.PPF, AssetType.NPS):
        assert _account(session, household, member, t, 100).liquidity == Liquidity.LOCKED
    acc = _account(session, household, member, AssetType.FD, 100)
    assert acc.liquidity == Liquidity.LIQUID


def test_holding_liquidity_overrides_account(session, household, member):
    account = _account(session, household, member, AssetType.FD, 1_000_000)
    ledger.add_holding(
        session,
        account_id=account.id,
        instrument_name="tax-saver FD",
        amount_paise=2_000_000,
        as_of=ON,
        liquidity=Liquidity.LOCKED,
        unlock_date=date(2030, 1, 1),
    )
    nw = net_worth(session, household.id, ON)
    assert nw.liquid.amount_paise == 1_000_000
    assert nw.locked.amount_paise == 2_000_000


def test_liability_counts_against_liquid_by_default(session, household, member):
    _account(session, household, member, AssetType.SAVINGS, 1_000_000)
    _account(session, household, member, AssetType.CREDIT_CARD, 3_000_000)
    nw = net_worth(session, household.id, ON)
    assert nw.liquid.amount_paise == -2_000_000
    assert nw.total.amount_paise == -2_000_000


def test_by_member_attributes_liabilities_to_holder(session, household):
    a = ledger.add_member(session, household.id, "A")
    b = ledger.add_member(session, household.id, "B")
    _account(session, household, a, AssetType.SAVINGS, 9_000_000)
    _account(session, household, b, AssetType.GOLD, 4_000_000)
    _account(session, household, b, AssetType.LOAN, 6_000_000)
    nw = net_worth(session, household.id, ON)
    assert nw.by_member["A"].amount_paise == 9_000_000
    assert nw.by_member["B"].amount_paise == -2_000_000


def test_past_date_uses_older_snapshot(session, household, member):
    account = _account(
        session, household, member, AssetType.MUTUAL_FUND, 1_000_000, as_of=date(2026, 9, 30)
    )
    holding = account.holdings[0]
    ledger.update_holding(session, holding.id, amount_paise=1_500_000, as_of=date(2026, 11, 30))

    assert net_worth(session, household.id, date(2026, 10, 15)).total.amount_paise == 1_000_000
    assert net_worth(session, household.id, ON).total.amount_paise == 1_500_000
    assert net_worth(session, household.id, date(2026, 9, 1)).total.amount_paise == 0


def test_other_households_are_ignored(session, household, member):
    _account(session, household, member, AssetType.SAVINGS, 100)
    other = ledger.create_household(session, "Other")
    m = ledger.add_member(session, other.id, "Other Person")
    _account(session, other, m, AssetType.SAVINGS, 999)
    assert net_worth(session, household.id, ON).total.amount_paise == 100
