"""Shared Streamlit helpers: DB session, flash messages, money and date inputs."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date
from decimal import Decimal, InvalidOperation

import streamlit as st
from sqlalchemy.orm import Session, sessionmaker

from app.config import database_url
from app.db import init_db, make_engine, make_session_factory
from app.models import Kind
from app.services.money import parse_rupees


@st.cache_resource
def _session_factory(url: str) -> sessionmaker[Session]:
    engine = make_engine(url)
    init_db(engine)
    return make_session_factory(engine)


@contextmanager
def db() -> Iterator[Session]:
    """One session per page run. Commit explicitly after a successful write."""
    session = _session_factory(database_url())()
    try:
        yield session
    finally:
        session.rollback()
        session.close()


def flash(message: str) -> None:
    st.session_state["_flash"] = message


def show_flash() -> None:
    message = st.session_state.pop("_flash", None)
    if message:
        st.success(message)


def fmt_date(d: date | None) -> str:
    return d.strftime("%d %b %Y") if d else "—"


def amount_label(kind: Kind) -> str:
    return {
        Kind.ASSET: "Value (₹)",
        Kind.LIABILITY: "Outstanding (₹)",
        Kind.INSURANCE: "Cover amount (₹)",
    }[kind]


def parse_amount(text: str, *, required: bool = True) -> int | None:
    """Rupee text to paise. Raises ValueError with a readable message."""
    if not text.strip():
        if required:
            raise ValueError("Enter an amount in rupees, e.g. 12,34,567.89")
        return None
    return parse_rupees(text)


def parse_units(text: str) -> Decimal | None:
    text = text.strip().replace(",", "")
    if not text:
        return None
    try:
        units = Decimal(text)
    except InvalidOperation as exc:
        raise ValueError(f"Units must be a number, got {text!r}") from exc
    if not units.is_finite():
        raise ValueError("Units must be a finite number")
    return units


STALE_HELP = "⚠ = a manual value more than 90 days old. Update it on the Accounts page."
