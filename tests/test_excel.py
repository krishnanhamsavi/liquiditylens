import openpyxl
import pytest

from liquiditylens.excel import build_workbook, find_soffice, recalc_check
from liquiditylens.scenarios import run_scenarios


@pytest.fixture(scope="module")
def built(ledger, tmp_path_factory):
    out, _ = run_scenarios(ledger)
    path = build_workbook(out, tmp_path_factory.mktemp("xl") / "t.xlsx")
    return out, path


def test_cells_are_live_formulas(built):
    _, path = built
    wb = openpyxl.load_workbook(path)
    ws = wb["13WCF"]
    formulas = [c.value for row in ws.iter_rows() for c in row if isinstance(c.value, str) and c.value.startswith("=")]
    assert len(formulas) > 500
    assert any("CHOOSE(" in f for f in formulas)  # scenario switch
    assert ws.conditional_formatting  # breach highlighting


def test_recalculated_values_match_python(built):
    """LibreOffice when installed, else pycel. Both evaluate the saved formulas, not Python values."""
    out, path = built
    res = recalc_check(out, path)
    assert res["passed"], res
    if find_soffice() is None:
        assert res["engine"] == "pycel"
