"""The margin counts the trade allowance, with the figure before it beside it, and a promotion with no cost in the data is
"not in this data", never $0 (owner, 2027-01-01). No database: a pull is written into a copy of generate_json.py."""
import importlib.util
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))


def _load(name, path=None):
    spec = importlib.util.spec_from_file_location(name, path or ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


REFRESH, GEN = _load("refresh_data"), _load("generate_json")
ALLOWANCE = {"Walmart": 1_500_000.0, "UNFI": 900_000.0}


@pytest.fixture(params=[False, True], ids=["no promotion has a cost", "promotions are priced"])
def built(request, tmp_path, monkeypatch):
    quarters = {q: {n: {"revenue": v, "cogs": v / 2, "trade": ALLOWANCE.get(n, 0) * v / GEN.FISCAL_REVENUE[n]} for n, v in row.items()}
                for q, row in GEN.QUARTERLY_REVENUE.items()}
    econ = {"channels": {n: {"revenue": v, "cogs": v / 2, "trade": ALLOWANCE.get(n, 0)} for n, v in GEN.FISCAL_REVENUE.items()},
            "quarters": quarters,
            "platform": {"revenue": 90e6, "contribution": 27e6, "before_allowance": 39e6, "recoveries": 1e5,
                         "chargeback_dollars": 2e5, "other_channels": 4e6, "recorded_hours": 900.0}}
    r_inputs = {"promo": {"Walmart": 90_000.0} if request.param else {}, "quarterly_promo": {"2023-01-01": {"Walmart": 90_000.0}} if request.param else {},
                "chargebacks": GEN.CHARGEBACKS, "quarterly_chargebacks": GEN.QUARTERLY_CHARGEBACKS}
    target = tmp_path / "scripts" / "generate_json.py"
    target.parent.mkdir()
    shutil.copy(ROOT / "scripts" / "generate_json.py", target)
    shutil.copytree(ROOT / "reference", tmp_path / "reference")
    monkeypatch.setattr(REFRESH, "GENERATE_SCRIPT", target)
    REFRESH.update_generate_script(GEN.FISCAL_REVENUE, GEN.DEDUCTIONS, GEN.DISPUTE_DATA, GEN.QUARTERLY_REVENUE,
                                   GEN.QUARTERLY_DEDUCTIONS, r_inputs, econ)
    new = _load("generated", target)
    data = new.compute_channel_data()
    return request.param, new, {c["channel_name"]: c for c in data}, new.generate_layers(data), new.generate_trends(), new.generate_method(data)


def test_the_allowance_comes_off_and_is_its_own_line(built):
    priced, new, data, layers, _, method = built
    walmart = data["Walmart"]
    costs = walmart["total_cogs"] + walmart["trade_allowance"] + walmart["total_deductions"] + walmart["promo_costs"] + walmart["operational_overhead"]
    assert walmart["trade_allowance"] == 500_000
    assert round(walmart["gross_revenue"] - costs, 2) == walmart["layer_4"]
    step = next(c for c in layers[2]["channels"] if c["channel_name"] == "Walmart")
    assert step["breakdown"][0] == {"label": "Trade allowance", "amount": 500_000.0} and step["trade_allowance"] == 500_000
    assert round(step["previous_value"] - step["value"], 2) == pytest.approx(sum(b["amount"] for b in step["breakdown"]), abs=0.05)
    assert method["trade_allowance"] == 800_000
    assert method["margin_before_allowance_pct"] == round((method["contribution"] + 800_000) / method["revenue"] * 100, 2)


def test_a_promotion_with_no_cost_is_said_to_be_missing(built):
    priced, new, data, layers, trends, method = built
    assert method["promo_in_data"] is priced
    assert bool(new.PROMO_COSTS) is bool(new.QUARTERLY_PROMO) is priced
    assert any(b["label"] == "Promotional Costs" for c in layers[2]["channels"] for b in c["breakdown"]) is priced
    assert any(c["promo"] for q in trends for c in q["channels"]) is priced


def test_the_quarters_add_up_to_the_same_contribution(built):
    _, _, data, _, trends, _ = built
    for name in ALLOWANCE:
        rows = [c for q in trends for c in q["channels"] if c["channel_name"] == name]
        net = sum(c["contribution"] - c["promo"] - c["overhead"] for c in rows) / 3
        assert net == pytest.approx(data[name]["layer_4"], abs=1), name
        assert sum(c["trade_allowance"] for c in rows) / 3 == pytest.approx(ALLOWANCE[name] / 3, abs=1)


def test_the_bridge_ends_on_the_platforms_margin_and_adds_up(built):
    *rows, total = built[-1]["bridge"]
    assert total["amount"] == 9_000_000 and built[-1]["canon_pct"] == total["pts"] == 30.0
    assert built[-1]["canon_before_allowance_pct"] == round(39 / 90 * 100, 2)
    assert round(sum(r["amount"] for r in rows), 2) == total["amount"]
    assert round(sum(r["pts"] for r in rows), 2) == total["pts"]


def test_the_page_says_both_things():
    hero = (ROOT / "src" / "pages" / "index.astro").read_text(encoding="utf-8")
    note = (ROOT / "src" / "components" / "MethodNote.tsx").read_text(encoding="utf-8")
    for text in (hero, note):
        assert "COUNTS_ALLOWANCE" in text and "PROMO_IN_DATA" in text and "not in this data" in text
    assert "{beforeAllowanceRange}" in hero


def test_the_two_tools_share_one_reading():
    """The same file sits in where-the-money-comes-from; its own test holds the same hash."""
    import hashlib
    text = (ROOT / "scripts" / "channel_economics.py").read_text(encoding="utf-8")
    assert hashlib.sha256(text.encode()).hexdigest()[:16] == "0d3e628a2ccd7fc9"
