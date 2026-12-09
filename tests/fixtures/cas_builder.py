"""Build synthetic, password-protected CAS PDFs from invented data.

The layouts mimic CAMS/KFintech detailed statements and NSDL consolidated
statements closely enough for the real parser to read them. Every name, PAN,
folio, ISIN and amount here is made up.
"""

from __future__ import annotations

import io
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from pypdf import PdfReader, PdfWriter
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

Q2 = Decimal("0.01")
Q3 = Decimal("0.001")
Q4 = Decimal("0.0001")


def d(text: str) -> date:
    return date.fromisoformat(text)


def fmt_date(value: date) -> str:
    return value.strftime("%d-%b-%Y")


def inr(amount: Decimal) -> str:
    """Indian grouping with 2 decimals; negatives in brackets like the statements."""
    neg = amount < 0
    whole, frac = f"{abs(amount):.2f}".split(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        whole = ",".join([*groups, tail])
    text = f"{whole}.{frac}"
    return f"({text})" if neg else text


def units_text(units: Decimal) -> str:
    text = f"{abs(units):,.3f}"
    return f"({text})" if units < 0 else text


# --- MF CAS (CAMS / KFintech) ---------------------------------------------------


@dataclass
class Txn:
    when: date
    description: str
    amount: Decimal | None
    units: Decimal | None
    nav: Decimal | None


@dataclass
class Scheme:
    code: str
    name: str
    isin: str
    nav: Decimal  # closing NAV
    opening_units: Decimal = Decimal("0")
    txns: list[Txn] = field(default_factory=list)
    registrar: str = "CAMS"

    @property
    def closing_units(self) -> Decimal:
        return self.opening_units + sum((t.units or Decimal(0)) for t in self.txns)

    @property
    def value(self) -> Decimal:
        return (self.closing_units * self.nav).quantize(Q2, ROUND_HALF_UP)

    @property
    def cost(self) -> Decimal:
        return sum(
            (t.amount for t in self.txns if t.amount and t.units and t.units > 0), Decimal(0)
        )


@dataclass
class Folio:
    amc: str
    number: str
    pan: str
    holder: str
    schemes: list[Scheme]


@dataclass
class MFStatement:
    issuer: str  # "CAMS" | "KFINTECH"
    period_from: date
    period_to: date
    investor: str
    folios: list[Folio]
    total_adjust: Decimal = Decimal("0")  # tamper the printed total in tests

    @property
    def total(self) -> Decimal:
        return sum((s.value for f in self.folios for s in f.schemes), Decimal(0))


def sip(when: date, n: int, amount: Decimal, nav: Decimal) -> list[Txn]:
    """One SIP instalment: purchase of (amount - stamp duty) plus a stamp-duty row."""
    stamp = (amount * Decimal("0.00005")).quantize(Q2, ROUND_HALF_UP)
    net = amount - stamp
    units = (net / nav).quantize(Q3, ROUND_HALF_UP)
    return [
        Txn(when, f"Purchase - Systematic Investment Instalment {n}", net, units, nav),
        Txn(when, "*** Stamp Duty ***", stamp, None, None),
    ]


def buy(when: date, desc: str, amount: Decimal, nav: Decimal) -> Txn:
    return Txn(when, desc, amount, (amount / nav).quantize(Q3, ROUND_HALF_UP), nav)


def sell(when: date, desc: str, units: Decimal, nav: Decimal) -> Txn:
    return Txn(when, desc, -(units * nav).quantize(Q2, ROUND_HALF_UP), -units, nav)


class _Page:
    def __init__(self) -> None:
        self.buf = io.BytesIO()
        self.c = canvas.Canvas(self.buf, pagesize=A4)
        self.width, self.height = A4
        self.y = self.height - 40
        self.c.setFont("Helvetica", 8)

    def text(self, x: float, value: str, right: bool = False) -> None:
        if right:
            self.c.drawRightString(x, self.y, value)
        else:
            self.c.drawString(x, self.y, value)

    def row(self, cells: list[tuple[float, str, bool]], gap: float) -> None:
        for x, value, right in cells:
            self.text(x, value, right)
        self.down(gap)

    def down(self, gap: float) -> None:
        self.y -= gap
        if self.y < 50:
            self.new_page()

    def new_page(self) -> None:
        self.c.showPage()
        self.c.setFont("Helvetica", 8)
        self.y = self.height - 40

    def encrypted(self, password: str) -> bytes:
        self.c.showPage()
        self.c.save()
        reader = PdfReader(io.BytesIO(self.buf.getvalue()))
        writer = PdfWriter()
        for page in reader.pages:
            writer.add_page(page)
        writer.encrypt(user_password=password, owner_password=None, algorithm="AES-256")
        out = io.BytesIO()
        writer.write(out)
        return out.getvalue()


def build_mf_cas(stmt: MFStatement, password: str) -> bytes:
    p = _Page()
    watermark = "CAMSCASWS" if stmt.issuer == "CAMS" else "KFINCASWS"
    p.c.drawString(330, p.height - 40, "Consolidated Account Statement")
    p.c.drawString(
        330, p.height - 52, f"{fmt_date(stmt.period_from)} To {fmt_date(stmt.period_to)}"
    )
    p.c.drawString(330, p.height - 64, watermark)
    p.row([(40, "Email Id: investor@example.invalid", False)], 11)
    p.row([(40, stmt.investor, False)], 11)
    p.row([(40, "1 Imaginary Road, Example Town", False)], 11)
    p.row([(40, "Mobile: +910000000000", False)], 20)

    p.row([(40, "PORTFOLIO SUMMARY", False)], 11)
    p.row([(40, "Mutual Fund", False), (330, "Cost Value", True), (420, "Market Value", True)], 11)
    by_amc: dict[str, tuple[Decimal, Decimal]] = {}
    for f in stmt.folios:
        cost, value = by_amc.get(f.amc, (Decimal(0), Decimal(0)))
        by_amc[f.amc] = (
            cost + sum((s.cost for s in f.schemes), Decimal(0)),
            value + sum((s.value for s in f.schemes), Decimal(0)),
        )
    for amc, (cost, value) in by_amc.items():
        p.row([(40, amc, False), (330, inr(cost), True), (420, inr(value), True)], 11)
    total_cost = sum((c for c, _ in by_amc.values()), Decimal(0))
    p.row(
        [
            (40, "Total", False),
            (330, inr(total_cost), True),
            (420, inr(stmt.total + stmt.total_adjust), True),
        ],
        24,
    )

    current_amc = None
    for f in stmt.folios:
        if f.amc != current_amc:
            p.row([(40, f.amc, False)], 14)
            current_amc = f.amc
        for s in f.schemes:
            if p.y < 200:
                p.new_page()
            p.row(
                [(40, f"Folio No: {f.number}        PAN: {f.pan}     KYC: OK  PAN: OK", False)], 11
            )
            p.row([(40, f.holder, False)], 11)
            p.row(
                [
                    (
                        40,
                        f"{s.code}-{s.name} - ISIN: {s.isin}(Advisor: DIRECT)   "
                        f"Registrar : {s.registrar}",
                        False,
                    )
                ],
                11,
            )
            p.row([(40, f"Opening Unit Balance: {units_text(s.opening_units)}", False)], 14)
            p.row(
                [
                    (40, "Date", False),
                    (100, "Transaction", False),
                    (330, "Amount", True),
                    (400, "Units", True),
                    (460, "Price", True),
                    (540, "Unit", True),
                ],
                9,
            )
            p.row([(330, "(INR)", True), (460, "(INR)", True), (540, "Balance", True)], 12)
            balance = s.opening_units
            for t in s.txns:
                if t.units is not None:
                    balance += t.units
                cells = [(40, fmt_date(t.when), False), (100, t.description, False)]
                if t.amount is not None:
                    cells.append((330, inr(t.amount), True))
                if t.units is not None:
                    cells += [
                        (400, units_text(t.units), True),
                        (460, f"{t.nav:.4f}", True),
                        (540, units_text(balance), True),
                    ]
                p.row(cells, 11)
            p.row(
                [
                    (40, f"Closing Unit Balance: {units_text(s.closing_units)}", False),
                    (220, f"NAV on {fmt_date(stmt.period_to)}: INR {s.nav:.4f}", False),
                ],
                11,
            )
            p.row(
                [
                    (40, f"Total Cost Value: {inr(s.cost)}", False),
                    (220, f"Market Value on {fmt_date(stmt.period_to)}: INR {inr(s.value)}", False),
                ],
                18,
            )
    return p.encrypted(password)


# --- Depository CAS (NSDL) ------------------------------------------------------


@dataclass
class Equity:
    isin: str
    symbol: str
    name: str
    shares: int
    price: Decimal

    @property
    def value(self) -> Decimal:
        return (self.price * self.shares).quantize(Q2, ROUND_HALF_UP)


@dataclass
class DematMF:
    isin: str
    name: str
    units: Decimal
    nav: Decimal

    @property
    def value(self) -> Decimal:
        return (self.units * self.nav).quantize(Q2, ROUND_HALF_UP)


@dataclass
class Bond:
    isin: str
    name: str
    count: int
    face: Decimal
    value: Decimal


@dataclass
class DematAccount:
    broker: str
    dp_id: str
    client_id: str
    equities: list[Equity] = field(default_factory=list)
    mfs: list[DematMF] = field(default_factory=list)
    bonds: list[Bond] = field(default_factory=list)
    balance_adjust: Decimal = Decimal("0")

    @property
    def value(self) -> Decimal:
        parts = [e.value for e in self.equities] + [m.value for m in self.mfs]
        return sum(parts, Decimal(0)) + sum((b.value for b in self.bonds), Decimal(0))


@dataclass
class FolioHolding:
    name: str
    isin: str
    folio: str
    units: Decimal
    nav: Decimal
    cost: Decimal

    @property
    def value(self) -> Decimal:
        return (self.units * self.nav).quantize(Q2, ROUND_HALF_UP)


@dataclass
class DematStatement:
    period_from: date
    period_to: date
    holder: str
    pan: str
    accounts: list[DematAccount]
    folios: list[FolioHolding] = field(default_factory=list)
    total_adjust: Decimal = Decimal("0")

    @property
    def total(self) -> Decimal:
        return sum((a.value for a in self.accounts), Decimal(0)) + sum(
            (f.value for f in self.folios), Decimal(0)
        )


def build_nsdl_cas(stmt: DematStatement, password: str) -> bytes:
    p = _Page()
    period = f"{fmt_date(stmt.period_from)} to {fmt_date(stmt.period_to)}"
    p.row([(40, "NSDL Consolidated Account Statement", False)], 16)
    p.row([(40, f"Statement for the period from {period}", False)], 16)
    p.new_page()
    p.row([(40, "NSDL ID: 1000000001", False)], 11)
    p.row([(40, stmt.holder, False)], 11)
    p.row([(40, "1 Imaginary Road, Example Town", False)], 11)
    p.row([(40, "PINCODE: 400001", False)], 20)
    p.row([(40, "Consolidated Portfolio Valuation", False)], 20)
    p.row([(40, "In the single name of", False)], 16)
    p.row([(40, f"{stmt.holder} (PAN:{stmt.pan})", False)], 16)
    for a in stmt.accounts:
        holdings = len(a.equities) + len(a.mfs) + len(a.bonds)
        p.row(
            [
                (40, "NSDL Demat Account", False),
                (150, a.broker, False),
                (260, f"DP ID:{a.dp_id} Client ID:{a.client_id}", False),
                (470, str(holdings), True),
                (560, inr(a.value + a.balance_adjust), True),
            ],
            16,
        )
    if stmt.folios:
        folio_value = sum((f.value for f in stmt.folios), Decimal(0))
        p.row(
            [
                (40, "Mutual Fund Folios", False),
                (150, f"{len({f.folio for f in stmt.folios})} Folios", False),
                (470, str(len(stmt.folios)), True),
                (560, inr(folio_value), True),
            ],
            16,
        )
    p.row([(40, "Grand Total", False), (560, inr(stmt.total + stmt.total_adjust), True)], 16)

    for a in stmt.accounts:
        p.new_page()
        p.row(
            [
                (40, "NSDL Demat Account", False),
                (150, a.broker, False),
                (260, f"DP ID:{a.dp_id} Client ID:{a.client_id}", False),
                (450, "ACCOUNT HOLDER", False),
            ],
            16,
        )
        if a.equities:
            p.row([(40, "Equity Shares", False)], 16)
            p.row(
                [
                    (40, "ISIN", False),
                    (100, "Stock Symbol", False),
                    (170, "Company Name", False),
                    (330, "Face Value", True),
                    (400, "No. of Shares", True),
                    (470, "Market Price", True),
                    (560, "Value in Rs.", True),
                ],
                16,
            )
            for e in a.equities:
                p.row(
                    [
                        (40, e.isin, False),
                        (100, e.symbol, False),
                        (170, e.name, False),
                        (330, "10.00", True),
                        (400, str(e.shares), True),
                        (470, inr(e.price), True),
                        (560, inr(e.value), True),
                    ],
                    16,
                )
        if a.mfs:
            p.row([(40, "Mutual Funds (M)", False)], 16)
            p.row(
                [
                    (40, "ISIN", False),
                    (100, "ISIN Description", False),
                    (400, "No. of Units", True),
                    (470, "NAV in Rs.", True),
                    (560, "Value in Rs.", True),
                ],
                16,
            )
            for m in a.mfs:
                p.row(
                    [
                        (40, m.isin, False),
                        (100, m.name, False),
                        (400, f"{m.units:,.3f}", True),
                        (470, f"{m.nav:.4f}", True),
                        (560, inr(m.value), True),
                    ],
                    16,
                )
        if a.bonds:
            p.row([(40, "Corporate Bonds (C)", False)], 16)
            p.row(
                [
                    (16, "ISIN", False),
                    (81, "Name", False),
                    (176, "Coupon Rate", False),
                    (241, "Maturity", False),
                    (311, "No. of Bonds", False),
                    (391, "Face Value", False),
                    (511, "Value in Rs.", False),
                ],
                16,
            )
            for b in a.bonds:
                p.row(
                    [
                        (16, b.isin, False),
                        (81, b.name, False),
                        (176, "Once a year", False),
                        (215, "8.10", False),
                        (241, "01-Jan-2030", False),
                        (311, str(b.count), False),
                        (391, inr(b.face), False),
                        (511, inr(b.value), False),
                    ],
                    16,
                )
    if stmt.folios:
        p.new_page()
        p.row([(40, "Mutual Fund Folios (F)", False)], 16)
        p.row(
            [
                (40, "Scheme Name", False),
                (150, "ISIN", False),
                (215, "Folio No.", False),
                (290, "No. of Units", True),
                (340, "Average Cost Per Unit", True),
                (400, "Total Cost", True),
                (450, "Current NAV", True),
                (510, "Current Value", True),
                (560, "Unrealised Profit", True),
            ],
            16,
        )
        for f in stmt.folios:
            avg = (f.cost / f.units).quantize(Q4, ROUND_HALF_UP) if f.units else Decimal(0)
            p.row(
                [
                    (40, f.name[:22], False),
                    (150, f.isin, False),
                    (215, f.folio, False),
                    (290, f"{f.units:,.3f}", True),
                    (340, f"{avg:.4f}", True),
                    (400, inr(f.cost), True),
                    (450, f"{f.nav:.4f}", True),
                    (510, inr(f.value), True),
                    (560, inr(f.value - f.cost), True),
                ],
                16,
            )
    return p.encrypted(password)
