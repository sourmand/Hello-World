"""CAS import flow: preview (parse, validate, map holders, reconcile), then apply.

Nothing is written until apply(). The password is used once, in memory, and is
never stored or logged; the PDF bytes are hashed and then dropped.
"""

from __future__ import annotations

import hashlib
from collections import Counter
from dataclasses import dataclass, field
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.importers.lots import rebuild_lots
from app.importers.model import ParsedAccount, ParsedStatement, SectionCheck
from app.importers.parsers import StatementParser, default_parser
from app.importers.reconcile import Reconciliation, find_imported_holding, reconcile
from app.models import (
    Account,
    AssetType,
    Holding,
    ImportBatch,
    InstrumentTxn,
    Liquidity,
    MemberPan,
    Source,
    StatementKind,
)
from app.services.ledger import LedgerError, amount_of, record_snapshot


@dataclass
class Validation:
    printed_total_paise: int | None
    parsed_total_paise: int
    sections: list[SectionCheck]

    @property
    def difference_paise(self) -> int | None:
        if self.printed_total_paise is None:
            return None
        return self.parsed_total_paise - self.printed_total_paise

    @property
    def failed_sections(self) -> list[SectionCheck]:
        return [s for s in self.sections if s.difference_paise != 0]

    @property
    def ok(self) -> bool:
        return self.difference_paise == 0 and not self.failed_sections

    @property
    def problems(self) -> list[str]:
        out = []
        if self.printed_total_paise is None:
            out.append("The statement's printed total could not be found.")
        elif self.difference_paise:
            out.append(
                f"Parsed total differs from the printed total by {self.difference_paise} paise."
            )
        for s in self.failed_sections:
            out.append(f"{s.label}: parsed differs from printed by {s.difference_paise} paise.")
        return out


def validate(stmt: ParsedStatement) -> Validation:
    return Validation(stmt.printed_total_paise, stmt.parsed_total_paise, list(stmt.sections))


@dataclass
class ImportPreview:
    statement: ParsedStatement
    file_sha256: str
    validation: Validation
    already_imported: bool
    holders: dict[str | None, int | None]  # PAN last 4 -> member id (None = ask the user)
    reconciliation: Reconciliation

    @property
    def source_ref(self) -> str:
        return f"sha256:{self.file_sha256[:12]} {self.statement.period_label}"

    @property
    def unknown_holders(self) -> list[str | None]:
        return [pan for pan, member in self.holders.items() if member is None]

    @property
    def can_apply(self) -> bool:
        return self.validation.ok and not self.already_imported


@dataclass
class ImportResult:
    batch_id: int | None
    noop: bool = False
    accounts_created: int = 0
    holdings_created: int = 0
    holdings_updated: int = 0
    holdings_zeroed: int = 0
    txns_added: int = 0
    manual_replaced: int = 0
    warnings: list[str] = field(default_factory=list)


def sha256(pdf: bytes) -> str:
    return hashlib.sha256(pdf).hexdigest()


def preview_pdf(
    session: Session,
    household_id: int,
    pdf: bytes,
    password: str,
    parser: StatementParser | None = None,
) -> ImportPreview:
    stmt = (parser or default_parser()).parse(pdf, password)
    return preview_statement(session, household_id, stmt, sha256(pdf))


def resolve_holders(
    session: Session, household_id: int, stmt: ParsedStatement
) -> dict[str | None, int | None]:
    pans = {a.holder_pan_last4 for a in stmt.accounts}
    # A folio without a PAN belongs to the statement's only PAN, if there is just one.
    known = {p for p in pans if p}
    if None in pans and len(known) == 1:
        only = next(iter(known))
        for a in stmt.accounts:
            a.holder_pan_last4 = a.holder_pan_last4 or only
        pans = known
    rows = session.execute(
        select(MemberPan.pan_last4, MemberPan.member_id)
        .join(MemberPan.member)
        .where(MemberPan.member.has(household_id=household_id))
    ).all()
    by_pan: dict[str, set[int]] = {}
    for pan, member_id in rows:
        by_pan.setdefault(pan, set()).add(member_id)
    out: dict[str | None, int | None] = {}
    for pan in sorted(pans, key=lambda p: p or ""):
        members = by_pan.get(pan or "", set())
        out[pan] = next(iter(members)) if len(members) == 1 else None  # ambiguous -> ask
    return out


def preview_statement(
    session: Session, household_id: int, stmt: ParsedStatement, file_sha256: str
) -> ImportPreview:
    already = session.scalar(
        select(ImportBatch.id).where(
            ImportBatch.household_id == household_id, ImportBatch.file_sha256 == file_sha256
        )
    )
    holders = resolve_holders(session, household_id, stmt)
    return ImportPreview(
        statement=stmt,
        file_sha256=file_sha256,
        validation=validate(stmt),
        already_imported=already is not None,
        holders=holders,
        reconciliation=reconcile(session, household_id, stmt, holders),
    )


def _natural_key(holding_id: int, t, occurrence: int) -> str:
    raw = f"{holding_id}|{t.txn_date}|{t.txn_type.value}|{t.units}|{t.amount_paise}|{occurrence}"
    return hashlib.sha256(raw.encode()).hexdigest()


def _account_for(
    session: Session, household_id: int, pa: ParsedAccount, member_id: int, kind: StatementKind
) -> tuple[Account, bool]:
    account = session.scalar(
        select(Account).where(
            Account.household_id == household_id,
            Account.external_key_hash == pa.external_key_hash,
        )
    )
    if account is not None:
        return account, False
    asset_type = AssetType.MUTUAL_FUND if pa.kind == "folio" else AssetType.STOCK_ETF_REIT
    name = f"{pa.institution} folio …{pa.external_last4}"
    if pa.kind == "demat":
        name = f"{pa.institution} demat …{pa.external_last4}"
    account = Account(
        household_id=household_id,
        holder_member_id=member_id,
        name=name[:120],
        institution=pa.institution[:120],
        asset_type=asset_type,
        source=Source.UPLOAD,
        liquidity=Liquidity.LIQUID,
        external_key_hash=pa.external_key_hash,
        external_last4=pa.external_last4,
    )
    session.add(account)
    session.flush()
    return account, True


def apply(
    session: Session,
    household_id: int,
    preview: ImportPreview,
    *,
    holder_choices: dict[str | None, int] | None = None,
    replace_manual_ids: set[int] | frozenset[int] = frozenset(),
) -> ImportResult:
    """Write a validated statement into the ledger. Flushes; the caller commits."""
    if preview.already_imported or session.scalar(
        select(ImportBatch.id).where(
            ImportBatch.household_id == household_id,
            ImportBatch.file_sha256 == preview.file_sha256,
        )
    ):
        return ImportResult(batch_id=None, noop=True)
    if not preview.validation.ok:
        raise LedgerError("Import refused: " + " ".join(preview.validation.problems))

    stmt = preview.statement
    holders = {**preview.holders, **(holder_choices or {})}
    missing = [pan for pan in holders if holders[pan] is None]
    if missing:
        raise LedgerError("Choose a household member for every statement holder first.")

    result = ImportResult(batch_id=None)
    for pan, member_id in holders.items():
        if pan and not session.scalar(
            select(MemberPan.id).where(MemberPan.member_id == member_id, MemberPan.pan_last4 == pan)
        ):
            session.add(MemberPan(member_id=member_id, pan_last4=pan))

    batch = ImportBatch(
        household_id=household_id,
        kind=stmt.kind,
        issuer=stmt.issuer,
        file_sha256=preview.file_sha256,
        period_from=stmt.period_from,
        period_to=stmt.period_to,
        printed_total_paise=stmt.printed_total_paise or 0,
        parsed_total_paise=stmt.parsed_total_paise,
        accounts_count=len(stmt.accounts),
        positions_count=len(stmt.positions),
        txns_added=0,
        parser=stmt.parser[:60],
    )
    session.add(batch)
    session.flush()
    ref = preview.source_ref
    as_of = stmt.as_of
    touched: list[Holding] = []

    for pa in stmt.accounts:
        account, created = _account_for(
            session, household_id, pa, holders[pa.holder_pan_last4], stmt.kind
        )
        result.accounts_created += created
        seen: set[int] = set()
        for pos in pa.positions:
            holding = find_imported_holding(session, household_id, pa, pos)
            if holding is None:
                holding = Holding(
                    account=account,
                    instrument_name=pos.name[:200],
                    isin=pos.isin,
                    asset_type=pos.asset_type if pos.asset_type != account.asset_type else None,
                    units=pos.units,
                    nav=pos.nav,
                    value_paise=pos.value_paise,
                    as_of=as_of,
                    source=Source.UPLOAD,
                    source_ref=ref,
                )
                session.add(holding)
                session.flush()
                result.holdings_created += 1
                newest = True
            else:
                newest = as_of >= holding.as_of
                if newest:
                    holding.units = pos.units
                    holding.nav = pos.nav
                    holding.value_paise = pos.value_paise
                    holding.as_of = as_of
                    holding.source = Source.UPLOAD
                    holding.source_ref = ref
                    holding.isin = holding.isin or pos.isin
                    result.holdings_updated += 1
            seen.add(holding.id)
            record_snapshot(
                session,
                holding,
                as_of=as_of,
                amount_paise=pos.value_paise,
                source=Source.UPLOAD,
                source_ref=ref,
            )
            result.txns_added += _add_txns(session, holding, pos.transactions, batch.id)
            touched.append(holding)

        # A full statement lists everything in the account: what it no longer lists
        # (and an older statement did) has been sold or redeemed.
        for holding in account.holdings:
            if (
                holding.id not in seen
                and holding.source == Source.UPLOAD
                and holding.closed_on is None
                and as_of >= holding.as_of
                and amount_of(holding) != 0
                and stmt.kind == StatementKind.DEMAT_CAS
                and pa.kind == "demat"
            ):
                holding.units = Decimal(0)
                holding.value_paise = 0
                holding.as_of = as_of
                holding.source_ref = ref
                record_snapshot(
                    session,
                    holding,
                    as_of=as_of,
                    amount_paise=0,
                    source=Source.UPLOAD,
                    source_ref=ref,
                )
                result.holdings_zeroed += 1

    for holding in touched:
        if holding.transactions:
            result.warnings += rebuild_lots(session, holding)

    for hid in replace_manual_ids:
        manual = session.get(Holding, hid)
        if manual is None or manual.source != Source.MANUAL:
            continue
        if manual.account.household_id != household_id:
            continue
        manual.closed_on = as_of
        result.manual_replaced += 1

    batch.txns_added = result.txns_added
    result.batch_id = batch.id
    session.flush()
    return result


def _add_txns(session: Session, holding: Holding, txns, batch_id: int) -> int:
    existing = set(
        session.scalars(
            select(InstrumentTxn.natural_key).where(InstrumentTxn.holding_id == holding.id)
        )
    )
    seen: Counter = Counter()
    added = 0
    for seq, t in enumerate(txns):
        ident = (t.txn_date, t.txn_type, t.units, t.amount_paise)
        occurrence = seen[ident]
        seen[ident] += 1
        key = _natural_key(holding.id, t, occurrence)
        if key in existing:
            continue
        holding.transactions.append(
            InstrumentTxn(
                txn_date=t.txn_date,
                seq=seq,
                txn_type=t.txn_type,
                description=t.description or t.txn_type.value,
                units=t.units,
                amount_paise=t.amount_paise,
                nav=t.nav,
                balance_units=t.balance_units,
                import_batch_id=batch_id,
                natural_key=key,
            )
        )
        existing.add(key)
        added += 1
    session.flush()
    return added
