"""Read the statement's own printed figures with pdfplumber, independently of the
parser, so the totals check compares two separate readings of the file."""

from __future__ import annotations

import io
import logging
import re
from dataclasses import dataclass, field

import pdfplumber
from pdfminer.pdfdocument import PDFPasswordIncorrect

from app.importers.model import WrongPasswordError, rupees_to_paise

# pdfminer can log page content at DEBUG; keep it quiet so nothing leaks to logs.
for _name in ("pdfminer", "pdfplumber"):
    logging.getLogger(_name).setLevel(logging.WARNING)

AMOUNT_RE = re.compile(r"\(?-?[\d,]*\d\.\d{2}\)?")
GRAND_TOTAL_RE = re.compile(r"^\s*Grand\s+Total\b", re.I)
SUMMARY_HEAD_RE = re.compile(r"portfolio\s+summary", re.I)
TOTAL_RE = re.compile(r"^\s*Total\b", re.I)
SCHEME_ISIN_RE = re.compile(r"^\s*([A-Z0-9]+(?: [A-Z0-9]+)*)-.*?ISIN\s*:\s*(IN[A-Z0-9]{9}\d)", re.I)


@dataclass
class PrintedFacts:
    grand_total_paise: int | None = None
    isin_by_scheme_code: dict[str, str] = field(default_factory=dict)


def _last_amount(line: str) -> int | None:
    amounts = AMOUNT_RE.findall(line)
    if not amounts:
        return None
    raw = amounts[-1]
    negative = raw.startswith("(") or raw.startswith("-")
    paise = rupees_to_paise(raw.strip("()-").replace(",", ""))
    return -paise if negative and paise is not None else paise


def read_lines(pdf: bytes, password: str) -> list[str]:
    try:
        with pdfplumber.open(io.BytesIO(pdf), password=password) as doc:
            lines: list[str] = []
            for page in doc.pages:
                lines.extend((page.extract_text() or "").splitlines())
            return lines
    except PDFPasswordIncorrect as exc:
        raise WrongPasswordError("Incorrect PDF password") from exc


def read_printed_facts(pdf: bytes, password: str) -> PrintedFacts:
    """Grand total: a 'Grand Total' line (NSDL/CDSL), or the 'Total' row of the
    'Portfolio Summary' table (CAMS/KFin), taking the last amount on the line
    (the market value column)."""
    lines = read_lines(pdf, password)
    facts = PrintedFacts()
    for line in lines:
        if GRAND_TOTAL_RE.match(line):
            facts.grand_total_paise = _last_amount(line)
            break
    if facts.grand_total_paise is None:
        in_summary = False
        for line in lines:
            if SUMMARY_HEAD_RE.search(line):
                in_summary = True
                continue
            if in_summary and TOTAL_RE.match(line):
                facts.grand_total_paise = _last_amount(line)
                break
    for line in lines:
        if m := SCHEME_ISIN_RE.match(line):
            facts.isin_by_scheme_code.setdefault(m.group(1).strip(), m.group(2).upper())
    return facts
