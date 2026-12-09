"""Purchase lots, rebuilt from a holding's stored transactions (first in, first out).

Lots are derived data: they are deleted and rebuilt on every import, so they are
always consistent with the transactions. Units are Decimal; costs are integer paise.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy.orm import Session

from app.models import Holding, InstrumentTxn, Lot, LotDisposal, TxnType

ZERO = Decimal(0)


def _share(cost_paise: int, part: Decimal, whole: Decimal) -> int:
    """cost_paise * part / whole, rounded half-up to a whole paisa (exact Decimal maths)."""
    return int((Decimal(cost_paise) * part / whole).quantize(Decimal(1), ROUND_HALF_UP))


def rebuild_lots(session: Session, holding: Holding) -> list[str]:
    """Rebuild lots and disposals for one holding. Returns warnings (no PII)."""
    warnings: list[str] = []
    for lot in list(holding.lots):
        session.delete(lot)
    session.flush()
    holding.lots.clear()

    txns: list[InstrumentTxn] = sorted(
        holding.transactions, key=lambda t: (t.txn_date, t.seq, t.id or 0)
    )
    if not txns:
        return warnings

    stamp_by_day: dict[date, int] = defaultdict(int)
    for t in txns:
        if t.txn_type == TxnType.STAMP_DUTY and t.amount_paise:
            stamp_by_day[t.txn_date] += abs(t.amount_paise)

    # Units held before the first stored transaction (statement started mid-way):
    # an opening lot whose date and cost the statement does not show.
    net = sum((t.units for t in txns if t.units is not None), ZERO)
    opening = (holding.units or ZERO) - net
    seq = 0
    open_lots: list[Lot] = []
    if opening > 0:
        lot = Lot(
            seq=seq,
            acquired_on=None,
            units=opening,
            cost_paise=None,
            units_remaining=opening,
            cost_remaining_paise=None,
        )
        holding.lots.append(lot)
        open_lots.append(lot)
        warnings.append("opening balance without purchase history: lot cost unknown")

    for t in txns:
        if t.units is None or t.units == 0:
            continue
        if t.txn_type.adds_lot and t.units > 0:
            seq += 1
            if t.txn_type == TxnType.BONUS:
                cost: int | None = 0
            elif t.amount_paise is None:
                cost = None
            else:
                cost = abs(t.amount_paise) + stamp_by_day.pop(t.txn_date, 0)
            lot = Lot(
                seq=seq,
                acquired_on=t.txn_date,
                source_txn_id=t.id,
                units=t.units,
                cost_paise=cost,
                units_remaining=t.units,
                cost_remaining_paise=cost,
            )
            holding.lots.append(lot)
            open_lots.append(lot)
        elif t.txn_type.consumes_lots and t.units < 0:
            need = -t.units
            for lot in open_lots:
                if need <= 0:
                    break
                if lot.units_remaining <= 0:
                    continue
                take = min(need, lot.units_remaining)
                if lot.cost_remaining_paise is None:
                    taken_cost = None
                elif take == lot.units_remaining:
                    taken_cost = lot.cost_remaining_paise
                else:
                    taken_cost = _share(lot.cost_remaining_paise, take, lot.units_remaining)
                lot.disposals.append(
                    LotDisposal(
                        txn_id=t.id, disposed_on=t.txn_date, units=take, cost_paise=taken_cost
                    )
                )
                lot.units_remaining -= take
                if taken_cost is not None:
                    lot.cost_remaining_paise -= taken_cost
                need -= take
            if need > 0:
                warnings.append(f"{t.txn_type.value} on {t.txn_date}: more units than lots hold")
    session.flush()
    return warnings
