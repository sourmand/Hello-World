"""Parser-neutral statement model. Every parser returns a ParsedStatement.

Privacy: full PANs and folio / demat numbers never enter this model. Parsers keep
only the PAN's last 4 characters and an HMAC of the account number (see keys.py).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from app.models import AssetType, StatementKind, TxnType


class StatementImportError(Exception):
    """Base class for statement import errors shown to the user."""


class WrongPasswordError(StatementImportError):
    pass


class UnsupportedStatementError(StatementImportError):
    pass


class StatementParseError(StatementImportError):
    pass


@dataclass(frozen=True)
class ParsedTxn:
    txn_date: date
    txn_type: TxnType
    description: str
    units: Decimal | None
    amount_paise: int | None
    nav: Decimal | None
    balance_units: Decimal | None = None


@dataclass
class ParsedPosition:
    name: str
    isin: str | None
    asset_type: AssetType
    units: Decimal
    nav: Decimal | None
    value_paise: int
    cost_paise: int | None = None
    transactions: list[ParsedTxn] = field(default_factory=list)

    @property
    def key(self) -> str:
        """Identity within an account: ISIN when known, else the normalised name."""
        return self.isin or f"name:{normalise_name(self.name)}"


@dataclass
class ParsedAccount:
    kind: str  # "folio" | "demat"
    institution: str
    external_key_hash: str
    external_last4: str
    holder_pan_last4: str | None
    positions: list[ParsedPosition] = field(default_factory=list)

    @property
    def label(self) -> str:
        return f"{self.institution} {self.kind} …{self.external_last4}"

    @property
    def value_paise(self) -> int:
        return sum(p.value_paise for p in self.positions)


@dataclass(frozen=True)
class SectionCheck:
    """A subtotal the statement prints, compared with what we parsed."""

    label: str
    printed_paise: int
    parsed_paise: int

    @property
    def difference_paise(self) -> int:
        return self.parsed_paise - self.printed_paise


@dataclass
class ParsedStatement:
    kind: StatementKind
    issuer: str  # CAMS | KFINTECH | NSDL | CDSL
    period_from: date | None
    period_to: date
    accounts: list[ParsedAccount]
    printed_total_paise: int | None
    parser: str
    sections: list[SectionCheck] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def as_of(self) -> date:
        return self.period_to

    @property
    def parsed_total_paise(self) -> int:
        return sum(a.value_paise for a in self.accounts)

    @property
    def positions(self) -> list[tuple[ParsedAccount, ParsedPosition]]:
        return [(a, p) for a in self.accounts for p in a.positions]

    @property
    def txn_count(self) -> int:
        return sum(len(p.transactions) for _, p in self.positions)

    @property
    def period_label(self) -> str:
        start = self.period_from.isoformat() if self.period_from else "?"
        return f"{start}..{self.period_to.isoformat()}"


# --- helpers shared by parsers ------------------------------------------------


def rupees_to_paise(value: Decimal | str | None) -> int | None:
    """Exact conversion; refuses anything finer than a paisa (no silent rounding)."""
    if value is None or value == "":
        return None
    d = Decimal(str(value).replace(",", "").strip()) if not isinstance(value, Decimal) else value
    paise = d * 100
    if paise != paise.to_integral_value():
        raise StatementParseError(f"amount has more than 2 decimal places: {d}")
    return int(paise)


PAN_RE = re.compile(r"^[A-Z]{5}\d{4}[A-Z]$")


def pan_last4(pan: str | None) -> str | None:
    """Keep only the last 4 characters of a PAN; the rest is dropped here."""
    if not pan:
        return None
    pan = pan.strip().upper()
    return pan[-4:] if len(pan) >= 4 else None


_LONG_DIGITS = re.compile(r"\d{6,}")


def mask_numbers(text: str) -> str:
    """Mask long digit runs (folio / account numbers) in free text, keeping the last 4."""
    return _LONG_DIGITS.sub(lambda m: "…" + m.group(0)[-4:], text)[:255]


_NAME_NOISE = re.compile(
    r"\b(fund|direct|regular|plan|growth|option|idcw|dividend|the|ltd|limited|mf)\b"
)


def normalise_name(name: str) -> str:
    text = re.sub(r"[^a-z0-9 ]", " ", name.lower())
    text = _NAME_NOISE.sub(" ", text)
    return " ".join(text.split())
