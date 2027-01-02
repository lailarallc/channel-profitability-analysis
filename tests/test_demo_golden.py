"""Demo golden lock — channel-profitability-analysis.

Byte-locks the three committed demo JSON the React app renders and pins the
figures the 07-31 audit cared about — above all the P1 the audit flagged: fines
must actually be subtracted in the cost waterfall (they were "vanishing" in
filtered views before). The layer stack's "After Compliance Fines" layer sits
below "After Trade Deductions" by the fines total; if that stops being true, this
fails.

If a SHA or a figure moves, STOP: a golden moved.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "src" / "data"

GOLDEN_SHA256 = {
    "channels.json": "3eebb5687091c80f",
    "layers.json": "c639c22549a61741",
    "trends.json": "cd686b90e432ebcd",
}


@pytest.fixture(scope="module")
def layers():
    return json.loads((DATA / "layers.json").read_text())


@pytest.mark.parametrize("name", sorted(GOLDEN_SHA256))
def test_demo_data_sha256_prefix(name):
    digest = hashlib.sha256((DATA / name).read_bytes()).hexdigest()[:16]
    assert digest == GOLDEN_SHA256[name], (
        f"{name} changed (sha256[:16] {digest} != golden {GOLDEN_SHA256[name]}) "
        "— a demo golden moved; STOP and report."
    )


def _layer_total(layers, i):
    return round(sum(c["value"] for c in layers[i]["channels"]), 2)


def test_the_fines_step_takes_something_off(layers):
    """True on any data: the step is there under its name, and it lowers the total. The name changed on 2027-01-02
    ("fines" called retailers' audit claims fines); layers.json takes the new one at its next refresh."""
    assert layers[3]["label"] in ("After Compliance Fines", "After Deductions and Fines")
    assert _layer_total(layers, 2) > _layer_total(layers, 3)


def test_fines_are_subtracted_in_the_waterfall(layers):
    # THE P1: fines must reduce contribution. Layer 3 "After Compliance Fines"
    # sits below layer 2 "After Trade Deductions" by the fines total (~$237K,
    # the audit's ~$249K). If fines "vanish" again, l2 == l3 and this fails.
    assert layers[2]["label"] == "After Trade Deductions"
    after_deductions = _layer_total(layers, 2)
    after_fines = _layer_total(layers, 3)
    fines = round(after_deductions - after_fines, 2)
    # Moved 2026-12-05 by definition R: promo now from fct_promotions
    assert after_deductions == 12900103.85
    assert after_fines == 12663172.07
    assert fines == 236931.78
    assert fines > 0                      # fines actually subtracted, not vanished


def test_net_contribution_after_fines_and_overhead(layers):
    assert layers[4]["label"] == "Net Contribution"
    net = _layer_total(layers, 4)
    assert net == 12603182.07  # R: labour = chargebacks x 1.5 h x $35 (assumption)
    # net is strictly below after-fines (overhead also subtracted)
    assert net < _layer_total(layers, 3)


def test_headline_annual_average_revenue():
    channels = json.loads((DATA / "channels.json").read_text())
    total = round(sum(c["gross_revenue"] for c in channels), 2)
    assert total == 25544477.16     # ~$25.5M/yr annual average (the headline basis)


def test_default_view_matches_headline_basis():
    # Standardized: the default landing view uses the annual-average basis so it
    # matches the headline narrative (both read channels.json) — not FY2025 in
    # the chart while the headline cites the annual average.
    app = (ROOT / "src" / "components" / "App.tsx").read_text(encoding="utf-8")
    assert "const DEFAULT_TIME_FILTER = 'full'" in app
    cm = (ROOT / "src" / "lib" / "computeMetrics.ts").read_text(encoding="utf-8")
    # Fines are part of trends.json `deductions`, so the filtered-view stack moves
    # them to their own step and counts them once (fixed 2026-12-05; the old
    # `d.contribution - d.fines` subtracted them a second time).
    assert "d.contribution + d.fines - d.promo" in cm
    assert "d.contribution - d.fines" not in cm


def test_filtered_views_over_all_quarters_match_the_annual_view():
    # Net contribution summed over all 13 quarters, with the filtered-view
    # formula, equals 3 x the annual-average layers.json figure for every channel.
    trends = json.loads((DATA / "trends.json").read_text())
    layers = json.loads((DATA / "layers.json").read_text())
    for ch in layers[4]["channels"]:
        name = ch["channel_name"]
        rows = [c for q in trends for c in q["channels"] if c["channel_name"] == name]
        net = sum(c["contribution"] - c["promo"] - c["overhead"] for c in rows)
        fines = sum(c["fines"] for c in rows)
        assert abs(net / 3 - ch["value"]) < 0.05, name
        after_fines = next(c["value"] for c in layers[3]["channels"] if c["channel_name"] == name)
        after_deductions = next(c["value"] for c in layers[2]["channels"] if c["channel_name"] == name)
        assert abs(fines / 3 - (after_deductions - after_fines)) < 0.05, name
