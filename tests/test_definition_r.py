"""Contribution definition R (owner ruling 2026-12-05), shared with
where-the-money-comes-from.

R = revenue - COGS - all deductions (before recoveries) - promo (fct_promotions)
    - DTC shipping, platform fees, refunds, chargebacks - dispute labour,
where dispute labour is an assumption: 1.5 h x $35 on every chargeback.
"""
import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "src" / "data"


def _load_generator():
    sys.path.insert(0, str(ROOT / "scripts"))
    spec = importlib.util.spec_from_file_location("generate_json", ROOT / "scripts" / "generate_json.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


GEN = _load_generator()
CANON = json.loads((ROOT / "reference" / "canonical_values.json").read_text(encoding="utf-8"))
LAYERS = json.loads((DATA / "layers.json").read_text())
METHOD = json.loads((DATA / "method.json").read_text())


def _value(layer_id, name):
    return next(c["value"] for c in LAYERS[layer_id]["channels"] if c["channel_name"] == name)


def test_promo_snapshot_sums_to_the_canon_promotional_spend():
    canon = CANON["trade"]["promotional_spend"]["trailing_36m"]
    assert round(sum(GEN.PROMO_COSTS.values()), 2) == canon


def test_no_hardcoded_hours_or_annual_promo_constants_remain():
    assert not hasattr(GEN, "PROMO_COSTS_ANNUAL")
    assert all("hours" not in d for d in GEN.DISPUTE_DATA.values())


def test_dispute_labour_is_chargebacks_times_the_assumed_rate():
    for name, count in GEN.CHARGEBACKS.items():
        labour = round(_value(3, name) - _value(4, name), 2)
        assert labour == round(count * 1.5 * 35 / 3, 2), name


def test_labour_step_is_labelled_an_assumption():
    walmart = next(c for c in LAYERS[4]["channels"] if c["channel_name"] == "Walmart")
    assert "assumption" in walmart["breakdown"][0]["label"]


def test_mass_retailer_matches_the_capital_tool_per_year():
    # where-the-money-comes-from: 3-yr contribution $5,218,339.02 / 3
    assert _value(4, "Walmart") == 1739446.34


def test_dtc_subtracts_shipping_fees_refunds_chargebacks_and_labour():
    revenue = _value(0, "DTC")
    assert round(_value(4, "DTC") / revenue * 100, 2) == 52.18


def test_method_bridge_sums_to_the_canon():
    bridge = METHOD["bridge"]
    canon_pct = CANON["margin"]["contribution_commercial_pct"]["all_time"]
    assert METHOD["canon_pct"] == canon_pct
    assert bridge[-1]["pts"] == canon_pct
    assert round(sum(r["pts"] for r in bridge[:-1]), 2) == canon_pct
    assert round(sum(r["amount"] for r in bridge[:-1]), 2) == bridge[-1]["amount"]
    assert METHOD["deductions_basis"] == "before recoveries"


def test_hero_margin_range_is_read_from_the_data_not_typed():
    import re
    hero = (ROOT / "src" / "pages" / "index.astro").read_text(encoding="utf-8")
    assert "{marginRange}" in hero
    assert not re.search(r"\d+(\.\d+)?% to \d+(\.\d+)?%", hero), "hero range is hardcoded again"


TRENDS = json.loads((DATA / "trends.json").read_text())
CY2025 = ["Q1 2025", "Q2 2025", "Q3 2025", "Q4 2025"]


def _net_by_channel(quarters):
    """Mirror of synthesizeFromTrends layers 0 and 4: revenue and
    contribution - promo - dispute labour, summed per channel."""
    revenue, net = {}, {}
    for q in TRENDS:
        if q["quarter"] not in quarters:
            continue
        for c in q["channels"]:
            name = c["channel_name"]
            revenue[name] = revenue.get(name, 0) + c["revenue"]
            net[name] = net.get(name, 0) + c["contribution"] - c["promo"] - c["overhead"]
    return revenue, net


def test_hero_reads_margin_and_revenue_from_the_same_cy2025_quarters():
    import re
    hero = (ROOT / "src" / "pages" / "index.astro").read_text(encoding="utf-8")
    quarters = re.search(r"CY2025_QUARTERS = \[([^\]]*)\]", hero)
    assert quarters, "hero no longer names its CY2025 quarters"
    assert re.findall(r"'([^']+)'", quarters.group(1)) == CY2025
    assert "synthesizeFromTrends(" in hero
    assert "layers.json" not in hero, "hero margin is back on the 3-year average"
    assert "{revenueLabel}" in hero
    assert not re.search(r"\$\d+(\.\d+)?M", hero), "hero revenue is hardcoded again"


def test_trend_synthesis_matches_layers_json_over_the_full_range():
    # Guards the field choice: the trends-based layer 4 equals layers.json's
    # layer 4 when summed over every quarter (annual average = total / 3).
    revenue, net = _net_by_channel([q["quarter"] for q in TRENDS])
    for name in revenue:
        assert round(revenue[name] / 3, 2) == round(_value(0, name), 2), name
        assert abs(net[name] / 3 - _value(4, name)) < 0.05, name


def test_cy2025_hero_figures_are_the_expected_values():
    revenue, net = _net_by_channel(CY2025)
    margins = {n: net[n] / revenue[n] * 100 for n in revenue}
    assert f"{min(margins.values()):.1f}" == "44.6", margins
    assert f"{max(margins.values()):.1f}" == "55.9", margins
    assert f"{sum(revenue.values()) / 1e6:.1f}" == "25.3"
    # "distribution lands at the bottom": the three lowest are distributors
    bottom = sorted(margins, key=margins.get)[:3]
    types = {c["channel_name"]: c["channel_type"] for c in TRENDS[0]["channels"]}
    assert all(types[n] == "distributor" for n in bottom), bottom


def test_method_note_states_recorded_hours_and_data_copy():
    assert METHOD["recorded_dispute_hours_3yr"] > METHOD["assumed_dispute_hours_3yr"]
    assert METHOD["assumed_dispute_hours_3yr"] == 5142.0  # 3,428 chargebacks x 1.5 h
    assert METHOD["data_copy_date"] == "2026-06-30"
