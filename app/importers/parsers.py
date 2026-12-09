"""Statement parsers behind one interface, so the parsing library can be swapped.

Default: casparser (MIT licence, https://pypi.org/project/casparser/), which reads
CAMS, KFintech, NSDL and CDSL statements. Its output is converted to our own
ParsedStatement here and nowhere else.
"""

from __future__ import annotations

import io
from datetime import date, datetime
from decimal import Decimal
from typing import Protocol

from app.importers.keys import external_key
from app.importers.model import (
    ParsedAccount,
    ParsedPosition,
    ParsedStatement,
    ParsedTxn,
    SectionCheck,
    StatementParseError,
    UnsupportedStatementError,
    WrongPasswordError,
    mask_numbers,
    pan_last4,
    rupees_to_paise,
)
from app.importers.printed import PrintedFacts, read_printed_facts
from app.models import AssetType, StatementKind, TxnType


class StatementParser(Protocol):
    name: str

    def parse(self, pdf: bytes, password: str) -> ParsedStatement:
        """Parse an encrypted statement held in memory. Never writes to disk."""


def default_parser() -> StatementParser:
    return CasparserParser()


# casparser TransactionType value -> our TxnType
_TXN_MAP: dict[str, TxnType] = {
    "PURCHASE": TxnType.PURCHASE,
    "PURCHASE_SIP": TxnType.PURCHASE_SIP,
    "REDEMPTION": TxnType.REDEMPTION,
    "DIVIDEND_PAYOUT": TxnType.DIVIDEND_PAYOUT,
    "DIVIDEND_REINVEST": TxnType.DIVIDEND_REINVEST,
    "SWITCH_IN": TxnType.SWITCH_IN,
    "SWITCH_IN_MERGER": TxnType.SWITCH_IN_MERGER,
    "SWITCH_OUT": TxnType.SWITCH_OUT,
    "SWITCH_OUT_MERGER": TxnType.SWITCH_OUT_MERGER,
    "STT_TAX": TxnType.STT,
    "STAMP_DUTY_TAX": TxnType.STAMP_DUTY,
    "TDS_TAX": TxnType.TDS,
    "SEGREGATION": TxnType.SEGREGATION,
    "GIFT_IN": TxnType.GIFT_IN,
    "GIFT_OUT": TxnType.GIFT_OUT,
    "TRANSMISSION_IN": TxnType.TRANSMISSION_IN,
    "TRANSMISSION_OUT": TxnType.TRANSMISSION_OUT,
    "BONUS": TxnType.BONUS,
    "REVERSAL": TxnType.REVERSAL,
    "MISC": TxnType.MISC,
    "UNKNOWN": TxnType.MISC,
}


def _date(value: date | str | None) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, date):
        return value
    for fmt in ("%d-%b-%Y", "%Y-%m-%d", "%d-%m-%Y"):
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            continue
    raise StatementParseError(f"unrecognised date: {value!r}")


def _enum_value(v: object) -> str:
    return getattr(v, "value", v)  # casparser may hand back enums or plain strings


class CasparserParser:
    name = "casparser"

    def __init__(self) -> None:
        import casparser

        self.name = f"casparser {casparser.__version__}"

    def parse(self, pdf: bytes, password: str) -> ParsedStatement:
        import casparser
        from casparser.exceptions import CASParseError, IncorrectPasswordError
        from casparser.types import CASData, NSDLCASData

        try:
            data = casparser.read_cas_pdf(io.BytesIO(pdf), password)
        except IncorrectPasswordError as exc:
            raise WrongPasswordError("Incorrect PDF password") from exc
        except CASParseError as exc:
            msg = str(exc)
            if "identify" in msg.lower():
                raise UnsupportedStatementError(
                    "Not a supported CAS (CAMS, KFintech, NSDL or CDSL)"
                ) from exc
            raise StatementParseError(f"Could not read this statement: {msg}") from exc
        printed = read_printed_facts(pdf, password)
        if isinstance(data, CASData):
            return self._from_mf(data, printed)
        if isinstance(data, NSDLCASData):
            return self._from_demat(data, printed)
        raise UnsupportedStatementError("Unrecognised statement type")  # pragma: no cover

    # --- CAMS / KFintech -----------------------------------------------------

    def _from_mf(self, data, printed: PrintedFacts) -> ParsedStatement:
        period_to = _date(data.statement_period.to)
        if period_to is None:
            raise StatementParseError("statement period not found")
        accounts: dict[str, ParsedAccount] = {}
        warnings = list(data.parse_warnings)
        for folio in data.folios:
            key, last4 = external_key("folio", folio.folio)
            account = accounts.get(key)
            if account is None:
                account = accounts[key] = ParsedAccount(
                    kind="folio",
                    institution=folio.amc,
                    external_key_hash=key,
                    external_last4=last4,
                    holder_pan_last4=pan_last4(folio.PAN),
                )
            for scheme in folio.schemes:
                isin = scheme.isin or printed.isin_by_scheme_code.get(scheme.rta_code)
                if not isin:
                    warnings.append(f"No ISIN for scheme {scheme.scheme!r}; matched by name")
                account.positions.append(
                    ParsedPosition(
                        name=scheme.scheme,
                        isin=isin,
                        asset_type=AssetType.MUTUAL_FUND,
                        units=Decimal(scheme.close),
                        nav=Decimal(scheme.valuation.nav),
                        value_paise=rupees_to_paise(scheme.valuation.value) or 0,
                        cost_paise=rupees_to_paise(scheme.valuation.cost),
                        transactions=[self._txn(t) for t in scheme.transactions],
                    )
                )
        return ParsedStatement(
            kind=StatementKind.MF_CAS,
            issuer=_enum_value(data.file_type),
            period_from=_date(data.statement_period.from_),
            period_to=period_to,
            accounts=list(accounts.values()),
            printed_total_paise=printed.grand_total_paise,
            parser=self.name,
            warnings=warnings,
        )

    @staticmethod
    def _txn(t) -> ParsedTxn:
        return ParsedTxn(
            txn_date=_date(t.date),
            txn_type=_TXN_MAP.get(_enum_value(t.type), TxnType.MISC),
            description=mask_numbers(t.description or ""),
            units=Decimal(t.units) if t.units is not None else None,
            amount_paise=rupees_to_paise(t.amount),
            nav=Decimal(t.nav) if t.nav is not None else None,
            balance_units=Decimal(t.balance) if t.balance is not None else None,
        )

    # --- NSDL / CDSL -----------------------------------------------------------

    def _from_demat(self, data, printed: PrintedFacts) -> ParsedStatement:
        period_to = _date(data.statement_period.to)
        if period_to is None:
            raise StatementParseError("statement period not found")
        accounts: dict[str, ParsedAccount] = {}
        sections: list[SectionCheck] = []
        for acc in data.accounts:
            holder = pan_last4(acc.owners[0].PAN) if acc.owners else None
            if acc.type == "Mutual Fund Folios":
                parsed = 0
                for mf in acc.mutual_funds:
                    key, last4 = external_key("folio", mf.folio or mf.isin)
                    account = accounts.setdefault(
                        key,
                        ParsedAccount(
                            kind="folio",
                            institution="Mutual fund folio",
                            external_key_hash=key,
                            external_last4=last4,
                            holder_pan_last4=holder,
                        ),
                    )
                    pos = self._mf_position(mf)
                    account.positions.append(pos)
                    parsed += pos.value_paise
                sections.append(
                    SectionCheck("Mutual fund folios", rupees_to_paise(acc.balance) or 0, parsed)
                )
                continue
            key, last4 = external_key("demat", f"{acc.dp_id}{acc.client_id}")
            account = ParsedAccount(
                kind="demat",
                institution=acc.name or acc.type,
                external_key_hash=key,
                external_last4=last4,
                holder_pan_last4=holder,
            )
            for eq in acc.equities:
                account.positions.append(
                    ParsedPosition(
                        name=eq.name or eq.isin,
                        isin=eq.isin,
                        asset_type=AssetType.STOCK_ETF_REIT,
                        units=Decimal(eq.num_shares),
                        nav=Decimal(eq.price),
                        value_paise=rupees_to_paise(eq.value) or 0,
                    )
                )
            for mf in acc.mutual_funds:
                account.positions.append(self._mf_position(mf))
            for bond in acc.bonds:
                account.positions.append(
                    ParsedPosition(
                        name=bond.name or bond.isin,
                        isin=bond.isin,
                        asset_type=AssetType.BOND_GSEC,
                        units=Decimal(bond.num_bonds),
                        nav=Decimal(bond.market_price) if bond.market_price else None,
                        value_paise=rupees_to_paise(bond.value) or 0,
                    )
                )
            accounts[key] = account
            sections.append(
                SectionCheck(account.label, rupees_to_paise(acc.balance) or 0, account.value_paise)
            )
        return ParsedStatement(
            kind=StatementKind.DEMAT_CAS,
            issuer=_enum_value(data.file_type),
            period_from=_date(data.statement_period.from_),
            period_to=period_to,
            accounts=list(accounts.values()),
            printed_total_paise=printed.grand_total_paise,
            parser=self.name,
            sections=sections,
            warnings=list(data.parse_warnings),
        )

    @staticmethod
    def _mf_position(mf) -> ParsedPosition:
        return ParsedPosition(
            name=mf.name or mf.isin,
            isin=mf.isin,
            asset_type=AssetType.MUTUAL_FUND,
            units=Decimal(mf.balance),
            nav=Decimal(mf.nav),
            value_paise=rupees_to_paise(mf.value) or 0,
            cost_paise=rupees_to_paise(mf.total_cost),
        )
