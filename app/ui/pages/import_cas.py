"""Import page: upload a CAS PDF, enter its password, preview, then confirm or cancel."""

import streamlit as st

from app.importers import importer
from app.importers.model import StatementImportError
from app.services import ledger
from app.services.money import format_inr, format_inr_short
from app.ui.components import db, flash, fmt_date, show_flash

KEY = "cas_preview"

st.title("Import CAS")
show_flash()
st.caption(
    "Mutual fund CAS from CAMS or KFintech, or depository CAS from NSDL or CDSL. "
    "The file and its password stay on this computer: the password is used once to "
    "open the file and is not saved, and the file itself is not kept (only its "
    "fingerprint, so the same file is never imported twice)."
)


def _cancel() -> None:
    st.session_state.pop(KEY, None)


with db() as s:
    household = ledger.get_household(s)
    if household is None or not household.members:
        st.info("Set up your household and its members first, on the Household page.")
        st.stop()
    members = {m.id: m.name for m in household.members}

    preview: importer.ImportPreview | None = st.session_state.get(KEY)
    if preview is None:
        with st.form("cas_upload", clear_on_submit=True):
            upload = st.file_uploader("CAS PDF", type=["pdf"])
            password = st.text_input(
                "PDF password",
                type="password",
                help="CAMS/KFintech: usually your PAN in capitals. NSDL/CDSL: usually your "
                "PAN in capitals followed by your date of birth (DDMMYYYY).",
            )
            submitted = st.form_submit_button("Read statement", type="primary")
        if submitted:
            if upload is None or not password:
                st.error("Choose a PDF and enter its password.")
            else:
                try:
                    with st.spinner("Reading the statement…"):
                        preview = importer.preview_pdf(s, household.id, upload.getvalue(), password)
                except StatementImportError as e:
                    st.error(str(e))
                else:
                    st.session_state[KEY] = preview
                    st.rerun()
                finally:
                    del password
        st.stop()

    stmt = preview.statement
    v = preview.validation
    st.subheader(
        f"{stmt.issuer} statement, {fmt_date(stmt.period_from)} to {fmt_date(stmt.period_to)}"
    )
    st.caption(f"Parsed with {stmt.parser}. Fingerprint {preview.file_sha256[:12]}.")

    c1, c2, c3 = st.columns(3)
    c1.metric("Accounts", len(stmt.accounts))
    c2.metric("Holdings", len(stmt.positions))
    c3.metric("Transactions", stmt.txn_count)
    c4, c5, c6 = st.columns(3)
    c4.metric("Printed total", format_inr_short(v.printed_total_paise or 0))
    c4.caption(
        format_inr(v.printed_total_paise, show_paise=True) if v.printed_total_paise else "not found"
    )
    c5.metric("Parsed total", format_inr_short(v.parsed_total_paise))
    c5.caption(format_inr(v.parsed_total_paise, show_paise=True))
    c6.metric(
        "Difference", f"{v.difference_paise} paise" if v.difference_paise is not None else "—"
    )

    if v.ok:
        st.success(
            "Validation passed: the parsed values add up to the statement's own total, "
            "to the paisa."
        )
    else:
        st.error("Import refused. " + " ".join(v.problems))
    if v.sections:
        st.dataframe(
            [
                {
                    "Subtotal": sec.label,
                    "Printed": format_inr(sec.printed_paise, show_paise=True),
                    "Parsed": format_inr(sec.parsed_paise, show_paise=True),
                    "Difference (paise)": sec.difference_paise,
                }
                for sec in v.sections
            ],
            hide_index=True,
            width="stretch",
        )
    for w in stmt.warnings:
        st.warning(w)

    if preview.already_imported:
        st.info("This exact file was imported before. Importing it again changes nothing.")

    # --- holders ---------------------------------------------------------------
    st.subheader("Holders")
    choices: dict[str | None, int] = {}
    ids = list(members)
    for pan, member_id in preview.holders.items():
        label = f"Holder with PAN ending {pan}" if pan else "Holder without a PAN on the statement"
        options = [None, *ids]
        picked = st.selectbox(
            label,
            options,
            index=options.index(member_id) if member_id in options else 0,
            format_func=lambda i: "Choose a member…" if i is None else members[i],
            key=f"holder_{pan}",
            help="Saved (last 4 characters only) so the next import maps it automatically.",
        )
        if picked is not None:
            choices[pan] = picked

    # --- reconciliation ------------------------------------------------------------
    rec = preview.reconciliation
    st.subheader("Compared with what you already have")
    st.caption(
        f"{len(rec.updates)} already imported (will be updated) · {len(rec.matched)} matched to "
        f"manual entries · {len(rec.new)} new · {len(rec.unmatched_manual)} manual entries "
        "not matched"
    )
    replace: set[int] = set()
    if rec.matched:
        st.markdown(
            "**Matched to manual entries.** Tick to replace the manual value with the CAS value."
        )
        edited = st.data_editor(
            [
                {
                    "Replace": True,
                    "CAS holding": m.position.name,
                    "CAS value": format_inr(m.position.value_paise),
                    "Manual entry": f"{m.manual.name} ({m.manual.member_name})",
                    "Manual value": format_inr(m.manual.value_paise),
                    "Difference": format_inr(m.difference_paise),
                    "Match": "same ISIN" if m.score == 1.0 else f"name {m.score:.0%}",
                }
                for m in rec.matched
            ],
            disabled=[
                "CAS holding",
                "CAS value",
                "Manual entry",
                "Manual value",
                "Difference",
                "Match",
            ],
            hide_index=True,
            width="stretch",
            key="replace_editor",
        )
        replace = {
            m.manual.holding_id
            for m, row in zip(rec.matched, edited, strict=True)
            if row["Replace"]
        }
        st.caption(
            "A replaced manual entry is closed on the statement date: earlier net worth "
            "still uses it."
        )
    if rec.new:
        with st.expander(f"New holdings ({len(rec.new)})", expanded=True):
            st.dataframe(
                [
                    {
                        "Holding": r.name,
                        "Account": r.account_label,
                        "Value": format_inr(r.value_paise),
                    }
                    for r in rec.new
                ],
                hide_index=True,
                width="stretch",
            )
    if rec.updates:
        with st.expander(f"Already imported, will be updated ({len(rec.updates)})"):
            st.dataframe(
                [
                    {
                        "Holding": r.name,
                        "Account": r.account_label,
                        "Value": format_inr(r.value_paise),
                    }
                    for r in rec.updates
                ],
                hide_index=True,
                width="stretch",
            )
    if rec.unmatched_manual:
        with st.expander(f"Manual entries nothing matched ({len(rec.unmatched_manual)})"):
            st.caption(
                "These stay as they are. If one is the same investment, it may now be "
                "counted twice."
            )
            st.dataframe(
                [
                    {
                        "Manual entry": m.name,
                        "Account": m.account_name,
                        "Member": m.member_name,
                        "Value": format_inr(m.value_paise),
                    }
                    for m in rec.unmatched_manual
                ],
                hide_index=True,
                width="stretch",
            )

    # --- confirm / cancel --------------------------------------------------------------
    missing = [pan for pan in preview.holders if pan not in choices]
    ready = preview.can_apply and not missing
    if preview.can_apply and missing:
        st.warning("Choose a member for every holder to continue.")
    left, right = st.columns(2)
    if left.button("Confirm import", type="primary", disabled=not ready):
        try:
            result = importer.apply(
                s, household.id, preview, holder_choices=choices, replace_manual_ids=replace
            )
            s.commit()
        except ledger.LedgerError as e:
            s.rollback()
            st.error(str(e))
        else:
            _cancel()
            flash(
                f"Imported: {result.holdings_created} new and {result.holdings_updated} updated "
                f"holdings, {result.txns_added} new transactions, "
                f"{result.manual_replaced} manual entries replaced."
            )
            st.rerun()
    right.button("Cancel", on_click=_cancel)
