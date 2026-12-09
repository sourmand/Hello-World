"""Enumerations shared by models, services and UI."""

from __future__ import annotations

from enum import StrEnum


class AssetType(StrEnum):
    """Asset types from CLAUDE.md, in its order."""

    SAVINGS = "savings"
    FD = "fd"
    RD = "rd"
    MUTUAL_FUND = "mutual_fund"
    STOCK_ETF_REIT = "stock_etf_reit"
    BOND_GSEC = "bond_gsec"
    EPF_VPF = "epf_vpf"
    PPF = "ppf"
    NPS = "nps"
    INSURANCE = "insurance"
    PROPERTY = "property"
    GOLD = "gold"
    ESOP = "esop"
    CREDIT_CARD = "credit_card"
    LOAN = "loan"

    @property
    def label(self) -> str:
        return ASSET_TYPE_LABELS[self]

    @property
    def kind(self) -> Kind:
        return ASSET_KIND[self]

    @property
    def default_liquidity(self) -> Liquidity:
        return Liquidity.LOCKED if self in LOCKED_BY_DEFAULT else Liquidity.LIQUID


class Kind(StrEnum):
    ASSET = "asset"
    LIABILITY = "liability"
    INSURANCE = "insurance"

    @property
    def amount_field(self) -> str:
        """The holding column that stores this kind's amount."""
        return {
            Kind.ASSET: "value_paise",
            Kind.LIABILITY: "outstanding_paise",
            Kind.INSURANCE: "cover_amount_paise",
        }[self]


class Source(StrEnum):
    AA = "aa"
    UPLOAD = "upload"
    MANUAL = "manual"


class Liquidity(StrEnum):
    LIQUID = "liquid"
    LOCKED = "locked"


class CashFlowKind(StrEnum):
    INCOME = "income"
    EXPENSE = "expense"
    TRANSFER = "transfer"


ASSET_TYPE_LABELS: dict[AssetType, str] = {
    AssetType.SAVINGS: "Savings",
    AssetType.FD: "FD",
    AssetType.RD: "RD",
    AssetType.MUTUAL_FUND: "Mutual fund",
    AssetType.STOCK_ETF_REIT: "Stock / ETF / REIT",
    AssetType.BOND_GSEC: "Bond / G-sec",
    AssetType.EPF_VPF: "EPF / VPF",
    AssetType.PPF: "PPF",
    AssetType.NPS: "NPS",
    AssetType.INSURANCE: "Insurance",
    AssetType.PROPERTY: "Property",
    AssetType.GOLD: "Gold",
    AssetType.ESOP: "ESOP",
    AssetType.CREDIT_CARD: "Credit card",
    AssetType.LOAN: "Loan",
}

ASSET_KIND: dict[AssetType, Kind] = {
    **{t: Kind.ASSET for t in AssetType},
    AssetType.INSURANCE: Kind.INSURANCE,
    AssetType.CREDIT_CARD: Kind.LIABILITY,
    AssetType.LOAN: Kind.LIABILITY,
}

LOCKED_BY_DEFAULT: frozenset[AssetType] = frozenset(
    {AssetType.EPF_VPF, AssetType.PPF, AssetType.NPS}
)


class StatementKind(StrEnum):
    MF_CAS = "mf_cas"  # CAMS / KFintech folio statement
    DEMAT_CAS = "demat_cas"  # NSDL / CDSL depository statement


class TxnType(StrEnum):
    """Instrument transaction types (mirrors the CAS vocabulary)."""

    PURCHASE = "purchase"
    PURCHASE_SIP = "purchase_sip"
    REDEMPTION = "redemption"
    SWITCH_IN = "switch_in"
    SWITCH_IN_MERGER = "switch_in_merger"
    SWITCH_OUT = "switch_out"
    SWITCH_OUT_MERGER = "switch_out_merger"
    DIVIDEND_PAYOUT = "dividend_payout"
    DIVIDEND_REINVEST = "dividend_reinvest"
    BONUS = "bonus"
    GIFT_IN = "gift_in"
    GIFT_OUT = "gift_out"
    TRANSMISSION_IN = "transmission_in"
    TRANSMISSION_OUT = "transmission_out"
    STAMP_DUTY = "stamp_duty"
    STT = "stt"
    TDS = "tds"
    SEGREGATION = "segregation"
    REVERSAL = "reversal"
    MISC = "misc"

    @property
    def adds_lot(self) -> bool:
        return self in LOT_OPENING

    @property
    def consumes_lots(self) -> bool:
        return self in LOT_CLOSING


LOT_OPENING: frozenset[TxnType] = frozenset(
    {
        TxnType.PURCHASE,
        TxnType.PURCHASE_SIP,
        TxnType.SWITCH_IN,
        TxnType.SWITCH_IN_MERGER,
        TxnType.DIVIDEND_REINVEST,
        TxnType.BONUS,
        TxnType.GIFT_IN,
        TxnType.TRANSMISSION_IN,
        TxnType.SEGREGATION,
    }
)
LOT_CLOSING: frozenset[TxnType] = frozenset(
    {
        TxnType.REDEMPTION,
        TxnType.SWITCH_OUT,
        TxnType.SWITCH_OUT_MERGER,
        TxnType.GIFT_OUT,
        TxnType.TRANSMISSION_OUT,
    }
)
