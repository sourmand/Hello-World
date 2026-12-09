"""SQLAlchemy tables. Money is always integer paise (BigInteger); never floats.

Enums are stored as strings with CHECK constraints (no native enum types), so the
same schema runs on SQLite and Postgres.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    MetaData,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy import Enum as SAEnum
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from app.models.enums import AssetType, CashFlowKind, Liquidity, Source, StatementKind, TxnType


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _enum(enum_cls: type[StrEnum], name: str) -> SAEnum:
    return SAEnum(
        enum_cls,
        name=name,
        native_enum=False,
        create_constraint=True,
        validate_strings=True,
        length=20,
        values_callable=lambda e: [m.value for m in e],
    )


# Exactly one of the three amount columns is set on a holding or snapshot.
_ONE_AMOUNT = (
    "(CASE WHEN value_paise IS NOT NULL THEN 1 ELSE 0 END"
    " + CASE WHEN outstanding_paise IS NOT NULL THEN 1 ELSE 0 END"
    " + CASE WHEN cover_amount_paise IS NOT NULL THEN 1 ELSE 0 END) = 1"
)


# Stable constraint names, so migrations can drop and alter them on SQLite and Postgres.
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class Household(Base):
    __tablename__ = "household"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    members: Mapped[list[Member]] = relationship(
        back_populates="household", cascade="all, delete-orphan", order_by="Member.id"
    )
    accounts: Mapped[list[Account]] = relationship(
        back_populates="household", cascade="all, delete-orphan", order_by="Account.id"
    )


class Member(Base):
    __tablename__ = "member"
    __table_args__ = (UniqueConstraint("household_id", "name", name="uq_member_household_name"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    household_id: Mapped[int] = mapped_column(ForeignKey("household.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    household: Mapped[Household] = relationship(back_populates="members")
    accounts: Mapped[list[Account]] = relationship(back_populates="holder")


class Account(Base):
    __tablename__ = "account"
    __table_args__ = (
        CheckConstraint("unlock_date IS NULL OR liquidity = 'locked'", name="unlock_needs_locked"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    household_id: Mapped[int] = mapped_column(ForeignKey("household.id", ondelete="CASCADE"))
    holder_member_id: Mapped[int] = mapped_column(ForeignKey("member.id", ondelete="RESTRICT"))
    name: Mapped[str] = mapped_column(String(120))
    institution: Mapped[str] = mapped_column(String(120))
    asset_type: Mapped[AssetType] = mapped_column(_enum(AssetType, "asset_type"))
    source: Mapped[Source] = mapped_column(_enum(Source, "account_source"), default=Source.MANUAL)
    liquidity: Mapped[Liquidity] = mapped_column(_enum(Liquidity, "account_liquidity"))
    unlock_date: Mapped[date | None] = mapped_column(Date)
    notes: Mapped[str | None] = mapped_column(Text)
    # Imported accounts (folio / demat): keyed by an HMAC of the number, never the number.
    external_key_hash: Mapped[str | None] = mapped_column(String(64), index=True)
    external_last4: Mapped[str | None] = mapped_column(String(4))
    is_active: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )

    household: Mapped[Household] = relationship(back_populates="accounts")
    holder: Mapped[Member] = relationship(back_populates="accounts")
    holdings: Mapped[list[Holding]] = relationship(
        back_populates="account", cascade="all, delete-orphan", order_by="Holding.id"
    )


class Holding(Base):
    """Current value of one instrument in an account.

    The amount lives in exactly one column, chosen by the account's asset type:
    value_paise (assets), outstanding_paise (credit cards, loans) or
    cover_amount_paise (insurance, never counted in net worth).
    liquidity/unlock_date override the account's when set.
    """

    __tablename__ = "holding"
    __table_args__ = (
        CheckConstraint(_ONE_AMOUNT, name="one_amount"),
        CheckConstraint(
            "cover_amount_paise IS NULL OR cover_amount_paise >= 0", name="cover_non_negative"
        ),
        CheckConstraint("unlock_date IS NULL OR liquidity = 'locked'", name="unlock_needs_locked"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("account.id", ondelete="CASCADE"))
    instrument_name: Mapped[str] = mapped_column(String(200))
    units: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    value_paise: Mapped[int | None] = mapped_column(BigInteger)
    outstanding_paise: Mapped[int | None] = mapped_column(BigInteger)
    cover_amount_paise: Mapped[int | None] = mapped_column(BigInteger)
    as_of: Mapped[date] = mapped_column(Date)
    source: Mapped[Source] = mapped_column(_enum(Source, "holding_source"))
    source_ref: Mapped[str] = mapped_column(String(255))
    liquidity: Mapped[Liquidity | None] = mapped_column(_enum(Liquidity, "holding_liquidity"))
    unlock_date: Mapped[date | None] = mapped_column(Date)
    isin: Mapped[str | None] = mapped_column(String(12), index=True)
    # Overrides the account's asset type for net-worth grouping (a demat account
    # holds stocks, ETFs, bonds and MF units). Its kind must match the account's.
    asset_type: Mapped[AssetType | None] = mapped_column(_enum(AssetType, "holding_asset_type"))
    nav: Mapped[Decimal | None] = mapped_column(Numeric(18, 6))
    # Set when a holding is retired (e.g. a manual entry replaced by a CAS import).
    # Net worth ignores it on and after this date; earlier dates still count it.
    closed_on: Mapped[date | None] = mapped_column(Date)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )

    account: Mapped[Account] = relationship(back_populates="holdings")
    snapshots: Mapped[list[Snapshot]] = relationship(
        back_populates="holding", cascade="all, delete-orphan", order_by="Snapshot.month"
    )
    transactions: Mapped[list[InstrumentTxn]] = relationship(
        back_populates="holding",
        cascade="all, delete-orphan",
        order_by="(InstrumentTxn.txn_date, InstrumentTxn.seq)",
    )
    lots: Mapped[list[Lot]] = relationship(
        back_populates="holding", cascade="all, delete-orphan", order_by="Lot.seq"
    )

    @property
    def effective_asset_type(self) -> AssetType:
        return self.asset_type or self.account.asset_type


class Snapshot(Base):
    """Monthly snapshot: one row per holding per month (month = first day of the month).

    Saving a holding value upserts the snapshot for the month of its as_of date.
    """

    __tablename__ = "snapshot"
    __table_args__ = (
        UniqueConstraint("holding_id", "month", name="uq_snapshot_holding_month"),
        CheckConstraint(_ONE_AMOUNT, name="one_amount"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    holding_id: Mapped[int] = mapped_column(ForeignKey("holding.id", ondelete="CASCADE"))
    month: Mapped[date] = mapped_column(Date)
    as_of: Mapped[date] = mapped_column(Date)
    value_paise: Mapped[int | None] = mapped_column(BigInteger)
    outstanding_paise: Mapped[int | None] = mapped_column(BigInteger)
    cover_amount_paise: Mapped[int | None] = mapped_column(BigInteger)
    source: Mapped[Source] = mapped_column(_enum(Source, "snapshot_source"))
    source_ref: Mapped[str] = mapped_column(String(255))
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )

    holding: Mapped[Holding] = relationship(back_populates="snapshots")


class CashFlow(Base):
    """Income, expense or transfer, for the savings rate (no UI until a later milestone).

    amount_paise is signed: positive = money in, negative = money out.
    """

    __tablename__ = "cash_flow"

    id: Mapped[int] = mapped_column(primary_key=True)
    household_id: Mapped[int] = mapped_column(ForeignKey("household.id", ondelete="CASCADE"))
    account_id: Mapped[int | None] = mapped_column(ForeignKey("account.id", ondelete="SET NULL"))
    member_id: Mapped[int | None] = mapped_column(ForeignKey("member.id", ondelete="SET NULL"))
    occurred_on: Mapped[date] = mapped_column(Date)
    kind: Mapped[CashFlowKind] = mapped_column(_enum(CashFlowKind, "cash_flow_kind"))
    amount_paise: Mapped[int] = mapped_column(BigInteger)
    category: Mapped[str | None] = mapped_column(String(80))
    description: Mapped[str | None] = mapped_column(String(255))
    source: Mapped[Source] = mapped_column(_enum(Source, "cash_flow_source"))
    source_ref: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class MemberPan(Base):
    """Last 4 characters of a member's PAN, used to map statement holders.

    The full PAN is never stored. A member may have more than one.
    """

    __tablename__ = "member_pan"
    __table_args__ = (
        UniqueConstraint("member_id", "pan_last4", name="uq_member_pan_member_last4"),
        CheckConstraint("length(pan_last4) = 4", name="four_chars"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    member_id: Mapped[int] = mapped_column(ForeignKey("member.id", ondelete="CASCADE"))
    pan_last4: Mapped[str] = mapped_column(String(4))

    member: Mapped[Member] = relationship()


class ImportBatch(Base):
    """One imported statement file. The file itself and its password are never stored."""

    __tablename__ = "import_batch"
    __table_args__ = (
        UniqueConstraint("household_id", "file_sha256", name="uq_import_batch_household_file"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    household_id: Mapped[int] = mapped_column(ForeignKey("household.id", ondelete="CASCADE"))
    kind: Mapped[StatementKind] = mapped_column(_enum(StatementKind, "statement_kind"))
    issuer: Mapped[str] = mapped_column(String(20))
    file_sha256: Mapped[str] = mapped_column(String(64))
    period_from: Mapped[date | None] = mapped_column(Date)
    period_to: Mapped[date] = mapped_column(Date)
    printed_total_paise: Mapped[int] = mapped_column(BigInteger)
    parsed_total_paise: Mapped[int] = mapped_column(BigInteger)
    accounts_count: Mapped[int] = mapped_column()
    positions_count: Mapped[int] = mapped_column()
    txns_added: Mapped[int] = mapped_column()
    parser: Mapped[str] = mapped_column(String(60))
    imported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class InstrumentTxn(Base):
    """A transaction on a holding (from a statement). units and amount are signed:
    positive adds units / money in, negative removes. natural_key makes re-imports no-ops."""

    __tablename__ = "instrument_txn"

    id: Mapped[int] = mapped_column(primary_key=True)
    holding_id: Mapped[int] = mapped_column(ForeignKey("holding.id", ondelete="CASCADE"))
    txn_date: Mapped[date] = mapped_column(Date)
    seq: Mapped[int] = mapped_column(default=0)  # order within the statement, same day
    txn_type: Mapped[TxnType] = mapped_column(_enum(TxnType, "txn_type"))
    description: Mapped[str] = mapped_column(String(255))
    units: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    amount_paise: Mapped[int | None] = mapped_column(BigInteger)
    nav: Mapped[Decimal | None] = mapped_column(Numeric(18, 6))
    balance_units: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    import_batch_id: Mapped[int | None] = mapped_column(
        ForeignKey("import_batch.id", ondelete="SET NULL")
    )
    natural_key: Mapped[str] = mapped_column(String(64), unique=True)

    holding: Mapped[Holding] = relationship(back_populates="transactions")


class Lot(Base):
    """A purchase lot, rebuilt from a holding's transactions (FIFO).

    cost_paise is None when the statement does not carry the cost (e.g. an opening
    balance with no purchase history, or demat shares).
    """

    __tablename__ = "lot"

    id: Mapped[int] = mapped_column(primary_key=True)
    holding_id: Mapped[int] = mapped_column(ForeignKey("holding.id", ondelete="CASCADE"))
    seq: Mapped[int] = mapped_column()
    acquired_on: Mapped[date | None] = mapped_column(Date)
    source_txn_id: Mapped[int | None] = mapped_column(
        ForeignKey("instrument_txn.id", ondelete="SET NULL")
    )
    units: Mapped[Decimal] = mapped_column(Numeric(20, 6))
    cost_paise: Mapped[int | None] = mapped_column(BigInteger)
    units_remaining: Mapped[Decimal] = mapped_column(Numeric(20, 6))
    cost_remaining_paise: Mapped[int | None] = mapped_column(BigInteger)

    holding: Mapped[Holding] = relationship(back_populates="lots")
    disposals: Mapped[list[LotDisposal]] = relationship(
        back_populates="lot", cascade="all, delete-orphan", order_by="LotDisposal.id"
    )


class LotDisposal(Base):
    """Units taken out of a lot by a redemption / switch-out, with their cost."""

    __tablename__ = "lot_disposal"

    id: Mapped[int] = mapped_column(primary_key=True)
    lot_id: Mapped[int] = mapped_column(ForeignKey("lot.id", ondelete="CASCADE"))
    txn_id: Mapped[int] = mapped_column(ForeignKey("instrument_txn.id", ondelete="CASCADE"))
    disposed_on: Mapped[date] = mapped_column(Date)
    units: Mapped[Decimal] = mapped_column(Numeric(20, 6))
    cost_paise: Mapped[int | None] = mapped_column(BigInteger)

    lot: Mapped[Lot] = relationship(back_populates="disposals")
