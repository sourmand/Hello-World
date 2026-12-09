"""Manual-entry services: households, members, accounts and holdings.

Services flush but do not commit; the caller owns the transaction.
Every holding save also upserts that month's snapshot, so history is kept.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import STALE_AFTER_DAYS, today_ist
from app.models import (
    Account,
    AssetType,
    Holding,
    Household,
    Kind,
    Liquidity,
    Member,
    Snapshot,
    Source,
)

_UNSET: Any = object()
_AMOUNT_FIELDS = ("value_paise", "outstanding_paise", "cover_amount_paise")


class LedgerError(ValueError):
    """A request the ledger refuses (bad input or a broken invariant)."""


def _require_paise(amount: object) -> int:
    if isinstance(amount, bool) or not isinstance(amount, int):
        raise TypeError(f"amount must be int paise, got {type(amount).__name__}")
    return amount


def _clean(text: str | None, field: str) -> str:
    value = (text or "").strip()
    if not value:
        raise LedgerError(f"{field} is required")
    return value


def _check_lock(liquidity: Liquidity | None, unlock_date: date | None) -> None:
    if unlock_date is not None and liquidity != Liquidity.LOCKED:
        raise LedgerError("an unlock date only applies to a locked account or holding")


def month_start(d: date) -> date:
    return d.replace(day=1)


def is_stale(source: Source, as_of: date, on: date | None = None) -> bool:
    """A manual value is stale when its as-of date is more than STALE_AFTER_DAYS old."""
    on = on or today_ist()
    return source == Source.MANUAL and (on - as_of).days > STALE_AFTER_DAYS


def default_source_ref(on: date | None = None) -> str:
    return f"manual entry {(on or today_ist()).isoformat()}"


# --- households and members -------------------------------------------------


def create_household(session: Session, name: str) -> Household:
    household = Household(name=_clean(name, "household name"))
    session.add(household)
    session.flush()
    return household


def get_household(session: Session) -> Household | None:
    """Phase 0 is one household: return the first one, if any."""
    return session.scalars(select(Household).order_by(Household.id).limit(1)).first()


def rename_household(session: Session, household_id: int, name: str) -> Household:
    household = _get(session, Household, household_id)
    household.name = _clean(name, "household name")
    session.flush()
    return household


def add_member(session: Session, household_id: int, name: str) -> Member:
    _get(session, Household, household_id)
    name = _clean(name, "member name")
    _ensure_unique_member(session, household_id, name)
    member = Member(household_id=household_id, name=name)
    session.add(member)
    session.flush()
    return member


def rename_member(session: Session, member_id: int, name: str) -> Member:
    member = _get(session, Member, member_id)
    name = _clean(name, "member name")
    if name != member.name:
        _ensure_unique_member(session, member.household_id, name)
    member.name = name
    session.flush()
    return member


def delete_member(session: Session, member_id: int) -> None:
    member = _get(session, Member, member_id)
    if member.accounts:
        raise LedgerError(f"{member.name} still holds accounts; move or delete them first")
    session.delete(member)
    session.flush()


def _ensure_unique_member(session: Session, household_id: int, name: str) -> None:
    exists = session.scalar(
        select(Member.id).where(Member.household_id == household_id, Member.name == name)
    )
    if exists:
        raise LedgerError(f"a member named {name!r} already exists")


# --- accounts ---------------------------------------------------------------


def add_account(
    session: Session,
    *,
    household_id: int,
    holder_member_id: int,
    name: str,
    institution: str,
    asset_type: AssetType,
    liquidity: Liquidity | None = None,
    unlock_date: date | None = None,
    source: Source = Source.MANUAL,
    notes: str | None = None,
) -> Account:
    asset_type = AssetType(asset_type)
    _check_holder(session, household_id, holder_member_id)
    liquidity = Liquidity(liquidity) if liquidity else asset_type.default_liquidity
    _check_lock(liquidity, unlock_date)
    account = Account(
        household_id=household_id,
        holder_member_id=holder_member_id,
        name=_clean(name, "account name"),
        institution=_clean(institution, "institution"),
        asset_type=asset_type,
        source=Source(source),
        liquidity=liquidity,
        unlock_date=unlock_date,
        notes=(notes or "").strip() or None,
    )
    session.add(account)
    session.flush()
    return account


def update_account(
    session: Session,
    account_id: int,
    *,
    holder_member_id: int = _UNSET,
    name: str = _UNSET,
    institution: str = _UNSET,
    asset_type: AssetType = _UNSET,
    liquidity: Liquidity = _UNSET,
    unlock_date: date | None = _UNSET,
    notes: str | None = _UNSET,
    is_active: bool = _UNSET,
) -> Account:
    account = _get(session, Account, account_id)
    if holder_member_id is not _UNSET:
        _check_holder(session, account.household_id, holder_member_id)
        account.holder_member_id = holder_member_id
    if name is not _UNSET:
        account.name = _clean(name, "account name")
    if institution is not _UNSET:
        account.institution = _clean(institution, "institution")
    if asset_type is not _UNSET:
        asset_type = AssetType(asset_type)
        if asset_type.kind != account.asset_type.kind and account.holdings:
            raise LedgerError(
                f"cannot change a {account.asset_type.kind} account to a {asset_type.kind} "
                "type while it has holdings"
            )
        account.asset_type = asset_type
    if liquidity is not _UNSET:
        account.liquidity = Liquidity(liquidity)
        if account.liquidity == Liquidity.LIQUID and unlock_date is _UNSET:
            account.unlock_date = None
    if unlock_date is not _UNSET:
        account.unlock_date = unlock_date
    _check_lock(account.liquidity, account.unlock_date)
    if notes is not _UNSET:
        account.notes = (notes or "").strip() or None
    if is_active is not _UNSET:
        account.is_active = bool(is_active)
    session.flush()
    return account


def delete_account(session: Session, account_id: int) -> None:
    session.delete(_get(session, Account, account_id))
    session.flush()


def list_accounts(session: Session, household_id: int) -> list[Account]:
    return list(
        session.scalars(
            select(Account).where(Account.household_id == household_id).order_by(Account.id)
        )
    )


def _check_holder(session: Session, household_id: int, member_id: int) -> None:
    member = session.get(Member, member_id)
    if member is None or member.household_id != household_id:
        raise LedgerError("the holder must be a member of this household")


# --- holdings ---------------------------------------------------------------


def add_holding(
    session: Session,
    *,
    account_id: int,
    instrument_name: str,
    amount_paise: int,
    as_of: date,
    units: Decimal | None = None,
    source: Source = Source.MANUAL,
    source_ref: str | None = None,
    liquidity: Liquidity | None = None,
    unlock_date: date | None = None,
) -> Holding:
    """Add a holding. amount_paise goes to the column for the account's kind:
    value (assets), outstanding (credit card, loan) or cover (insurance)."""
    account = _get(session, Account, account_id)
    amount_paise = _require_paise(amount_paise)
    _check_units(units)
    liquidity = Liquidity(liquidity) if liquidity else None
    _check_lock(liquidity, unlock_date)
    holding = Holding(
        account=account,
        instrument_name=_clean(instrument_name, "instrument name"),
        units=units,
        as_of=as_of,
        source=Source(source),
        source_ref=(source_ref or "").strip() or default_source_ref(),
        liquidity=liquidity,
        unlock_date=unlock_date,
    )
    _set_amount(holding, account.asset_type.kind, amount_paise)
    session.add(holding)
    session.flush()
    _upsert_snapshot(session, holding)
    return holding


def update_holding(
    session: Session,
    holding_id: int,
    *,
    instrument_name: str = _UNSET,
    amount_paise: int = _UNSET,
    as_of: date = _UNSET,
    units: Decimal | None = _UNSET,
    source: Source = _UNSET,
    source_ref: str = _UNSET,
    liquidity: Liquidity | None = _UNSET,
    unlock_date: date | None = _UNSET,
) -> Holding:
    holding = _get(session, Holding, holding_id)
    value_changed = False
    if instrument_name is not _UNSET:
        holding.instrument_name = _clean(instrument_name, "instrument name")
    if units is not _UNSET:
        _check_units(units)
        holding.units = units
    if amount_paise is not _UNSET:
        _set_amount(holding, holding.account.asset_type.kind, _require_paise(amount_paise))
        value_changed = True
    if as_of is not _UNSET:
        holding.as_of = as_of
        value_changed = True
    if source is not _UNSET:
        holding.source = Source(source)
    if source_ref is not _UNSET:
        holding.source_ref = (source_ref or "").strip() or default_source_ref()
    elif value_changed and holding.source == Source.MANUAL:
        holding.source_ref = default_source_ref()
    if liquidity is not _UNSET:
        holding.liquidity = Liquidity(liquidity) if liquidity else None
        if holding.liquidity != Liquidity.LOCKED and unlock_date is _UNSET:
            holding.unlock_date = None
    if unlock_date is not _UNSET:
        holding.unlock_date = unlock_date
    _check_lock(holding.liquidity, holding.unlock_date)
    session.flush()
    if value_changed:
        _upsert_snapshot(session, holding)
    return holding


def delete_holding(session: Session, holding_id: int) -> None:
    session.delete(_get(session, Holding, holding_id))
    session.flush()


def amount_of(row: Holding | Snapshot) -> int:
    """The one amount set on a holding or snapshot."""
    for field in _AMOUNT_FIELDS:
        value = getattr(row, field)
        if value is not None:
            return value
    raise LedgerError("row has no amount")  # pragma: no cover - blocked by CHECK


def _set_amount(row: Holding | Snapshot, kind: Kind, amount_paise: int) -> None:
    for field in _AMOUNT_FIELDS:
        setattr(row, field, None)
    if kind == Kind.INSURANCE and amount_paise < 0:
        raise LedgerError("insurance cover cannot be negative")
    setattr(row, kind.amount_field, amount_paise)


def _check_units(units: object) -> None:
    if units is not None and not isinstance(units, Decimal):
        raise TypeError("units must be a Decimal (never a float)")


def _upsert_snapshot(session: Session, holding: Holding) -> Snapshot:
    return record_snapshot(
        session,
        holding,
        as_of=holding.as_of,
        amount_paise=amount_of(holding),
        source=holding.source,
        source_ref=holding.source_ref,
    )


def record_snapshot(
    session: Session,
    holding: Holding,
    *,
    as_of: date,
    amount_paise: int,
    source: Source,
    source_ref: str,
) -> Snapshot:
    """Upsert the snapshot for the month of as_of. A later value already recorded
    for that month is kept (an older statement never overwrites a newer one)."""
    month = month_start(as_of)
    snap = session.scalar(
        select(Snapshot).where(Snapshot.holding_id == holding.id, Snapshot.month == month)
    )
    if snap is None:
        snap = Snapshot(month=month)
        holding.snapshots.append(snap)
    elif snap.as_of > as_of:
        return snap
    snap.as_of = as_of
    snap.source = source
    snap.source_ref = source_ref
    _set_amount(snap, holding.account.asset_type.kind, amount_paise)
    session.flush()
    return snap


def _get[T](session: Session, model: type[T], obj_id: int) -> T:
    obj = session.get(model, obj_id)
    if obj is None:
        raise LedgerError(f"{model.__name__} {obj_id} not found")
    return obj
