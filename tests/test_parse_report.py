"""scripts/parse_report.py prints only counts, totals and validation status."""

from __future__ import annotations

import importlib.util
from pathlib import Path

from tests.fixtures.cas_builder import build_mf_cas, build_nsdl_cas
from tests.fixtures.cas_data import ARJUN_PAN, MEERA_PAN_1, demat_statement, mf_statement

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "parse_report.py"
spec = importlib.util.spec_from_file_location("parse_report", SCRIPT)
parse_report = importlib.util.module_from_spec(spec)
spec.loader.exec_module(parse_report)


def test_report_has_no_personal_details(tmp_path, capsys):
    private = tmp_path / "private"
    private.mkdir()
    (private / "meera_ABCDE1234F_cas.pdf").write_bytes(build_mf_cas(mf_statement(), MEERA_PAN_1))
    (private / "nsdl.pdf").write_bytes(build_nsdl_cas(demat_statement(), MEERA_PAN_1))
    code = parse_report.run(sorted(private.iterdir()), lambda i: MEERA_PAN_1, private_root=private)
    out = capsys.readouterr().out
    assert code == 0
    assert out.count("validation: PASS") == 2
    assert "transactions: 19" in out
    forbidden = [MEERA_PAN_1, ARJUN_PAN, "234F", "678K", "MEERA", "Meera", "ARJUN", "1111",
                 "2222", "3333", "Pretend", "PRETEND", "Imaginary", "DEMO", "meera_"]  # fmt: skip
    for word in forbidden:
        assert word not in out, word


def test_report_refuses_files_outside_private(tmp_path, capsys):
    outside = tmp_path / "cas.pdf"
    outside.write_bytes(b"%PDF-1.4")
    code = parse_report.run([outside], lambda i: "x", private_root=tmp_path / "private")
    assert code == 1
    assert "refused" in capsys.readouterr().out


def test_wrong_password_reported_plainly(tmp_path, capsys):
    private = tmp_path / "private"
    private.mkdir()
    (private / "a.pdf").write_bytes(build_mf_cas(mf_statement(), MEERA_PAN_1))
    assert parse_report.run([private / "a.pdf"], lambda i: "WRONG", private_root=private) == 1
    assert "wrong password" in capsys.readouterr().out
