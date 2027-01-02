"""Every deduction type the platform writes since 2026-12-23 is sorted and named."""
import importlib.util
from pathlib import Path

PLATFORM_TYPES = ("short_ship", "late_otif", "damaged_unsaleables", "spoilage_shortdated", "receiving_miscount",
                  "label_pallet_asn", "pricing_error", "post_audit", "overage", "other", "promo_billback", "slotting")


def _mod(name):
    path = Path(__file__).resolve().parent.parent / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_every_type_is_counted_once_and_has_a_label():
    g = _mod("generate_json")
    counted = g.TRADE_TYPES + g.COMPLIANCE_TYPES
    for dtype in PLATFORM_TYPES:
        assert counted.count(dtype) == 1, dtype
        assert dtype in g.TYPE_LABELS, dtype


def test_late_deductions_land_in_logistics_fines(monkeypatch):
    g = _mod("generate_json")
    monkeypatch.setitem(g.DEDUCTIONS, "Walmart", {"late_otif": (300.0, 3), "label_pallet_asn": (600.0, 6)})
    walmart = next(c for c in g.compute_channel_data() if c["channel_name"] == "Walmart")
    assert walmart["logistics_fines"] == round(300 / g.YEARS, 2)
    assert walmart["quality_fines"] == round(600 / g.YEARS, 2)
