"""Invented CAS scenarios for the import tests.

Household: Meera Demo holds two PANs (…234F and …876G); Arjun Demo holds …678K.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal as D

from tests.fixtures.cas_builder import (
    Bond,
    DematAccount,
    DematMF,
    DematStatement,
    Equity,
    Folio,
    FolioHolding,
    MFStatement,
    Scheme,
    buy,
    sell,
    sip,
)

MEERA_PAN_1 = "ABCDE1234F"
MEERA_PAN_2 = "ABCDE9876G"
ARJUN_PAN = "FGHIJ5678K"

INDEX_ISIN = "INF000A01011"
LIQUID_ISIN = "INF000A01029"
FLEXI_ISIN = "INF000A01037"
CLOSED_ISIN = "INF000B01044"
HYBRID_ISIN = "INF000B01052"

MEERA_FOLIO = "1111111111 / 01"
MEERA_FOLIO_2 = "2222222222"
ARJUN_FOLIO = "3333333333"

SIP_NAVS = [D("100.0000"), D("102.5000"), D("98.7500"), D("105.0000"), D("110.2500"), D("108.0000")]


def index_scheme(months: int = 6, nav: D = D("120.0000")) -> Scheme:
    """SIP series (one per month from Jan 2026) and one redemption in June."""
    txns = []
    for i in range(months):
        txns += sip(date(2026, i + 1, 5), i + 1, D("5000.00"), SIP_NAVS[i % len(SIP_NAVS)])
    if months >= 6:
        txns.append(sell(date(2026, 6, 20), "Redemption", D("60.000"), D("109.0000")))
    txns.sort(key=lambda t: t.when)
    return Scheme("P1AG", "Pretend Nifty Index Fund - Direct Growth", INDEX_ISIN, nav, txns=txns)


def mf_statement(
    period_to: date = date(2026, 11, 30), sip_months: int = 6, issuer: str = "CAMS"
) -> MFStatement:
    liquid = Scheme(
        "P1BG",
        "Pretend Liquid Fund - Direct Growth",
        LIQUID_ISIN,
        D("2100.0000"),
        txns=[
            buy(date(2026, 2, 1), "Purchase", D("100000.00"), D("2000.0000")),
            sell(
                date(2026, 7, 1),
                "Switch-Out - To Pretend Flexi Cap Fund Direct Growth",
                D("24.000"),
                D("2050.0000"),
            ),
        ],
    )
    flexi = Scheme(
        "P1CG",
        "Pretend Flexi Cap Fund - Direct Growth",
        FLEXI_ISIN,
        D("52.0000"),
        txns=[
            buy(
                date(2026, 7, 1),
                "Switch-In - From Pretend Liquid Fund Direct Growth",
                D("49200.00"),
                D("50.0000"),
            )
        ],
    )
    closed = Scheme(
        "M1DG",
        "Make Believe Short Term Fund - Direct Growth",
        CLOSED_ISIN,
        D("31.5000"),
        txns=[
            buy(date(2026, 1, 10), "Purchase", D("20000.00"), D("30.0000")),
            sell(date(2026, 5, 10), "Redemption", D("666.667"), D("31.0000")),
        ],
    )
    hybrid = Scheme(
        "M1EG",
        "Make Believe Balanced Advantage Fund - Direct Growth",
        HYBRID_ISIN,
        D("41.2500"),
        txns=[buy(date(2026, 3, 15), "Purchase", D("75000.00"), D("37.5000"))],
    )
    for scheme in (liquid, flexi, closed, hybrid):
        scheme.txns = [t for t in scheme.txns if t.when <= period_to]
    return MFStatement(
        issuer=issuer,
        period_from=date(2026, 1, 1),
        period_to=period_to,
        investor="MEERA DEMO",
        folios=[
            Folio("Imaginary Mutual Fund", MEERA_FOLIO, MEERA_PAN_1, "MEERA DEMO",
                  [index_scheme(sip_months), liquid, flexi]),
            Folio("Make Believe Mutual Fund", MEERA_FOLIO_2, MEERA_PAN_2, "MEERA DEMO", [closed]),
            Folio("Make Believe Mutual Fund", ARJUN_FOLIO, ARJUN_PAN, "ARJUN DEMO", [hybrid]),
        ],
    )  # fmt: skip


def demat_statement(period_to: date = date(2026, 11, 30), with_index_folio: bool = True):
    index = index_scheme()
    folios = []
    if with_index_folio:
        folios.append(
            FolioHolding(
                "PRETEND NIFTY INDEX FUND",
                INDEX_ISIN,
                "1111111111",
                index.closing_units,
                index.nav,
                index.cost,
            )
        )
    return DematStatement(
        period_from=date(2026, 11, 1),
        period_to=period_to,
        holder="MEERA DEMO",
        pan=MEERA_PAN_1,
        accounts=[
            DematAccount(
                "DEMO BROKING LTD",
                "IN300000",
                "10000001",
                equities=[
                    Equity("INE000A01010", "PRETEND", "PRETEND INDUSTRIES LTD", 100, D("1215.00")),
                    Equity("INE000D01012", "IMAGINE", "IMAGINE MOTORS LTD", 40, D("845.50")),
                ],
                mfs=[DematMF("INF000G01015", "IMAGINARY GOLD ETF", D("1000.000"), D("60.0000"))],
                bonds=[
                    Bond("INE000C07015", "DEMO FIN 8.1% NCD", 50, D("1000.00"), D("50250.00"))
                ],
            )
        ],
        folios=folios,
    )
