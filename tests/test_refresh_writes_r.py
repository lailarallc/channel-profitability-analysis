"""refresh_data.py must write the definition-R inputs and never dispute hours.

Feeds the current constants back through update_generate_script, as a fresh
pull with unchanged data would, against a temporary copy of generate_json.py,
and checks the result. Fails if a refresh would re-introduce hours, drop the
DTC cost rows, or leave promo and chargebacks unrefreshed. No database needed.
"""
import importlib.util
import inspect
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))


def _load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


REFRESH = _load("refresh_data")
GEN = _load("generate_json")


def _fresh_pull():
    """What the database returns today, in fetch_* shapes (DTC costs are not fetched)."""
    deductions = {c: dict(t) for c, t in GEN.DEDUCTIONS.items() if c != "DTC"}
    disputes = {c: dict(d) for c, d in GEN.DISPUTE_DATA.items() if c != "DTC"}
    quarterly_ded = {q: {c: v for c, v in row.items() if c != "DTC"}
                     for q, row in GEN.QUARTERLY_DEDUCTIONS.items()}
    r_inputs = {
        "promo": {c: v for c, v in GEN.PROMO_COSTS.items() if v},
        "chargebacks": dict(GEN.CHARGEBACKS),
        "quarterly_promo": GEN.QUARTERLY_PROMO,
        "quarterly_chargebacks": GEN.QUARTERLY_CHARGEBACKS,
    }
    return (dict(GEN.FISCAL_REVENUE), deductions, disputes,
            GEN.QUARTERLY_REVENUE, quarterly_ded, r_inputs)


def _refresh_copy(tmp_path, monkeypatch, pull):
    target = tmp_path / "generate_json.py"
    shutil.copy(ROOT / "scripts" / "generate_json.py", target)
    monkeypatch.setattr(REFRESH, "GENERATE_SCRIPT", target)
    REFRESH.update_generate_script(*pull)
    return target.read_text(encoding="utf-8")


def _const(src, name):
    return REFRESH._current_constant(src, name)


def test_refresh_never_writes_hours(tmp_path, monkeypatch):
    src = _refresh_copy(tmp_path, monkeypatch, _fresh_pull())
    assert '"hours"' not in src
    assert "SUM(fd.dispute_labor_hours)" not in inspect.getsource(REFRESH)
    assert not re.search(r"^PROMO_COSTS_ANNUAL", src, flags=re.M)


def test_unchanged_data_round_trips_to_the_same_r_inputs(tmp_path, monkeypatch):
    src = _refresh_copy(tmp_path, monkeypatch, _fresh_pull())
    for name in ("DEDUCTIONS", "DISPUTE_DATA", "PROMO_COSTS", "CHARGEBACKS",
                 "QUARTERLY_DEDUCTIONS", "QUARTERLY_PROMO", "QUARTERLY_CHARGEBACKS"):
        assert _const(src, name) == getattr(GEN, name), name


def test_refresh_writes_new_promo_and_chargebacks(tmp_path, monkeypatch):
    pull = list(_fresh_pull())
    r_inputs = dict(pull[5])
    r_inputs["promo"] = {**r_inputs["promo"], "Walmart": 1.23}
    r_inputs["chargebacks"] = {**r_inputs["chargebacks"], "Walmart": 7}
    pull[5] = r_inputs
    src = _refresh_copy(tmp_path, monkeypatch, pull)
    assert _const(src, "PROMO_COSTS")["Walmart"] == 1.23
    assert _const(src, "CHARGEBACKS")["Walmart"] == 7
    assert _const(src, "DEDUCTIONS")["DTC"] == GEN.DEDUCTIONS["DTC"]
