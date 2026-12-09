"""Net-worth page: total, liquid vs locked, by asset type and by member, each with an as-of date."""

import streamlit as st

from app.config import STALE_AFTER_DAYS, today_ist
from app.services import ledger
from app.services.money import format_inr, format_inr_short
from app.services.networth import Figure, net_worth
from app.ui.components import STALE_HELP, db, fmt_date

st.title("Net worth")


def _caption(fig: Figure) -> str:
    text = f"{format_inr(fig.amount_paise)} · as of {fmt_date(fig.as_of)}"
    if fig.stale:
        text += " · ⚠ includes stale values"
    return text


def _metric(col, label: str, fig: Figure) -> None:
    col.metric(label, format_inr_short(fig.amount_paise))
    col.caption(_caption(fig))


def _rows(figures: dict, label: str) -> list[dict]:
    return [
        {
            label: name,
            "Amount": format_inr(fig.amount_paise),
            "Short": format_inr_short(fig.amount_paise),
            "As of": fmt_date(fig.as_of),
            "Stale": "⚠" if fig.stale else "",
        }
        for name, fig in figures.items()
    ]


with db() as s:
    household = ledger.get_household(s)
    if household is None or not household.accounts:
        st.info("No accounts yet. Set up the Household page, then add accounts on Accounts.")
        st.stop()

    as_of = st.date_input("As of", value=today_ist(), format="DD/MM/YYYY")
    nw = net_worth(s, household.id, as_of)

if not nw.lines:
    st.info(f"No values on or before {fmt_date(as_of)}.")
    st.stop()

st.caption(
    "Each figure shows the oldest as-of date among the values it adds up. "
    f"{STALE_HELP.replace('90', str(STALE_AFTER_DAYS))}"
)

c1, c2, c3 = st.columns(3)
_metric(c1, "Net worth", nw.total)
_metric(c2, "Liquid", nw.liquid)
_metric(c3, "Locked", nw.locked)

c4, c5, c6 = st.columns(3)
_metric(c4, "Assets", nw.assets)
_metric(c5, "Liabilities", nw.liabilities)
if nw.insurance_cover.count:
    c6.metric("Insurance cover (not counted)", format_inr_short(nw.insurance_cover.amount_paise))
    c6.caption(_caption(nw.insurance_cover))

left, right = st.columns(2)
with left:
    st.subheader("By asset type")
    st.dataframe(
        _rows({t.label: f for t, f in nw.by_asset_type.items()}, "Type"),
        hide_index=True,
        width="stretch",
    )
with right:
    st.subheader("By member")
    st.dataframe(_rows(nw.by_member, "Member"), hide_index=True, width="stretch")

with st.expander("Every value behind these numbers, with its source and as-of date"):
    st.dataframe(
        [
            {
                "Member": ln.member_name,
                "Instrument": ln.instrument_name,
                "Amount": format_inr(ln.amount_paise, show_paise=True),
                "As of": fmt_date(ln.as_of),
                "Source": ln.source.value,
                "Stale": "⚠" if ln.stale else "",
                "Account": ln.account_name,
                "Type": ln.asset_type.label,
                "Counts as": ln.kind.value,
                "Liquidity": ln.liquidity.value,
                "Source ref": ln.source_ref,
            }
            for ln in nw.lines
        ],
        hide_index=True,
        width="stretch",
    )
