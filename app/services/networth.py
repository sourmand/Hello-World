"""Net worth on a date: assets minus liabilities, split liquid/locked, by type and member.

Each holding contributes its latest monthly snapshot whose as_of is on or before the
requested date, unless the holding was closed on or before that date. Insurance
cover is reported separately and never counted.
Every figure carries the oldest as-of date among the values it sums, and a stale
flag if any of them is a manual value more than STALE_AFTER_DAYS old.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy import or_, select
from sqlalchemy.orm import Session, joinedload

from app.config import today_ist
from app.models import Account, AssetType, Holding, Kind, Liquidity, Snapshot, Source
from app.services.ledger import amount_of, is_stale


@dataclass(frozen=True)
class Line:
    """One holding's contribution. signed_paise is negative for liabilities."""

    holding_id: int
    account_name: str
    institution: str
    instrument_name: str
    member_name: str
    asset_type: AssetType
    kind: Kind
    liquidity: Liquidity
    amount_paise: int
    as_of: date
    source: Source
    source_ref: str
    stale: bool

    @property
    def signed_paise(self) -> int:
        if self.kind == Kind.LIABILITY:
            return -self.amount_paise
        if self.kind == Kind.INSURANCE:
            return 0
        return self.amount_paise


@dataclass(frozen=True)
class Figure:
    amount_paise: int = 0
    as_of: date | None = None  # oldest as-of date among the values summed
    stale: bool = False
    count: int = 0

    def plus(self, amount_paise: int, as_of: date, stale: bool) -> Figure:
        oldest = as_of if self.as_of is None else min(self.as_of, as_of)
        return Figure(self.amount_paise + amount_paise, oldest, self.stale or stale, self.count + 1)


@dataclass(frozen=True)
class NetWorth:
    as_of: date
    total: Figure
    assets: Figure
    liabilities: Figure  # positive amount owed
    liquid: Figure
    locked: Figure
    insurance_cover: Figure  # shown for information, excluded from net worth
    by_asset_type: dict[AssetType, Figure] = field(default_factory=dict)
    by_member: dict[str, Figure] = field(default_factory=dict)
    lines: list[Line] = field(default_factory=list)


def effective_liquidity(holding: Holding, on: date) -> Liquidity:
    """Holding override, else account. A locked value whose unlock date has arrived is liquid."""
    if holding.liquidity is not None:
        liquidity, unlock = holding.liquidity, holding.unlock_date
    else:
        liquidity, unlock = holding.account.liquidity, holding.account.unlock_date
    if liquidity == Liquidity.LOCKED and unlock is not None and unlock <= on:
        return Liquidity.LIQUID
    return liquidity


def _latest_snapshots(session: Session, household_id: int, on: date) -> Iterable[Snapshot]:
    rows = session.scalars(
        select(Snapshot)
        .join(Snapshot.holding)
        .join(Holding.account)
        .where(
            Account.household_id == household_id,
            Snapshot.as_of <= on,
            or_(Holding.closed_on.is_(None), Holding.closed_on > on),
        )
        .options(
            joinedload(Snapshot.holding).joinedload(Holding.account).joinedload(Account.holder)
        )
        .order_by(Snapshot.holding_id, Snapshot.as_of)
    )
    latest: dict[int, Snapshot] = {}
    for snap in rows:
        latest[snap.holding_id] = snap  # ordered by as_of, so the last one wins
    return latest.values()


def net_worth(session: Session, household_id: int, as_of: date | None = None) -> NetWorth:
    on = as_of or today_ist()
    lines: list[Line] = []
    for snap in _latest_snapshots(session, household_id, on):
        holding = snap.holding
        account = holding.account
        lines.append(
            Line(
                holding_id=holding.id,
                account_name=account.name,
                institution=account.institution,
                instrument_name=holding.instrument_name,
                member_name=account.holder.name,
                asset_type=holding.effective_asset_type,
                kind=account.asset_type.kind,
                liquidity=effective_liquidity(holding, on),
                amount_paise=amount_of(snap),
                as_of=snap.as_of,
                source=snap.source,
                source_ref=snap.source_ref,
                stale=is_stale(snap.source, snap.as_of, on),
            )
        )
    lines.sort(key=lambda ln: (ln.member_name, ln.asset_type.value, ln.account_name, ln.holding_id))

    total = assets = liabilities = liquid = locked = cover = Figure()
    by_type: dict[AssetType, Figure] = defaultdict(Figure)
    by_member: dict[str, Figure] = defaultdict(Figure)
    for ln in lines:
        if ln.kind == Kind.INSURANCE:
            cover = cover.plus(ln.amount_paise, ln.as_of, ln.stale)
            continue
        signed = ln.signed_paise
        total = total.plus(signed, ln.as_of, ln.stale)
        if ln.kind == Kind.ASSET:
            assets = assets.plus(ln.amount_paise, ln.as_of, ln.stale)
        else:
            liabilities = liabilities.plus(ln.amount_paise, ln.as_of, ln.stale)
        if ln.liquidity == Liquidity.LIQUID:
            liquid = liquid.plus(signed, ln.as_of, ln.stale)
        else:
            locked = locked.plus(signed, ln.as_of, ln.stale)
        by_type[ln.asset_type] = by_type[ln.asset_type].plus(signed, ln.as_of, ln.stale)
        by_member[ln.member_name] = by_member[ln.member_name].plus(signed, ln.as_of, ln.stale)

    ordered_types = {t: by_type[t] for t in AssetType if t in by_type}
    return NetWorth(
        as_of=on,
        total=total,
        assets=assets,
        liabilities=liabilities,
        liquid=liquid,
        locked=locked,
        insurance_cover=cover,
        by_asset_type=ordered_types,
        by_member=dict(sorted(by_member.items())),
        lines=lines,
    )
