"""The 'done' scenario: a household of 2 members with 8 accounts shows the right net worth."""

from datetime import date

from app.models import AssetType
from app.services.money import format_inr, format_inr_short
from app.services.networth import net_worth

ON = date(2026, 12, 9)


def test_demo_household_net_worth(session, demo):
    assert len(demo.members) == 2
    assert len(demo.accounts) == 8

    nw = net_worth(session, demo.id, ON)

    assert nw.assets.amount_paise == 498_456_839
    assert nw.liabilities.amount_paise == 64_567_890
    assert nw.total.amount_paise == 433_888_949
    assert format_inr(nw.total.amount_paise, show_paise=True) == "₹43,38,889.49"
    assert format_inr_short(nw.total.amount_paise) == "₹43.4 lakh"

    assert nw.liquid.amount_paise == 181_388_949
    assert nw.locked.amount_paise == 252_500_000

    assert nw.by_member == {
        "Arjun Demo": nw.by_member["Arjun Demo"],
        "Meera Demo": nw.by_member["Meera Demo"],
    }
    assert nw.by_member["Meera Demo"].amount_paise == 260_956_839
    assert nw.by_member["Arjun Demo"].amount_paise == 172_932_110

    assert nw.by_asset_type[AssetType.MUTUAL_FUND].amount_paise == 153_456_789
    assert nw.by_asset_type[AssetType.LOAN].amount_paise == -60_000_000
    assert AssetType.INSURANCE not in nw.by_asset_type
    assert nw.insurance_cover.amount_paise == 1_000_000_000


def test_demo_as_of_dates_and_stale_flags(session, demo):
    nw = net_worth(session, demo.id, ON)
    # Every figure reports the oldest as-of among its values; the PPF entry is the oldest.
    assert nw.total.as_of == date(2026, 3, 31)
    assert nw.total.stale is True
    assert nw.liquid.as_of == date(2026, 11, 28)
    assert nw.liquid.stale is False
    assert nw.locked.as_of == date(2026, 3, 31)
    assert nw.locked.stale is True
    stale = [ln.account_name for ln in nw.lines if ln.stale]
    assert stale == ["Term cover", "PPF"] or sorted(stale) == ["PPF", "Term cover"]


def test_breakdowns_add_up_to_total(session, demo):
    nw = net_worth(session, demo.id, ON)
    assert sum(f.amount_paise for f in nw.by_asset_type.values()) == nw.total.amount_paise
    assert sum(f.amount_paise for f in nw.by_member.values()) == nw.total.amount_paise
    assert nw.liquid.amount_paise + nw.locked.amount_paise == nw.total.amount_paise
    assert nw.assets.amount_paise - nw.liabilities.amount_paise == nw.total.amount_paise
