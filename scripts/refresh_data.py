"""Single-command data refresh: query DB, update constants, regenerate JSON, validate.

Usage: python scripts/refresh_data.py

Connects to cinderhaven-db on Fly.io via flyctl, extracts data,
updates generate_json.py constants, regenerates all JSON files, and runs the
prose validation test. Reports any data drift.

Requires: flyctl authenticated and on PATH.
"""
import ast
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
GENERATE_SCRIPT = SCRIPTS / "generate_json.py"
DATA_DIR = ROOT / "src" / "data"
TEST_SCRIPT = ROOT / "tests" / "test_prose_data.py"

APP = "cinderhaven-db"

# A promo billback the platform marks inside_trade_allowance is a part of its
# payment's trade allowance, so it is never added to trade (platform U11, ruling
# 20261223-2316). to_jsonb reads the flag as NULL on a database built before the
# column, where every row counts as it did.
NOT_INSIDE_TRADE = """fd.deduction_id NOT IN (
    SELECT a.deduction_id FROM public_intermediate.int_all_deductions a
    WHERE (to_jsonb(a) ->> 'inside_trade_allowance') = 'true'
)"""


def run_sql(sql):
    """Run SQL against cinderhaven-db via flyctl stdin pipe."""
    cmd = ["flyctl", "postgres", "connect", "-a", APP]
    full_sql = "\\pset pager off\n\\pset footer off\n\\c cinderhaven\n" + sql
    result = subprocess.run(
        cmd, input=full_sql, capture_output=True, text=True, timeout=120
    )
    if result.returncode != 0:
        print(f"ERROR: flyctl failed:\n{result.stderr}", file=sys.stderr)
        sys.exit(1)
    return result.stdout


def parse_table(output):
    """Parse psql tabular output into list of dicts."""
    lines = output.strip().split("\n")
    data_lines = []
    headers = None
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("Pager") or stripped.startswith("You are now"):
            continue
        if set(stripped) <= {"-", "+", " "}:
            continue
        if stripped.startswith("(") and stripped.endswith("rows)"):
            continue
        if "\x1b" in line or "[?" in line:
            clean = re.sub(r'\x1b\[[^a-zA-Z]*[a-zA-Z]|\[\?[0-9]+[hl]', '', line).strip()
            if not clean or set(clean) <= {"-", "+", " "}:
                continue
            stripped = clean
        if "|" not in stripped:
            continue
        if headers is None:
            headers = [h.strip() for h in stripped.split("|")]
        else:
            values = [v.strip() for v in stripped.split("|")]
            if len(values) == len(headers):
                data_lines.append(dict(zip(headers, values)))
    return data_lines


def fetch_revenue():
    """Fetch total revenue by channel (all dates, no filter)."""
    sql = """
SELECT channel, revenue FROM (
    SELECT dr.retailer_name AS channel,
           ROUND(SUM(fo.total_value)::numeric, 2) AS revenue
    FROM public_marts.fct_retailer_orders fo
    JOIN public_marts.dim_retailers dr ON dr.retailer_id = fo.retailer_id
    GROUP BY dr.retailer_name
    UNION ALL
    SELECT dd.distributor_name AS channel,
           ROUND(SUM(fo.total_value)::numeric, 2) AS revenue
    FROM public_marts.fct_distributor_orders fo
    JOIN public_marts.dim_distributors dd ON dd.distributor_id = fo.distributor_id
    GROUP BY dd.distributor_name
    UNION ALL
    SELECT 'DTC' AS channel,
           ROUND(SUM(fo.gross_revenue)::numeric, 2) AS revenue
    FROM public_marts.fct_dtc_orders fo
) combined ORDER BY revenue DESC;
"""
    rows = parse_table(run_sql(sql))
    return {r["channel"]: float(r["revenue"]) for r in rows if r.get("channel")}


def fetch_deductions():
    """Fetch deductions by channel and type (retailer + distributor)."""
    sql = f"""
SELECT channel, deduction_type, event_count, total_amount FROM (
    SELECT dr.retailer_name AS channel,
           fd.deduction_type,
           COUNT(*)::int AS event_count,
           ROUND(SUM(fd.deduction_amount)::numeric, 2) AS total_amount
    FROM public_marts.fct_retailer_deductions fd
    JOIN public_marts.dim_retailers dr ON dr.retailer_id = fd.retailer_id
    WHERE {NOT_INSIDE_TRADE}
    GROUP BY dr.retailer_name, fd.deduction_type
    UNION ALL
    SELECT dd.distributor_name AS channel,
           fd.deduction_type,
           COUNT(*)::int AS event_count,
           ROUND(SUM(fd.deduction_amount)::numeric, 2) AS total_amount
    FROM public_marts.fct_distributor_deductions fd
    JOIN public_marts.dim_distributors dd ON dd.distributor_id = fd.distributor_id
    WHERE {NOT_INSIDE_TRADE}
    GROUP BY dd.distributor_name, fd.deduction_type
) combined ORDER BY channel, total_amount DESC;
"""
    rows = parse_table(run_sql(sql))
    result = {}
    for r in rows:
        try:
            name = r["channel"]
            dtype = r["deduction_type"]
            amount = float(r["total_amount"])
            count = int(r["event_count"])
            result.setdefault(name, {})[dtype] = (amount, count)
        except (ValueError, KeyError):
            continue
    return result


def fetch_disputes():
    """Fetch dispute and event counts by channel.

    Recorded dispute_labor_hours are not read: definition R (owner ruling
    2026-12-05) prices labour as chargebacks x 1.5 h x $35, an assumption.
    """
    sql = """
SELECT channel, disputes, events FROM (
    SELECT dr.retailer_name AS channel,
           COUNT(DISTINCT fd.dispute_id)::int AS disputes,
           COUNT(*)::int AS events
    FROM public_marts.fct_retailer_deductions fd
    JOIN public_marts.dim_retailers dr ON dr.retailer_id = fd.retailer_id
    WHERE fd.dispute_id IS NOT NULL
    GROUP BY dr.retailer_name
    UNION ALL
    SELECT dd.distributor_name AS channel,
           COUNT(DISTINCT fd.dispute_id)::int AS disputes,
           COUNT(*)::int AS events
    FROM public_marts.fct_distributor_deductions fd
    JOIN public_marts.dim_distributors dd ON dd.distributor_id = fd.distributor_id
    WHERE fd.dispute_id IS NOT NULL
    GROUP BY dd.distributor_name
) combined ORDER BY disputes DESC;
"""
    rows = parse_table(run_sql(sql))
    result = {}
    for r in rows:
        try:
            result[r["channel"]] = {
                "disputes": int(r["disputes"]),
                "events": int(r["events"]),
            }
        except (ValueError, KeyError):
            continue
    return result


def fetch_quarterly_data():
    """Fetch quarterly revenue and deductions for trends."""
    rev_sql = """
SELECT q, channel, revenue FROM (
    SELECT DATE_TRUNC('quarter', fo.po_date)::date AS q,
           dr.retailer_name AS channel,
           ROUND(SUM(fo.total_value)::numeric, 2) AS revenue
    FROM public_marts.fct_retailer_orders fo
    JOIN public_marts.dim_retailers dr ON dr.retailer_id = fo.retailer_id
    GROUP BY q, dr.retailer_name
    UNION ALL
    SELECT DATE_TRUNC('quarter', fo.po_date)::date AS q,
           dd.distributor_name AS channel,
           ROUND(SUM(fo.total_value)::numeric, 2) AS revenue
    FROM public_marts.fct_distributor_orders fo
    JOIN public_marts.dim_distributors dd ON dd.distributor_id = fo.distributor_id
    GROUP BY q, dd.distributor_name
    UNION ALL
    SELECT DATE_TRUNC('quarter', fo.created_at)::date AS q,
           'DTC' AS channel,
           ROUND(SUM(fo.gross_revenue)::numeric, 2) AS revenue
    FROM public_marts.fct_dtc_orders fo
    GROUP BY q
) combined ORDER BY q, channel;
"""
    rev_rows = parse_table(run_sql(rev_sql))
    quarterly_rev = {}
    for r in rev_rows:
        try:
            q = r["q"]
            quarterly_rev.setdefault(q, {})[r["channel"]] = float(r["revenue"])
        except (ValueError, KeyError):
            continue

    ded_sql = f"""
SELECT q, channel, deductions FROM (
    SELECT DATE_TRUNC('quarter', fd.deduction_date)::date AS q,
           dr.retailer_name AS channel,
           ROUND(SUM(fd.deduction_amount)::numeric, 2) AS deductions
    FROM public_marts.fct_retailer_deductions fd
    JOIN public_marts.dim_retailers dr ON dr.retailer_id = fd.retailer_id
    WHERE {NOT_INSIDE_TRADE}
    GROUP BY q, dr.retailer_name
    UNION ALL
    SELECT DATE_TRUNC('quarter', fd.deduction_date)::date AS q,
           dd.distributor_name AS channel,
           ROUND(SUM(fd.deduction_amount)::numeric, 2) AS deductions
    FROM public_marts.fct_distributor_deductions fd
    JOIN public_marts.dim_distributors dd ON dd.distributor_id = fd.distributor_id
    WHERE {NOT_INSIDE_TRADE}
    GROUP BY q, dd.distributor_name
) combined ORDER BY q, channel;
"""
    ded_rows = parse_table(run_sql(ded_sql))
    quarterly_ded = {}
    for r in ded_rows:
        try:
            q = r["q"]
            quarterly_ded.setdefault(q, {})[r["channel"]] = float(r["deductions"])
        except (ValueError, KeyError):
            continue

    return quarterly_rev, quarterly_ded


def fetch_r_inputs():
    """Fetch promo spend and chargeback counts, 3-yr and by quarter (definition R).

    Same sources as generate_json.fetch_live_channel_data: fct_promotions,
    fct_chargebacks, stg_distributor_chargebacks, fct_dtc_chargebacks.
    """
    promo_rows = parse_table(run_sql("""
SELECT retailer AS channel, ROUND(SUM(promo_cost)::numeric, 2) AS promo
FROM public_marts.fct_promotions GROUP BY retailer;
"""))
    cb_rows = parse_table(run_sql("""
SELECT channel, chargebacks FROM (
    SELECT retailer AS channel, COUNT(*)::int AS chargebacks
    FROM public_marts.fct_chargebacks GROUP BY retailer
    UNION ALL
    SELECT dd.distributor_name AS channel, COUNT(*)::int AS chargebacks
    FROM public_staging.stg_distributor_chargebacks sc
    JOIN public_marts.dim_distributors dd ON dd.distributor_id = sc.distributor_id
    GROUP BY dd.distributor_name
    UNION ALL
    SELECT 'DTC' AS channel, COUNT(*)::int AS chargebacks
    FROM public_marts.fct_dtc_chargebacks
) combined;
"""))
    qpromo_rows = parse_table(run_sql("""
SELECT DATE_TRUNC('quarter', start_week)::date AS q, retailer AS channel,
       ROUND(SUM(promo_cost)::numeric, 2) AS promo
FROM public_marts.fct_promotions GROUP BY q, retailer ORDER BY q, retailer;
"""))
    qcb_rows = parse_table(run_sql("""
SELECT DATE_TRUNC('quarter', month)::date AS q, retailer AS channel,
       COUNT(*)::int AS chargebacks
FROM public_marts.fct_chargebacks GROUP BY q, retailer ORDER BY q, retailer;
"""))
    out = {"promo": {}, "chargebacks": {}, "quarterly_promo": {}, "quarterly_chargebacks": {}}
    for r in promo_rows:
        out["promo"][r["channel"]] = float(r["promo"])
    for r in cb_rows:
        out["chargebacks"][r["channel"]] = int(r["chargebacks"])
    for r in qpromo_rows:
        out["quarterly_promo"].setdefault(r["q"], {})[r["channel"]] = float(r["promo"])
    for r in qcb_rows:
        out["quarterly_chargebacks"].setdefault(r["q"], {})[r["channel"]] = int(r["chargebacks"])
    return out


def _current_constant(content, name):
    """Read a dict constant from generate_json.py source without importing it."""
    m = re.search(rf"^{name} = (\{{.*?\n\}})", content, flags=re.M | re.S)
    if not m:
        raise RuntimeError(f"refresh_data: {name} not found in generate_json.py")
    return ast.literal_eval(m.group(1))


def _quarterly_block(name, data, fmt):
    block = f"{name} = {{\n"
    for q in sorted(data):
        inner = ", ".join(f'"{n}": {fmt(v)}' for n, v in data[q].items())
        block += f'    "{q}": {{{inner}}},\n'
    return block + "}"


def _safe_sub(content, pattern, replacement, label, flags=0):
    """Replace pattern in content, raising if no match found."""
    new_content, count = re.subn(pattern, replacement, content, count=1, flags=flags)
    if count == 0:
        raise RuntimeError(
            f"refresh_data: failed to match {label} pattern in generate_json.py. "
            "File may have been manually edited into an unexpected format."
        )
    return new_content


def update_generate_script(revenue, deductions, disputes, quarterly_rev, quarterly_ded, r_inputs):
    """Update the constants in generate_json.py with fresh data.

    Writes the definition-R inputs (promo, chargebacks, quarterly promo and
    chargebacks) and never dispute hours. DTC costs (shipping, platform fees,
    refunds, chargebacks) are not fetched here; the current DTC rows of
    DEDUCTIONS and QUARTERLY_DEDUCTIONS are carried forward so a refresh does
    not drop them. Creates a .bak backup before writing. Restores on failure.
    """
    backup_path = GENERATE_SCRIPT.with_suffix(".py.bak")
    original_content = GENERATE_SCRIPT.read_text(encoding="utf-8")
    backup_path.write_text(original_content, encoding="utf-8")

    try:
        content = original_content
        deductions = dict(deductions)
        quarterly_ded = {q: dict(v) for q, v in quarterly_ded.items()}
        current_ded = _current_constant(content, "DEDUCTIONS")
        if "DTC" not in deductions and "DTC" in current_ded:
            deductions["DTC"] = current_ded["DTC"]
        for q, row in _current_constant(content, "QUARTERLY_DEDUCTIONS").items():
            if "DTC" in row and "DTC" not in quarterly_ded.get(q, {}):
                quarterly_ded.setdefault(q, {})["DTC"] = row["DTC"]

        # Update FISCAL_REVENUE
        new_rev = "FISCAL_REVENUE = {\n"
        for name, rev in revenue.items():
            new_rev += f'    "{name}": {rev:.2f},\n'
        new_rev += "}"
        content = _safe_sub(content, r"FISCAL_REVENUE = \{[^}]+\}", new_rev, "FISCAL_REVENUE")

        # Update DEDUCTIONS (multi-line nested dict)
        new_ded = "DEDUCTIONS = {\n"
        for channel, types in deductions.items():
            new_ded += f'    "{channel}": {{\n'
            for dtype, (amount, count) in types.items():
                new_ded += f'        "{dtype}": ({amount}, {count}),\n'
            new_ded += "    },\n"
        new_ded += "}"
        content = _safe_sub(content, r"^DEDUCTIONS = \{.*?\n\}", new_ded, "DEDUCTIONS", flags=re.DOTALL | re.M)

        # Update DISPUTE_DATA
        new_disputes = "DISPUTE_DATA = {\n"
        for name, d in disputes.items():
            new_disputes += f'    "{name}": {{"disputes": {d["disputes"]}, "events": {d["events"]}}},\n'
        new_disputes += '    "DTC": {"disputes": 0, "events": 0},\n'
        new_disputes += "}"
        content = _safe_sub(content, r"^DISPUTE_DATA = \{.*?\n\}", new_disputes, "DISPUTE_DATA", flags=re.DOTALL | re.M)

        # Update PROMO_COSTS and CHARGEBACKS (every channel; 0 where the data has none)
        new_promo = "PROMO_COSTS = {\n"
        for name in revenue:
            new_promo += f'    "{name}": {r_inputs["promo"].get(name, 0.0):.2f},\n'
        new_promo += "}"
        content = _safe_sub(content, r"^PROMO_COSTS = \{.*?\n\}", new_promo, "PROMO_COSTS", flags=re.DOTALL | re.M)
        new_cb = "CHARGEBACKS = {\n"
        for name in revenue:
            new_cb += f'    "{name}": {r_inputs["chargebacks"].get(name, 0)},\n'
        new_cb += "}"
        content = _safe_sub(content, r"^CHARGEBACKS = \{.*?\n\}", new_cb, "CHARGEBACKS", flags=re.DOTALL | re.M)

        content = _safe_sub(content, r"^QUARTERLY_PROMO = \{.*?\n\}",
                            _quarterly_block("QUARTERLY_PROMO", r_inputs["quarterly_promo"], lambda v: f"{v:.2f}"),
                            "QUARTERLY_PROMO", flags=re.DOTALL | re.M)
        content = _safe_sub(content, r"^QUARTERLY_CHARGEBACKS = \{.*?\n\}",
                            _quarterly_block("QUARTERLY_CHARGEBACKS", r_inputs["quarterly_chargebacks"], str),
                            "QUARTERLY_CHARGEBACKS", flags=re.DOTALL | re.M)

        # Update QUARTERLY_REVENUE
        new_qrev = "QUARTERLY_REVENUE = {\n"
        for q in sorted(quarterly_rev.keys()):
            channels = quarterly_rev[q]
            inner = ", ".join(f'"{n}": {v:.2f}' for n, v in channels.items())
            new_qrev += f'    "{q}": {{{inner}}},\n'
        new_qrev += "}"
        content = _safe_sub(content, r"^QUARTERLY_REVENUE = \{.*?\n\}", new_qrev, "QUARTERLY_REVENUE", flags=re.DOTALL | re.M)

        # Update QUARTERLY_DEDUCTIONS
        new_qded = "QUARTERLY_DEDUCTIONS = {\n"
        for q in sorted(quarterly_ded.keys()):
            channels = quarterly_ded[q]
            inner = ", ".join(f'"{n}": {v:.2f}' for n, v in channels.items())
            new_qded += f'    "{q}": {{{inner}}},\n'
        new_qded += "}"
        content = _safe_sub(content, r"^QUARTERLY_DEDUCTIONS = \{.*?\n\}", new_qded, "QUARTERLY_DEDUCTIONS", flags=re.DOTALL | re.M)

        GENERATE_SCRIPT.write_text(content, encoding="utf-8")
        backup_path.unlink()

    except Exception:
        GENERATE_SCRIPT.write_text(original_content, encoding="utf-8")
        backup_path.unlink(missing_ok=True)
        raise


def snapshot_json():
    """Capture current JSON state for diff comparison."""
    result = {}
    for name in ["channels.json", "layers.json", "trends.json"]:
        path = DATA_DIR / name
        if path.exists():
            result[name] = json.loads(path.read_text())
    return result


def report_diff(before, after):
    """Report meaningful differences between JSON snapshots."""
    changed = False
    for name in ["channels.json", "layers.json", "trends.json"]:
        if before.get(name) != after.get(name):
            print(f"  CHANGED: {name}")
            changed = True
            if name == "channels.json" and name in before and name in after:
                for old, new in zip(before[name], after[name]):
                    if old["gross_revenue"] != new["gross_revenue"]:
                        delta = new["gross_revenue"] - old["gross_revenue"]
                        print(f"    {old['channel_name']}: revenue {'+' if delta > 0 else ''}{delta:,.2f}")
        else:
            print(f"  unchanged: {name}")
    return changed


def main():
    print("=" * 50)
    print("Channel Profitability — Data Refresh")
    print("=" * 50)
    print()

    print("[1/6] Capturing current JSON state...")
    before = snapshot_json()

    print("[2/6] Querying revenue from cinderhaven-db...")
    revenue = fetch_revenue()
    if not revenue:
        print("ERROR: No revenue data returned. Check flyctl auth.", file=sys.stderr)
        sys.exit(1)
    print(f"  Found {len(revenue)} channels, total ${sum(revenue.values()):,.0f}")

    print("[3/6] Querying deductions and disputes...")
    deductions = fetch_deductions()
    disputes = fetch_disputes()
    print(f"  {len(deductions)} channels with deductions")
    print(f"  {sum(d['disputes'] for d in disputes.values())} total disputes")

    print("[4/6] Querying quarterly data...")
    quarterly_rev, quarterly_ded = fetch_quarterly_data()
    print(f"  {len(quarterly_rev)} quarters of revenue data")
    print(f"  {len(quarterly_ded)} quarters of deduction data")
    r_inputs = fetch_r_inputs()
    print(f"  promo ${sum(r_inputs['promo'].values()):,.2f}, "
          f"{sum(r_inputs['chargebacks'].values())} chargebacks")

    print("[5/6] Updating generate_json.py constants...")
    update_generate_script(revenue, deductions, disputes, quarterly_rev, quarterly_ded, r_inputs)

    print("  Running generate_json.py...")
    result = subprocess.run(
        [sys.executable, str(GENERATE_SCRIPT)],
        capture_output=True, text=True
    )
    if result.returncode != 0:
        print(f"ERROR: generate_json.py failed:\n{result.stderr}", file=sys.stderr)
        sys.exit(1)
    for line in result.stdout.strip().split("\n"):
        print(f"  {line}")

    after = snapshot_json()
    print("\n[6/6] Comparing JSON output...")
    changed = report_diff(before, after)

    print("\n--- Prose Validation ---")
    result = subprocess.run(
        [sys.executable, str(TEST_SCRIPT)],
        capture_output=True, text=True
    )
    print(result.stdout)
    if result.returncode != 0:
        print("WARNING: Prose validation FAILED. MDX prose needs updating.")
        print(result.stdout)
        sys.exit(1)

    print("\n" + "=" * 50)
    if changed:
        print("DATA DRIFT DETECTED — JSON files updated.")
        print("Review changes and update MDX prose if validation failed.")
    else:
        print("No data drift. All files match the database.")
    print("=" * 50)


if __name__ == "__main__":
    main()
