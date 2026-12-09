"""CAS import: validation, idempotency, newer statements, de-duplication, lots,
reconciliation and holder mapping. All data is invented."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import func, select, text

from app.importers import importer
from app.importers.parsers import CasparserParser
from app.models import (
    AssetType,
    Holding,
    ImportBatch,
    InstrumentTxn,
    Lot,
    LotDisposal,
    Member,
    MemberPan,
    Snapshot,
    Source,
)
from app.services import ledger
from app.services.networth import net_worth
from tests.fixtures.cas_builder import build_mf_cas, build_nsdl_cas
from tests.fixtures.cas_data import (
    ARJUN_PAN,
    CLOSED_ISIN,
    INDEX_ISIN,
    LIQUID_ISIN,
    MEERA_PAN_1,
    MEERA_PAN_2,
    demat_statement,
    mf_statement,
)

PARSER = CasparserParser()
ON = date(2026, 11, 30)


@pytest.fixture
def members(session, household):
    meera = ledger.add_member(session, household.id, "Meera Demo")
    arjun = ledger.add_member(session, household.id, "Arjun Demo")
    session.add(MemberPan(member_id=meera.id, pan_last4="234F"))
    session.add(MemberPan(member_id=arjun.id, pan_last4="678K"))
    session.flush()
    return meera, arjun


def _preview(session, household, pdf):
    return importer.preview_pdf(session, household.id, pdf, MEERA_PAN_1, parser=PARSER)


def _import(session, household, pdf, **kw):
    prev = _preview(session, household, pdf)
    choices = kw.pop("holder_choices", None)
    if choices is None:
        meera = session.scalar(select(Member).where(Member.name == "Meera Demo"))
        choices = {pan: meera.id for pan in prev.unknown_holders}
    result = importer.apply(session, household.id, prev, holder_choices=choices, **kw)
    session.commit()
    return prev, result


def _count(session, model) -> int:
    return session.scalar(select(func.count()).select_from(model))


# --- validation -----------------------------------------------------------------


def test_off_by_one_paisa_is_refused(session, household, members):
    stmt = mf_statement()
    stmt.total_adjust = Decimal("0.01")
    prev = _preview(session, household, build_mf_cas(stmt, MEERA_PAN_1))
    assert not prev.validation.ok
    assert prev.validation.difference_paise == -1
    assert "by -1 paise" in " ".join(prev.validation.problems)
    with pytest.raises(ledger.LedgerError):
        importer.apply(session, household.id, prev, holder_choices={"876G": members[0].id})
    assert _count(session, Holding) == 0


def test_demat_section_mismatch_is_refused(session, household, members):
    stmt = demat_statement()
    stmt.accounts[0].balance_adjust = Decimal("-5.00")  # grand total agrees, a subtotal does not
    prev = _preview(session, household, build_nsdl_cas(stmt, MEERA_PAN_1))
    assert prev.validation.difference_paise == 0
    (failed,) = prev.validation.failed_sections
    assert failed.difference_paise == 500
    assert not prev.validation.ok


def test_valid_statement_passes(session, household, members):
    prev = _preview(session, household, build_mf_cas(mf_statement(), MEERA_PAN_1))
    assert prev.validation.ok
    assert prev.validation.difference_paise == 0


# --- holder mapping -------------------------------------------------------------


def test_holder_with_two_pans_maps_to_one_member(session, household, members):
    meera, arjun = members
    prev = _preview(session, household, build_mf_cas(mf_statement(), MEERA_PAN_1))
    assert prev.holders == {"234F": meera.id, "678K": arjun.id, "876G": None}
    importer.apply(session, household.id, prev, holder_choices={"876G": meera.id})
    session.commit()
    pans = set(session.scalars(select(MemberPan.pan_last4).where(MemberPan.member_id == meera.id)))
    assert pans == {"234F", "876G"}
    # Both of Meera's folios are hers; Arjun's is his.
    nw = net_worth(session, household.id, ON)
    fixture = mf_statement()
    meera_value = sum(s.value for f in fixture.folios[:2] for s in f.schemes)
    assert nw.by_member["Meera Demo"].amount_paise == int(meera_value * 100)
    # Next time the second PAN is recognised without asking.
    again = _preview(session, household, build_mf_cas(mf_statement(), MEERA_PAN_1))
    assert again.unknown_holders == []


def test_apply_requires_every_holder_mapped(session, household, members):
    prev = _preview(session, household, build_mf_cas(mf_statement(), MEERA_PAN_1))
    with pytest.raises(ledger.LedgerError):
        importer.apply(session, household.id, prev)


# --- import, provenance, idempotency ---------------------------------------------


def test_import_creates_holdings_with_provenance(session, household, members):
    prev, result = _import(session, household, build_mf_cas(mf_statement(), MEERA_PAN_1))
    assert (result.accounts_created, result.holdings_created) == (3, 5)
    assert result.txns_added == prev.statement.txn_count == 19
    for h in session.scalars(select(Holding)):
        assert h.source == Source.UPLOAD
        assert h.as_of == ON
        assert h.source_ref == f"sha256:{prev.file_sha256[:12]} 2026-01-01..2026-11-30"
    nw = net_worth(session, household.id, ON)
    assert nw.total.amount_paise == prev.statement.printed_total_paise
    assert {ln.source for ln in nw.lines} == {Source.UPLOAD}


def test_reimporting_the_same_file_changes_nothing(session, household, members):
    pdf = build_mf_cas(mf_statement(), MEERA_PAN_1)
    _import(session, household, pdf)
    counts = [_count(session, m) for m in (Holding, InstrumentTxn, Snapshot, Lot, ImportBatch)]
    prev = _preview(session, household, pdf)
    assert prev.already_imported
    result = importer.apply(session, household.id, prev)
    assert result.noop
    assert [_count(session, m) for m in (Holding, InstrumentTxn, Snapshot, Lot, ImportBatch)] == (
        counts
    )


def test_same_statement_downloaded_again_adds_nothing(session, household, members):
    """A fresh download of the same statement has different bytes (new encryption salt)
    but the same content: no new holdings, transactions or value changes."""
    first = build_mf_cas(mf_statement(), MEERA_PAN_1)
    second = build_mf_cas(mf_statement(), MEERA_PAN_1)
    assert importer.sha256(first) != importer.sha256(second)
    _import(session, household, first)
    before = net_worth(session, household.id, ON).total.amount_paise
    _, result = _import(session, household, second)
    assert result.txns_added == 0
    assert result.holdings_created == 0
    assert _count(session, Holding) == 5
    assert net_worth(session, household.id, ON).total.amount_paise == before


def test_newer_statement_updates_values_and_adds_only_new_txns(session, household, members):
    old = mf_statement(period_to=date(2026, 6, 30), sip_months=5)
    _import(session, household, build_mf_cas(old, MEERA_PAN_1))
    old_txns = _count(session, InstrumentTxn)

    new = mf_statement(period_to=date(2026, 11, 30), sip_months=6)
    _, result = _import(session, household, build_mf_cas(new, MEERA_PAN_1))
    # The newer statement repeats all earlier rows; only the 6th SIP, its stamp duty,
    # the redemption and the July switch rows are new.
    assert result.txns_added == _count(session, InstrumentTxn) - old_txns
    assert result.txns_added == 5
    index = session.scalar(select(Holding).where(Holding.isin == INDEX_ISIN))
    assert index.as_of == date(2026, 11, 30)
    assert index.value_paise == int(new.folios[0].schemes[0].value * 100)
    # History kept: June uses the old statement's value.
    assert net_worth(session, household.id, date(2026, 6, 30)).total.amount_paise == int(
        old.total * 100
    )


def test_older_statement_never_overwrites_newer_values(session, household, members):
    _import(session, household, build_mf_cas(mf_statement(), MEERA_PAN_1))
    index = session.scalar(select(Holding).where(Holding.isin == INDEX_ISIN))
    latest = index.value_paise
    older = mf_statement(period_to=date(2026, 6, 30), sip_months=5)
    _, result = _import(session, household, build_mf_cas(older, MEERA_PAN_1))
    session.refresh(index)
    assert index.value_paise == latest
    assert index.as_of == ON
    assert result.txns_added == 0


# --- de-duplication across statement types -----------------------------------------


def test_same_mf_units_in_both_statements_are_counted_once(session, household, members):
    mf = mf_statement()
    demat = demat_statement()
    _import(session, household, build_mf_cas(mf, MEERA_PAN_1))
    _import(session, household, build_nsdl_cas(demat, MEERA_PAN_1))
    index_holdings = session.scalars(select(Holding).where(Holding.isin == INDEX_ISIN)).all()
    assert len(index_holdings) == 1
    nw = net_worth(session, household.id, ON)
    demat_only = demat.accounts[0].value
    assert nw.total.amount_paise == int((mf.total + demat_only) * 100)


def test_dedup_works_in_either_order(session, household, members):
    mf = mf_statement()
    demat = demat_statement()
    _import(session, household, build_nsdl_cas(demat, MEERA_PAN_1))
    _import(session, household, build_mf_cas(mf, MEERA_PAN_1))
    assert len(session.scalars(select(Holding).where(Holding.isin == INDEX_ISIN)).all()) == 1
    nw = net_worth(session, household.id, ON)
    assert nw.total.amount_paise == int((mf.total + demat.accounts[0].value) * 100)


def test_demat_holdings_get_their_own_asset_types(session, household, members):
    _import(session, household, build_nsdl_cas(demat_statement(), MEERA_PAN_1))
    nw = net_worth(session, household.id, ON)
    assert set(nw.by_asset_type) == {
        AssetType.STOCK_ETF_REIT,
        AssetType.MUTUAL_FUND,
        AssetType.BOND_GSEC,
    }


def test_sold_demat_holding_drops_to_zero(session, household, members):
    _import(session, household, build_nsdl_cas(demat_statement(), MEERA_PAN_1))
    later = demat_statement(period_to=date(2026, 12, 31))
    later.accounts[0].equities.pop()  # the second stock was sold
    _, result = _import(session, household, build_nsdl_cas(later, MEERA_PAN_1))
    assert result.holdings_zeroed == 1
    sold = session.scalar(select(Holding).where(Holding.isin == "INE000D01012"))
    assert sold.value_paise == 0
    assert net_worth(session, household.id, ON).by_asset_type[AssetType.STOCK_ETF_REIT]


# --- lots ---------------------------------------------------------------------------


def test_sip_series_creates_one_lot_per_instalment_with_stamp_duty(session, household, members):
    _import(session, household, build_mf_cas(mf_statement(), MEERA_PAN_1))
    index = session.scalar(select(Holding).where(Holding.isin == INDEX_ISIN))
    lots = index.lots
    assert len(lots) == 6
    assert all(lot.cost_paise == 500_000 for lot in lots)  # net purchase + stamp duty = 5,000
    assert [lot.acquired_on.month for lot in lots] == [1, 2, 3, 4, 5, 6]


def test_redemption_consumes_lots_first_in_first_out(session, household, members):
    _import(session, household, build_mf_cas(mf_statement(), MEERA_PAN_1))
    index = session.scalar(select(Holding).where(Holding.isin == INDEX_ISIN))
    first, second = index.lots[0], index.lots[1]
    # 60 units redeemed: the January lot (49.998 units) fully, then 10.002 from February.
    assert first.units_remaining == 0
    assert first.cost_remaining_paise == 0
    assert second.units - second.units_remaining == Decimal("10.002")
    disposed = sum(d.units for lot in index.lots for d in lot.disposals)
    assert disposed == Decimal("60.000")
    assert sum(lot.units_remaining for lot in index.lots) == index.units


def test_switch_out_and_zero_balance_lots(session, household, members):
    _import(session, household, build_mf_cas(mf_statement(), MEERA_PAN_1))
    liquid = session.scalar(select(Holding).where(Holding.isin == LIQUID_ISIN))
    (lot,) = liquid.lots
    assert lot.units_remaining == Decimal("26.000")
    assert lot.cost_remaining_paise == 5_200_000  # 26/50 of ₹1,00,000 = ₹52,000
    closed = session.scalar(select(Holding).where(Holding.isin == CLOSED_ISIN))
    assert sum(lot.units_remaining for lot in closed.lots) == 0
    assert _count(session, LotDisposal) == 4  # 2 for the redemption, 1 switch, 1 full exit


def test_statement_starting_mid_way_gets_an_opening_lot_with_unknown_cost(
    session, household, members
):
    stmt = mf_statement()
    stmt.folios[0].schemes[0].opening_units = Decimal("10.000")
    _, result = _import(session, household, build_mf_cas(stmt, MEERA_PAN_1))
    index = session.scalar(select(Holding).where(Holding.isin == INDEX_ISIN))
    opening = index.lots[0]
    assert opening.acquired_on is None and opening.cost_paise is None
    assert opening.units == Decimal("10.000")
    assert any("cost unknown" in w for w in result.warnings)


# --- reconciliation -------------------------------------------------------------------


def _manual_mf(session, household, member, name, rupees, isin=None):
    acc = ledger.add_account(
        session,
        household_id=household.id,
        holder_member_id=member.id,
        name=f"{name} (manual)",
        institution="Typed by hand",
        asset_type=AssetType.MUTUAL_FUND,
    )
    h = ledger.add_holding(
        session,
        account_id=acc.id,
        instrument_name=name,
        amount_paise=rupees * 100,
        as_of=date(2026, 10, 31),
    )
    if isin:
        h.isin = isin
    session.flush()
    return h


def test_reconciliation_report_and_replace(session, household, members):
    meera, arjun = members
    by_name = _manual_mf(session, household, meera, "Pretend Nifty Index Fund", 25_000)
    by_isin = _manual_mf(session, household, meera, "Liquid", 50_000, isin=LIQUID_ISIN)
    stray = _manual_mf(session, household, arjun, "Some Other Fund", 10_000)
    session.commit()

    prev = _preview(session, household, build_mf_cas(mf_statement(), MEERA_PAN_1))
    rec = prev.reconciliation
    matched = {m.manual.holding_id: m for m in rec.matched}
    assert set(matched) == {by_name.id, by_isin.id}
    assert matched[by_isin.id].score == 1.0
    assert [m.holding_id for m in rec.unmatched_manual] == [stray.id]
    assert len(rec.new) == 3
    assert rec.updates == []

    importer.apply(
        session,
        household.id,
        prev,
        holder_choices={"876G": meera.id},
        replace_manual_ids={by_name.id, by_isin.id},
    )
    session.commit()
    for h in (by_name, by_isin):
        session.refresh(h)
        assert h.closed_on == ON
    # Before the statement date the manual values still count; from it, only CAS values.
    before = net_worth(session, household.id, date(2026, 11, 1)).total.amount_paise
    assert before == (25_000 + 50_000 + 10_000) * 100
    after = net_worth(session, household.id, ON).total.amount_paise
    assert after == prev.statement.printed_total_paise + 10_000 * 100


def test_kept_manual_value_is_not_closed(session, household, members):
    meera, _ = members
    manual = _manual_mf(session, household, meera, "Pretend Nifty Index Fund", 25_000)
    _import(session, household, build_mf_cas(mf_statement(), MEERA_PAN_1))
    session.refresh(manual)
    assert manual.closed_on is None


def test_second_import_reports_updates_not_new(session, household, members):
    _import(session, household, build_mf_cas(mf_statement(), MEERA_PAN_1))
    prev = _preview(session, household, build_mf_cas(mf_statement(), MEERA_PAN_1))
    assert len(prev.reconciliation.updates) == 5
    assert prev.reconciliation.new == []


# --- privacy ---------------------------------------------------------------------------


def test_database_never_holds_full_pan_or_folio(session, household, members):
    _import(session, household, build_mf_cas(mf_statement(), MEERA_PAN_1))
    _import(session, household, build_nsdl_cas(demat_statement(), MEERA_PAN_1))
    dump = []
    for (name,) in session.execute(text("SELECT name FROM sqlite_master WHERE type='table'")):
        for row in session.execute(text(f'SELECT * FROM "{name}"')):
            dump.append(" ".join(str(v) for v in row))
    blob = "\n".join(dump)
    for secret in (
        MEERA_PAN_1,
        MEERA_PAN_2,
        ARJUN_PAN,
        "1111111111",
        "2222222222",
        "3333333333",
        "10000001",
        MEERA_PAN_1[:5],
    ):
        assert secret not in blob, f"{secret} found in the database"  # fmt: skip
