"""Accounts page: add or edit accounts and their holdings by hand."""
# ruff: noqa: B023  (the lambdas passed to _save run immediately, inside the same loop pass)

from datetime import date

import streamlit as st

from app.config import today_ist
from app.models import Account, AssetType, Holding, Liquidity, Source
from app.services import ledger
from app.services.money import format_inr, format_inr_short, paise_to_rupee_text
from app.ui.components import (
    STALE_HELP,
    amount_label,
    db,
    flash,
    fmt_date,
    parse_amount,
    parse_units,
    show_flash,
)

LIQUIDITY_CHOICES = {
    "Default for type": None,
    "Liquid": Liquidity.LIQUID,
    "Locked": Liquidity.LOCKED,
}
OVERRIDE_CHOICES = {
    "Same as account": None,
    "Liquid": Liquidity.LIQUID,
    "Locked": Liquidity.LOCKED,
}
ERRORS = (ledger.LedgerError, ValueError, TypeError)

st.title("Accounts")
show_flash()
st.caption(
    "Amounts are typed in rupees (e.g. 12,34,567.89) and stored exactly in paise. "
    "For credit cards and loans enter the amount outstanding; for insurance, the cover amount "
    "(cover is shown but never counted in net worth). " + STALE_HELP
)


def _holding_rows(account: Account, today: date) -> list[dict]:
    return [
        {
            "Instrument": h.instrument_name,
            "Units": str(h.units) if h.units is not None else "",
            amount_label(account.asset_type.kind): format_inr(ledger.amount_of(h), show_paise=True),
            "As of": fmt_date(h.as_of),
            "Stale": "⚠" if ledger.is_stale(h.source, h.as_of, today) else "",
            "Liquidity": (h.liquidity or account.liquidity).value
            + (f" until {fmt_date(h.unlock_date)}" if h.unlock_date else ""),
            "Source": h.source.value,
            "Source ref": h.source_ref,
        }
        for h in account.holdings
    ]


def _save(action, message: str) -> None:
    """Run a write, commit, flash and rerun; show the error instead if it fails."""
    try:
        action()
        s.commit()
    except ERRORS as e:
        s.rollback()
        st.error(str(e))
    else:
        flash(message)
        st.rerun()


with db() as s:
    household = ledger.get_household(s)
    if household is None or not household.members:
        st.info("Set up your household and its members first, on the Household page.")
        st.stop()

    members = {m.id: m.name for m in household.members}
    today = today_ist()

    # --- add account -------------------------------------------------------
    with st.expander("➕ Add an account", expanded=not household.accounts):
        with st.form("add_account", clear_on_submit=True):
            c1, c2 = st.columns(2)
            name = c1.text_input("Account name", placeholder="e.g. Salary account")
            institution = c2.text_input("Institution", placeholder="e.g. bank or AMC")
            c3, c4, c5 = st.columns(3)
            asset_type = c3.selectbox("Type", list(AssetType), format_func=lambda t: t.label)
            holder = c4.selectbox("Holder", list(members), format_func=members.get)
            liquidity = c5.selectbox(
                "Liquidity",
                list(LIQUIDITY_CHOICES),
                help="EPF/VPF, PPF and NPS default to locked; everything else to liquid.",
            )
            unlock = st.date_input("Unlock date (locked only)", value=None, format="DD/MM/YYYY")
            notes = st.text_input("Notes (optional). Never type account numbers, PAN or UAN.")
            st.markdown("**First value (optional)**")
            c6, c7, c8 = st.columns(3)
            instrument = c6.text_input("Instrument", placeholder="blank = account name")
            amount = c7.text_input("Amount (₹)", placeholder="value, outstanding or cover")
            as_of = c8.date_input("As of", value=today, format="DD/MM/YYYY")
            submitted = st.form_submit_button("Add account", type="primary")
        if submitted:

            def _add() -> None:
                paise = parse_amount(amount, required=False)
                account = ledger.add_account(
                    s,
                    household_id=household.id,
                    holder_member_id=holder,
                    name=name,
                    institution=institution,
                    asset_type=asset_type,
                    liquidity=LIQUIDITY_CHOICES[liquidity],
                    unlock_date=unlock,
                    notes=notes,
                )
                if paise is not None:
                    ledger.add_holding(
                        s,
                        account_id=account.id,
                        instrument_name=instrument.strip() or account.name,
                        amount_paise=paise,
                        as_of=as_of,
                    )

            _save(_add, f"Added {name.strip()}.")

    if not household.accounts:
        st.stop()

    # --- existing accounts -------------------------------------------------
    st.subheader(f"{len(household.accounts)} account(s)")
    for account in household.accounts:
        kind = account.asset_type.kind
        total = sum(ledger.amount_of(h) for h in account.holdings)
        stale = any(ledger.is_stale(h.source, h.as_of, today) for h in account.holdings)
        lock = account.liquidity.value + (
            f" until {fmt_date(account.unlock_date)}" if account.unlock_date else ""
        )
        title = (
            f"{'⚠ ' if stale else ''}{account.name} · {account.institution} · "
            f"{account.asset_type.label} · {account.holder.name} · {lock} · "
            f"{kind.value}: {format_inr_short(total)}"
        )
        with st.expander(title):
            if account.holdings:
                st.dataframe(_holding_rows(account, today), hide_index=True, width="stretch")
            else:
                st.caption("No values yet. Add one below.")

            add_tab, edit_tab, account_tab, delete_tab = st.tabs(
                ["Add value", "Edit value", "Edit account", "Delete"]
            )

            with add_tab, st.form(f"add_holding_{account.id}", clear_on_submit=True):
                c1, c2 = st.columns(2)
                h_name = c1.text_input("Instrument", placeholder="e.g. fund or deposit name")
                h_amount = c2.text_input(amount_label(kind))
                c3, c4 = st.columns(2)
                h_as_of = c3.date_input("As of", value=today, format="DD/MM/YYYY")
                h_units = c4.text_input("Units (optional)")
                c5, c6 = st.columns(2)
                h_liq = c5.selectbox("Liquidity", list(OVERRIDE_CHOICES))
                h_unlock = c6.date_input("Unlock date", value=None, format="DD/MM/YYYY")
                if st.form_submit_button("Add value", type="primary"):
                    _save(
                        lambda: ledger.add_holding(
                            s,
                            account_id=account.id,
                            instrument_name=h_name,
                            amount_paise=parse_amount(h_amount),
                            as_of=h_as_of,
                            units=parse_units(h_units),
                            liquidity=OVERRIDE_CHOICES[h_liq],
                            unlock_date=h_unlock,
                        ),
                        f"Added {h_name.strip()} to {account.name}.",
                    )

            with edit_tab:
                if not account.holdings:
                    st.caption("Nothing to edit yet.")
                else:
                    by_id: dict[int, Holding] = {h.id: h for h in account.holdings}
                    hid = st.selectbox(
                        "Value to edit",
                        list(by_id),
                        format_func=lambda i: by_id[i].instrument_name,
                        key=f"pick_{account.id}",
                    )
                    h = by_id[hid]
                    override = next(k for k, v in OVERRIDE_CHOICES.items() if v == h.liquidity)
                    with st.form(f"edit_holding_{h.id}"):
                        c1, c2 = st.columns(2)
                        e_name = c1.text_input("Instrument", value=h.instrument_name)
                        e_amount = c2.text_input(
                            amount_label(kind), value=paise_to_rupee_text(ledger.amount_of(h))
                        )
                        c3, c4 = st.columns(2)
                        e_as_of = c3.date_input("As of", value=h.as_of, format="DD/MM/YYYY")
                        e_units = c4.text_input(
                            "Units", value=str(h.units) if h.units is not None else ""
                        )
                        c5, c6 = st.columns(2)
                        e_liq = c5.selectbox(
                            "Liquidity",
                            list(OVERRIDE_CHOICES),
                            index=list(OVERRIDE_CHOICES).index(override),
                        )
                        e_unlock = c6.date_input(
                            "Unlock date", value=h.unlock_date, format="DD/MM/YYYY"
                        )
                        st.caption(
                            "Saving with a new as-of date keeps the old value in that "
                            "month's snapshot, so past net worth stays correct."
                        )
                        if st.form_submit_button("Save value", type="primary"):
                            _save(
                                lambda: ledger.update_holding(
                                    s,
                                    h.id,
                                    instrument_name=e_name,
                                    amount_paise=parse_amount(e_amount),
                                    as_of=e_as_of,
                                    units=parse_units(e_units),
                                    source=Source.MANUAL,
                                    liquidity=OVERRIDE_CHOICES[e_liq],
                                    unlock_date=e_unlock,
                                ),
                                f"Saved {e_name.strip()}.",
                            )

            with account_tab, st.form(f"edit_account_{account.id}"):
                c1, c2 = st.columns(2)
                a_name = c1.text_input("Account name", value=account.name)
                a_inst = c2.text_input("Institution", value=account.institution)
                c3, c4, c5 = st.columns(3)
                types = list(AssetType)
                a_type = c3.selectbox(
                    "Type",
                    types,
                    index=types.index(account.asset_type),
                    format_func=lambda t: t.label,
                )
                ids = list(members)
                a_holder = c4.selectbox(
                    "Holder",
                    ids,
                    index=ids.index(account.holder_member_id),
                    format_func=members.get,
                )
                liqs = list(Liquidity)
                a_liq = c5.selectbox("Liquidity", liqs, index=liqs.index(account.liquidity))
                a_unlock = st.date_input(
                    "Unlock date (locked only)", value=account.unlock_date, format="DD/MM/YYYY"
                )
                a_notes = st.text_input("Notes", value=account.notes or "")
                if st.form_submit_button("Save account", type="primary"):
                    _save(
                        lambda: ledger.update_account(
                            s,
                            account.id,
                            name=a_name,
                            institution=a_inst,
                            asset_type=a_type,
                            holder_member_id=a_holder,
                            liquidity=a_liq,
                            unlock_date=a_unlock if a_liq == Liquidity.LOCKED else None,
                            notes=a_notes,
                        ),
                        f"Saved {a_name.strip()}.",
                    )

            with delete_tab:
                if account.holdings:
                    by_id = {h.id: h for h in account.holdings}
                    del_id = st.selectbox(
                        "Delete one value",
                        list(by_id),
                        format_func=lambda i: by_id[i].instrument_name,
                        key=f"del_pick_{account.id}",
                    )
                    if st.button("Delete this value", key=f"del_h_{account.id}"):
                        _save(lambda: ledger.delete_holding(s, del_id), "Value deleted.")
                confirm = st.checkbox(
                    "I understand this deletes the account, its values and their history",
                    key=f"confirm_{account.id}",
                )
                if st.button(
                    "Delete account",
                    key=f"del_a_{account.id}",
                    disabled=not confirm,
                    type="primary",
                ):
                    _save(
                        lambda: ledger.delete_account(s, account.id),
                        f"Deleted {account.name}.",
                    )
