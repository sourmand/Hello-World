"""Household page: name the household and manage its members."""

import streamlit as st

from app.services import ledger
from app.ui.components import db, flash, show_flash

st.title("Household")
show_flash()

with db() as s:
    household = ledger.get_household(s)

    if household is None:
        st.info("Start by naming your household.")
        with st.form("create_household"):
            name = st.text_input("Household name", placeholder="e.g. Our family")
            if st.form_submit_button("Create household", type="primary"):
                try:
                    ledger.create_household(s, name)
                    s.commit()
                except ledger.LedgerError as e:
                    st.error(str(e))
                else:
                    flash("Household created. Now add its members.")
                    st.rerun()
        st.stop()

    with st.form("rename_household"):
        name = st.text_input("Household name", value=household.name)
        if st.form_submit_button("Save name"):
            try:
                ledger.rename_household(s, household.id, name)
                s.commit()
            except ledger.LedgerError as e:
                st.error(str(e))
            else:
                flash("Household name saved.")
                st.rerun()

    st.subheader("Members")
    if not household.members:
        st.caption("No members yet.")
    for member in household.members:
        with st.expander(f"{member.name} · {len(member.accounts)} account(s)"):
            with st.form(f"member_{member.id}"):
                new_name = st.text_input("Name", value=member.name)
                c1, c2 = st.columns(2)
                save = c1.form_submit_button("Rename")
                delete = c2.form_submit_button("Delete member")
            if save or delete:
                try:
                    if save:
                        ledger.rename_member(s, member.id, new_name)
                    else:
                        ledger.delete_member(s, member.id)
                    s.commit()
                except ledger.LedgerError as e:
                    s.rollback()
                    st.error(str(e))
                else:
                    flash("Member renamed." if save else "Member deleted.")
                    st.rerun()

    with st.form("add_member", clear_on_submit=True):
        st.markdown("**Add a member**")
        new_member = st.text_input("Name", placeholder="e.g. first name")
        if st.form_submit_button("Add member", type="primary"):
            try:
                ledger.add_member(s, household.id, new_member)
                s.commit()
            except ledger.LedgerError as e:
                s.rollback()
                st.error(str(e))
            else:
                flash(f"Added {new_member.strip()}.")
                st.rerun()
