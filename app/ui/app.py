"""Streamlit entry point. Run with: uv run fire-tracker"""

import streamlit as st

st.set_page_config(page_title="FIRE Tracker", page_icon="₹", layout="wide")

pages = [
    st.Page(
        "views/net_worth.py", title="Net worth", icon=":material/account_balance:", default=True
    ),
    st.Page("views/accounts.py", title="Accounts", icon=":material/edit_note:"),
    st.Page("views/import_cas.py", title="Import CAS", icon=":material/upload_file:"),
    st.Page("views/household.py", title="Household", icon=":material/group:"),
]
st.navigation(pages).run()
