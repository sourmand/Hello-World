"""Synthetic CAS PDFs (invented data) through the real parser."""

from __future__ import annotations

from datetime import date

import pytest

from app.importers.model import WrongPasswordError
from app.importers.parsers import CasparserParser
from app.models import AssetType, StatementKind, TxnType
from tests.fixtures.cas_builder import build_mf_cas, build_nsdl_cas
from tests.fixtures.cas_data import (
    ARJUN_FOLIO,
    ARJUN_PAN,
    CLOSED_ISIN,
    FLEXI_ISIN,
    INDEX_ISIN,
    LIQUID_ISIN,
    MEERA_FOLIO,
    MEERA_PAN_1,
    demat_statement,
    mf_statement,
)

PARSER = CasparserParser()


@pytest.fixture(scope="module")
def mf_pdf() -> bytes:
    return build_mf_cas(mf_statement(), MEERA_PAN_1)


@pytest.fixture(scope="module")
def nsdl_pdf() -> bytes:
    return build_nsdl_cas(demat_statement(), MEERA_PAN_1)


def _positions(stmt):
    return {p.isin: p for _, p in stmt.positions}


def test_mf_cas_parses_folios_schemes_and_totals(mf_pdf):
    fixture = mf_statement()
    stmt = PARSER.parse(mf_pdf, MEERA_PAN_1)
    assert stmt.kind == StatementKind.MF_CAS
    assert stmt.issuer == "CAMS"
    assert (stmt.period_from, stmt.period_to) == (date(2026, 1, 1), date(2026, 11, 30))
    assert len(stmt.accounts) == 3
    assert len(stmt.positions) == 5
    assert stmt.printed_total_paise == stmt.parsed_total_paise == int(fixture.total * 100)


def test_mf_cas_transactions(mf_pdf):
    pos = _positions(PARSER.parse(mf_pdf, MEERA_PAN_1))
    index_types = [t.txn_type for t in pos[INDEX_ISIN].transactions]
    assert index_types.count(TxnType.PURCHASE_SIP) == 6  # SIP series
    assert index_types.count(TxnType.STAMP_DUTY) == 6
    assert index_types.count(TxnType.REDEMPTION) == 1
    assert [t.txn_type for t in pos[LIQUID_ISIN].transactions] == [
        TxnType.PURCHASE,
        TxnType.SWITCH_OUT,
    ]
    assert [t.txn_type for t in pos[FLEXI_ISIN].transactions] == [TxnType.SWITCH_IN]
    redemption = next(t for t in pos[INDEX_ISIN].transactions if t.txn_type == TxnType.REDEMPTION)
    assert redemption.units < 0 and redemption.amount_paise < 0


def test_zero_balance_folio_is_kept(mf_pdf):
    closed = _positions(PARSER.parse(mf_pdf, MEERA_PAN_1))[CLOSED_ISIN]
    assert closed.units == 0
    assert closed.value_paise == 0
    assert len(closed.transactions) == 2


def test_no_full_pan_or_folio_in_parsed_statement(mf_pdf):
    stmt = PARSER.parse(mf_pdf, MEERA_PAN_1)
    dump = repr(stmt)
    for secret in (MEERA_PAN_1, ARJUN_PAN, "1111111111", ARJUN_FOLIO, MEERA_FOLIO):
        assert secret not in dump
    assert {a.holder_pan_last4 for a in stmt.accounts} == {"234F", "876G", "678K"}
    assert {a.external_last4 for a in stmt.accounts} == {"1111", "2222", "3333"}


def test_kfintech_layout_parses():
    fixture = mf_statement(issuer="KFINTECH")
    stmt = PARSER.parse(build_mf_cas(fixture, MEERA_PAN_1), MEERA_PAN_1)
    assert stmt.issuer == "KFINTECH"
    assert stmt.parsed_total_paise == int(fixture.total * 100)


def test_wrong_password_is_a_clear_error(mf_pdf):
    with pytest.raises(WrongPasswordError):
        PARSER.parse(mf_pdf, "WRONG1234X")


def test_nsdl_cas_parses_demat_and_folios(nsdl_pdf):
    fixture = demat_statement()
    stmt = PARSER.parse(nsdl_pdf, MEERA_PAN_1)
    assert stmt.kind == StatementKind.DEMAT_CAS
    assert stmt.issuer == "NSDL"
    assert stmt.printed_total_paise == stmt.parsed_total_paise == int(fixture.total * 100)
    kinds = sorted(a.kind for a in stmt.accounts)
    assert kinds == ["demat", "folio"]
    demat = next(a for a in stmt.accounts if a.kind == "demat")
    types = sorted(p.asset_type for p in demat.positions)
    assert types == sorted(
        [
            AssetType.STOCK_ETF_REIT,
            AssetType.STOCK_ETF_REIT,
            AssetType.MUTUAL_FUND,
            AssetType.BOND_GSEC,
        ]
    )
    assert all(s.difference_paise == 0 for s in stmt.sections)
    folio = next(a for a in stmt.accounts if a.kind == "folio")
    assert folio.positions[0].isin == INDEX_ISIN
