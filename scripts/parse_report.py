"""Local-only check of real CAS files. Prints counts, totals and validation status only.

    uv run python scripts/parse_report.py data/private/<file>.pdf [more files...]

It asks for each file's password (not echoed, never stored). It never prints names,
folio or demat numbers, PAN, file names or scheme names, so its output is safe to
share. Do not commit its output anyway. Files must live under data/private/.
"""

from __future__ import annotations

import argparse
import getpass
import sys
from collections import Counter
from collections.abc import Callable
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.importers.importer import validate  # noqa: E402
from app.importers.model import StatementImportError, WrongPasswordError  # noqa: E402
from app.importers.parsers import StatementParser, default_parser  # noqa: E402
from app.services.money import format_inr  # noqa: E402

PRIVATE = ROOT / "data" / "private"


def _rupees(paise: int | None) -> str:
    return "not found" if paise is None else format_inr(paise, show_paise=True)


def report_file(index: int, pdf: bytes, password: str, parser: StatementParser) -> bool:
    print(f"\nFile {index}")
    try:
        stmt = parser.parse(pdf, password)
    except WrongPasswordError:
        print("  result: wrong password")
        return False
    except StatementImportError as exc:
        # Parser messages can quote statement text, so print only the error kind.
        print(f"  result: could not parse ({type(exc).__name__})")
        return False
    v = validate(stmt)
    kinds = Counter(a.kind for a in stmt.accounts)
    txn_types = Counter(t.txn_type.value for _, p in stmt.positions for t in p.transactions)
    zero = sum(1 for _, p in stmt.positions if p.value_paise == 0)
    no_isin = sum(1 for _, p in stmt.positions if not p.isin)
    print(f"  statement: {stmt.issuer} {stmt.kind.value}, period {stmt.period_label}")
    print(f"  parser: {stmt.parser}")
    print(f"  accounts: {len(stmt.accounts)} ({', '.join(f'{k} {n}' for k, n in kinds.items())})")
    print(f"  positions: {len(stmt.positions)} (zero balance {zero}, without ISIN {no_isin})")
    print(f"  transactions: {stmt.txn_count}")
    for name, n in sorted(txn_types.items()):
        print(f"    {name}: {n}")
    print(f"  distinct holders (PANs): {len({a.holder_pan_last4 for a in stmt.accounts})}")
    print(f"  printed total: {_rupees(v.printed_total_paise)}")
    print(f"  parsed total:  {_rupees(v.parsed_total_paise)}")
    if v.difference_paise is not None:
        print(f"  difference: {v.difference_paise} paise")
    if v.sections:
        print(f"  subtotals checked: {len(v.sections)}, mismatched: {len(v.failed_sections)}")
        for i, sec in enumerate(v.sections, 1):
            if sec.difference_paise:
                print(f"    subtotal {i}: off by {sec.difference_paise} paise")
    print(f"  parser warnings: {len(stmt.warnings)}")
    print(f"  validation: {'PASS' if v.ok else 'FAIL'}")
    return v.ok


def run(
    paths: list[Path],
    ask_password: Callable[[int], str],
    parser: StatementParser | None = None,
    private_root: Path = PRIVATE,
) -> int:
    parser = parser or default_parser()
    ok = True
    for i, path in enumerate(paths, 1):
        path = path.resolve()
        if not path.is_relative_to(private_root.resolve()):
            print(f"\nFile {i}: refused, real statements must live under data/private/")
            ok = False
            continue
        ok = report_file(i, path.read_bytes(), ask_password(i), parser) and ok
    return 0 if ok else 1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("files", nargs="+", type=Path)
    args = ap.parse_args()
    return run(args.files, lambda i: getpass.getpass(f"Password for file {i}: "))


if __name__ == "__main__":
    raise SystemExit(main())
