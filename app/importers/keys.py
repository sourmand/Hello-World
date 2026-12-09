"""Folio and demat numbers are stored only as an HMAC, keyed by a local secret.

The secret lives in data/private/import_key (git-ignored). Losing it means a
re-import cannot recognise earlier accounts, so back it up with the database.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets

from app.config import import_key_path


def _key() -> bytes:
    path = import_key_path()
    if not path.exists():
        path.write_text(secrets.token_hex(32))
        path.chmod(0o600)
    return bytes.fromhex(path.read_text().strip())


def normalise_folio(folio: str) -> str:
    """'1234567890 / 12' and '1234567890/12' and '1234567890' share a base folio."""
    base = folio.split("/", 1)[0]
    return re.sub(r"\D", "", base).lstrip("0") or "0"


def external_key(kind: str, number: str) -> tuple[str, str]:
    """(hash, last4) for a folio ('folio') or demat account ('demat') number."""
    norm = normalise_folio(number) if kind == "folio" else re.sub(r"\s", "", number).upper()
    digest = hmac.new(_key(), f"{kind}:{norm}".encode(), hashlib.sha256).hexdigest()
    return digest, norm[-4:]
