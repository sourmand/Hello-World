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
