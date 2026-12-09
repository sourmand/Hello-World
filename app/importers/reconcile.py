"""Compare a parsed statement with what the ledger already holds.

- update: a position this ledger already imported (same account + ISIN)
- matched: a manual holding that looks like the same investment (ISIN or similar
  name, same member); the user may replace the manual value with the CAS value
- new: a position with no counterpart yet
- unmatched_manual: manual investment holdings nothing in the statement matched
"""

from __future__ import annotations

from dataclasses import dataclass, field
from difflib import SequenceMatcher

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.importers.model import ParsedAccount, ParsedPosition, ParsedStatement, normalise_name
from app.models import Account, AssetType, Holding, Source, StatementKind
from app.services.ledger import amount_of

NAME_MATCH_THRESHOLD = 75  # percent name similarity
_TYPES_BY_KIND = {
    StatementKind.MF_CAS: {AssetType.MUTUAL_FUND},
    StatementKind.DEMAT_CAS: {
        AssetType.MUTUAL_FUND,
        AssetType.STOCK_ETF_REIT,
        AssetType.BOND_GSEC,
    },
}


@dataclass(frozen=True)
class PositionRef:
    account_index: int
    position_index: int
    name: str
    isin: str | None
    value_paise: int
    account_label: str


@dataclass(frozen=True)
class ManualRef:
    holding_id: int
    name: str
    account_name: str
    member_name: str
    value_paise: int


@dataclass(frozen=True)
class Match:
    position: PositionRef
    manual: ManualRef
    score: int  # percent; 100 = same ISIN

    @property
    def difference_paise(self) -> int:
        return self.position.value_paise - self.manual.value_paise


@dataclass
class Reconciliation:
    updates: list[PositionRef] = field(default_factory=list)
    matched: list[Match] = field(default_factory=list)
    new: list[PositionRef] = field(default_factory=list)
    unmatched_manual: list[ManualRef] = field(default_factory=list)


def find_imported_holding(
    session: Session, household_id: int, account: ParsedAccount, position: ParsedPosition
) -> Holding | None:
    existing = session.scalars(
        select(Holding)
        .join(Holding.account)
        .where(
            Account.household_id == household_id,
            Account.external_key_hash == account.external_key_hash,
        )
    ).all()
    for h in existing:
        key = h.isin or f"name:{normalise_name(h.instrument_name)}"
        if key == position.key:
            return h
    return None


def _similarity(a: str, b: str) -> int:
    """Name similarity as a whole percentage (ints keep floats out of app code)."""
    matcher = SequenceMatcher(None, normalise_name(a), normalise_name(b))
    size = len(normalise_name(a)) + len(normalise_name(b))
    if size == 0:
        return 0
    matched = sum(block.size for block in matcher.get_matching_blocks())
    return (200 * matched) // size


def reconcile(
    session: Session,
    household_id: int,
    stmt: ParsedStatement,
    holder_members: dict[str | None, int | None],
) -> Reconciliation:
    rec = Reconciliation()
    types = _TYPES_BY_KIND[stmt.kind]
    manual = [
        h
        for h in session.scalars(
            select(Holding)
            .join(Holding.account)
            .where(
                Account.household_id == household_id,
                Holding.source == Source.MANUAL,
                Holding.closed_on.is_(None),
            )
        )
        if h.effective_asset_type in types
    ]

    candidates: list[tuple[float, PositionRef, Holding]] = []
    pending: list[PositionRef] = []
    for ai, account in enumerate(stmt.accounts):
        member_id = holder_members.get(account.holder_pan_last4)
        for pi, pos in enumerate(account.positions):
            ref = PositionRef(ai, pi, pos.name, pos.isin, pos.value_paise, account.label)
            if find_imported_holding(session, household_id, account, pos) is not None:
                rec.updates.append(ref)
                continue
            pending.append(ref)
            for h in manual:
                if member_id is not None and h.account.holder_member_id != member_id:
                    continue
                if pos.isin and h.isin == pos.isin:
                    score = 100
                else:
                    score = _similarity(pos.name, h.instrument_name)
                if score >= NAME_MATCH_THRESHOLD:
                    candidates.append((score, ref, h))

    used_positions: set[tuple[int, int]] = set()
    used_manual: set[int] = set()
    for score, ref, h in sorted(candidates, key=lambda c: -c[0]):
        pkey = (ref.account_index, ref.position_index)
        if pkey in used_positions or h.id in used_manual:
            continue
        used_positions.add(pkey)
        used_manual.add(h.id)
        rec.matched.append(Match(ref, _manual_ref(h), score))
    rec.new = [r for r in pending if (r.account_index, r.position_index) not in used_positions]
    rec.unmatched_manual = [_manual_ref(h) for h in manual if h.id not in used_manual]
    return rec


def _manual_ref(h: Holding) -> ManualRef:
    return ManualRef(
        holding_id=h.id,
        name=h.instrument_name,
        account_name=h.account.name,
        member_name=h.account.holder.name,
        value_paise=amount_of(h),
    )
