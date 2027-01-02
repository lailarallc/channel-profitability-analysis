"""
Generate channels.json, layers.json, and trends.json.
Revenue and COGS from Postgres fact tables when available,
falling back to snapshot values for offline use.
Run from project root: python scripts/generate_json.py
"""
import json
import os
import sys
from pathlib import Path
from urllib.parse import unquote, urlsplit

import channel_economics
import prod_guard


def _load_dotenv(path=Path(__file__).resolve().parent.parent / ".env"):
    """Load the repo's gitignored .env; variables already set (CI, Fly) win."""
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            key, sep, val = line.strip().partition("=")
            if sep and key and not key.startswith("#"):
                os.environ.setdefault(key.strip(), val.strip().strip("'\""))


_load_dotenv()

try:
    import psycopg2
    import psycopg2.extras
    _HAS_PG = True
except ImportError:
    _HAS_PG = False

# === SNAPSHOT DATA (full dataset, all dates) ===
# Extracted from Postgres 2026-06-13. Used as offline fallback when Postgres
# is unavailable. Live path queries fact tables directly (no date filter).

# Catalog-true ratios: SUM(units ordered x raw.sku_costs.cogs_per_unit) /
# invoiced revenue per channel, certified replica 2026-06-12. Distributors
# buy the same units at lower prices, so their COGS ratio is HIGHER than
# retail. The previous hand-entered ratios (7.6-16.9% wholesale) were ~3x
# low and inverted. refresh_data.py rewrites them from the cost of the invoiced units.
COGS_RATIOS = {
    "UNFI": 0.5349, "DPI Northwest": 0.5453, "KeHE": 0.5233,
    "DTC": 0.1740,
    "Sprouts": 0.4387, "Whole Foods": 0.4163, "Regional Group": 0.4634,
    "Kroger": 0.4637, "Walmart": 0.4818, "Costco": 0.5015,
}

FISCAL_REVENUE = {
    "UNFI": 9645587.52, "DPI Northwest": 5428616.16, "KeHE": 8864325.12,
    "DTC": 566125.33,
    "Sprouts": 8259744.72, "Whole Foods": 9832363.68, "Regional Group": 6080585.28,
    "Kroger": 10557622.80, "Walmart": 10789650.00, "Costco": 6608810.88,
}

DEDUCTIONS = {
    "UNFI": {
        "promo_billback": (24376.00, 155), "pricing_error": (30863.47, 193),
        "short_ship": (4074.00, 171), "damaged": (31234.08, 182),
        "late_delivery": (8699.24, 131),
    },
    "DPI Northwest": {
        "promo_billback": (13959.28, 98), "pricing_error": (12582.52, 94),
        "short_ship": (2228.46, 91), "damaged": (10765.70, 75),
        "late_delivery": (5785.04, 84),
    },
    "KeHE": {
        "promo_billback": (24720.73, 144), "pricing_error": (23005.35, 145),
        "short_ship": (3315.96, 140), "damaged": (24907.74, 155),
        "late_delivery": (7615.06, 112),
    },
    "DTC": {
        "shipping_fulfillment": (113885.24, 18497),
        "platform_payment_fees": (30563.33, 18497),
        "returns_refunds": (21966.79, 820),
        "chargebacks_dtc": (2090.20, 71),
    },
    "Sprouts": {
        "promo_billback": (23189.33, 243), "pricing_error": (25973.04, 246),
        "short_ship": (11423.13, 575), "slotting": (24824.62, 237),
        "label_fine": (24681.22, 253), "spoilage": (22940.62, 233),
        "damaged": (24226.48, 237), "pallet_fine": (23477.52, 249), "late_delivery": (896.48, 26),
    },
    "Whole Foods": {
        "promo_billback": (28091.69, 274), "pricing_error": (30531.00, 272),
        "short_ship": (11460.79, 565), "slotting": (27032.97, 262),
        "label_fine": (26632.49, 254), "spoilage": (27111.99, 264),
        "damaged": (32695.33, 296), "pallet_fine": (26214.92, 272), "late_delivery": (968.75, 25),
    },
    "Regional Group": {
        "promo_billback": (16491.49, 180), "pricing_error": (16543.22, 166),
        "short_ship": (6655.48, 338), "slotting": (18755.75, 179),
        "label_fine": (15523.65, 171), "spoilage": (16904.28, 183),
        "damaged": (16867.14, 175), "pallet_fine": (15422.35, 177),
    },
    "Kroger": {
        "promo_billback": (29274.87, 313), "pricing_error": (26708.14, 287),
        "short_ship": (17320.02, 869), "slotting": (30382.15, 327),
        "label_fine": (29901.25, 317), "spoilage": (29269.37, 314),
        "damaged": (28400.02, 303), "pallet_fine": (29805.47, 311), "late_delivery": (1431.12, 42),
    },
    "Walmart": {
        "promo_billback": (27537.41, 315), "pricing_error": (29768.47, 333),
        "short_ship": (20861.94, 1049), "slotting": (30050.41, 329),
        "label_fine": (28360.03, 316), "spoilage": (33291.04, 346),
        "damaged": (32433.19, 340), "pallet_fine": (31049.82, 318), "late_delivery": (4810.68, 141),
    },
    "Costco": {
        "promo_billback": (20497.41, 225), "pricing_error": (18943.43, 210),
        "short_ship": (10150.71, 508), "slotting": (18483.02, 212),
        "label_fine": (16992.60, 199), "spoilage": (19073.70, 233),
        "damaged": (18964.59, 207), "pallet_fine": (19385.33, 231),
    },
}

DISPUTE_DATA = {
    "Walmart": {"disputes": 1326, "events": 3487},
    "Kroger": {"disputes": 1213, "events": 3083},
    "Whole Foods": {"disputes": 984, "events": 2484},
    "Sprouts": {"disputes": 891, "events": 2299},
    "Costco": {"disputes": 791, "events": 2025},
    "Regional Group": {"disputes": 596, "events": 1569},
    "UNFI": {"disputes": 333, "events": 832},
    "KeHE": {"disputes": 251, "events": 696},
    "DPI Northwest": {"disputes": 180, "events": 442},
    "DTC": {"disputes": 0, "events": 0},
}

YEARS = 3  # FY2024–FY2026; snapshot constants are 3yr cumulative, JSON emits annual averages

# Contribution definition R (owner ruling 2026-12-05), shared with
# where-the-money-comes-from:
#   revenue - COGS - all deductions (gross, BEFORE dispute recoveries)
#   - promo (fct_promotions) - DTC shipping, platform fees, refunds, chargebacks
#   - dispute labour.
# Dispute labour is an ASSUMPTION, not a ledger cost: 1.5 hours at $35 charged
# on every chargeback, whether or not it was disputed.
LABOUR_HOURS_PER_CHARGEBACK = 1.5
OVERHEAD_RATE = 35.00  # $/hr fully loaded
LABOUR_LABEL = "Dispute labour (assumption: 1.5 h x $35 per chargeback)"

# Promo spend, 3-yr total per retailer: SUM(promo_cost) FROM
# public_marts.fct_promotions GROUP BY retailer (extraction 2026-06-30, the
# same pull as where-the-money-comes-from's snapshot). Sums to the canon's
# trade.promotional_spend.trailing_36m ($328,890.88); a test pins this.
# Distributors and DTC carry no promotions in the data model.
# Empty when no promotion in the data has a cost: it is not in the data, which is not $0.
PROMO_COSTS = {
    "UNFI": 0.00, "DPI Northwest": 0.00, "KeHE": 0.00,
    "DTC": 0.00,
    "Sprouts": 66709.19, "Whole Foods": 46645.73, "Regional Group": 30281.85,
    "Kroger": 37950.82, "Walmart": 79727.12, "Costco": 67576.17,
}

# Chargeback counts, 3-yr total: public_marts.fct_chargebacks (retailers),
# public_staging.stg_distributor_chargebacks (distributors),
# public_marts.fct_dtc_chargebacks (DTC). Extraction 2026-06-30, the same pull
# as where-the-money-comes-from's snapshot. Dispute labour = count x 1.5 h x $35.
CHARGEBACKS = {
    "Walmart": 1047, "Kroger": 711, "Whole Foods": 392, "Sprouts": 332,
    "Costco": 252, "Regional Group": 139,
    "UNFI": 236, "KeHE": 161, "DPI Northwest": 87,
    "DTC": 71,
}

# The trade allowance the retailers' and distributors' orders accrued, 3-yr total and by quarter (owner, 2027-01-01: the
# margin counts it, with the figure before it beside it). Empty on a copy of the data pulled before it was counted.
TRADE_ALLOWANCE = {
}
QUARTERLY_ALLOWANCE = {
}

# The platform's own company margin and what closes the bridge to it, 3-yr totals; written with TRADE_ALLOWANCE.
PLATFORM = {
}

# Canon bridge inputs (3-yr totals). The canon's contribution_commercial_pct
# (public_marts.mart_channel_contribution) nets dispute recoveries and
# subtracts chargeback dollars; R does neither. Retailer figures read from the
# retailer replica (retailer-deduction-recovery/data/cinderhaven_deductions.db,
# 2026-06-30 pull; its deduction, promo and chargeback-count totals match this
# file to the cent): SUM(disputes.recovered_amount), SUM(chargebacks.amount).
# Distributor recoveries and chargeback dollars were not available offline;
# they fall into the bridge's unseparated residual.
RETAILER_RECOVERIES_3YR = 158982.75

# Recorded dispute hours, all channels, FY2024-2026: SUM(dispute_labor_hours)
# over retailer and distributor deductions with a dispute, from the earlier
# pull embedded in channel-profitability-analysis before definition R
# (the hours field of DISPUTE_DATA on origin/main, 6,565 disputes, about 1.8 h each). The
# 2026-06-30 copy holds retailer hours only (9,798.87 h on 5,247 disputes), so
# the all-channel figure comes from that earlier pull. Owner ruling 2026-12-05:
# keep the 1.5 h assumption; the note says labour is likely understated.
RECORDED_DISPUTE_HOURS_3YR = 12094.78
DATA_COPY_DATE = "2026-06-30"
RETAILER_CHARGEBACK_DOLLARS_3YR = 446200.06

CHANNEL_IDS = {
    "UNFI": "unfi", "DPI Northwest": "dpi_northwest", "KeHE": "kehe",
    "DTC": "DTC",
    "Sprouts": "sprouts", "Whole Foods": "whole_foods",
    "Regional Group": "regional_group",
    "Kroger": "kroger", "Walmart": "walmart", "Costco": "costco",
}

CHANNEL_TYPES = {
    "UNFI": "distributor", "DPI Northwest": "distributor", "KeHE": "distributor",
    "DTC": "DTC",
    "Sprouts": "retailer", "Whole Foods": "retailer",
    "Regional Group": "retailer",
    "Kroger": "retailer", "Walmart": "retailer", "Costco": "retailer",
}

CHANNEL_ORDER = [
    "UNFI", "DPI Northwest", "KeHE", "DTC",
    "Sprouts", "Whole Foods", "Regional Group",
    "Kroger", "Walmart", "Costco",
]

TRADE_TYPES = ["promo_billback", "pricing_error", "short_ship", "slotting"]
# The platform's types since 2026-12-23 sit beside the old names, which the
# constants above still carry until the next refresh.
LOGISTICS_FINE_TYPES = ["late_delivery", "late_otif"]
QUALITY_FINE_TYPES = ["label_fine", "spoilage", "damaged", "pallet_fine",
                      "label_pallet_asn", "spoilage_shortdated", "damaged_unsaleables",
                      "receiving_miscount", "overage", "post_audit", "other"]
COMPLIANCE_TYPES = QUALITY_FINE_TYPES + LOGISTICS_FINE_TYPES

DTC_CHANNEL_COST_TYPES = ["shipping_fulfillment", "platform_payment_fees"]
DTC_RETURNS_TYPES = ["returns_refunds", "chargebacks_dtc"]

TYPE_LABELS = {
    "promo_billback": "Promo Billback", "pricing_error": "Pricing Error",
    "short_ship": "Short Ship", "slotting": "Slotting Fees",
    "label_fine": "Label Fines", "spoilage": "Spoilage",
    "damaged": "Damaged Goods", "pallet_fine": "Pallet Fines",
    "late_delivery": "Late Delivery",
    "late_otif": "Late Delivery", "damaged_unsaleables": "Damaged Goods",
    "spoilage_shortdated": "Spoilage & Short-Dated", "receiving_miscount": "Receiving Miscounts",
    "label_pallet_asn": "Label, Pallet & Ship-Notice Fines", "overage": "Overage",
    "post_audit": "Post-Audit Claims", "other": "Other Deductions",
    "shipping_fulfillment": "Shipping & Fulfillment",
    "platform_payment_fees": "Platform & Payment Fees",
    "returns_refunds": "Returns & Refunds",
    "chargebacks_dtc": "Chargebacks",
}

# === QUARTERLY DATA for trends (Q1 2024 through Q4 2026) ===
QUARTERLY_REVENUE = {
    "2023-01-01": {"UNFI": 736379.76, "DPI Northwest": 330475.20, "KeHE": 604097.76, "DTC": 38036.80, "Sprouts": 530768.88, "Whole Foods": 631216.32, "Regional Group": 380916.48, "Kroger": 702533.76, "Walmart": 757692.00, "Costco": 429390.72},
    "2023-04-01": {"UNFI": 773676.72, "DPI Northwest": 487539.36, "KeHE": 599063.52, "DTC": 47071.02, "Sprouts": 666715.92, "Whole Foods": 833267.28, "Regional Group": 465517.20, "Kroger": 777931.44, "Walmart": 735012.00, "Costco": 529706.88},
    "2023-07-01": {"UNFI": 818175.60, "DPI Northwest": 439206.24, "KeHE": 598666.08, "DTC": 47151.09, "Sprouts": 620046.00, "Whole Foods": 734188.80, "Regional Group": 474628.32, "Kroger": 794873.04, "Walmart": 874746.00, "Costco": 524102.40},
    "2023-10-01": {"UNFI": 1083226.56, "DPI Northwest": 595752.96, "KeHE": 997982.88, "DTC": 57395.82, "Sprouts": 804500.64, "Whole Foods": 1086188.16, "Regional Group": 659103.84, "Kroger": 1158130.32, "Walmart": 1158528.00, "Costco": 693365.76},
    "2024-01-01": {"UNFI": 764571.60, "DPI Northwest": 337571.52, "KeHE": 640286.88, "DTC": 41793.19, "Sprouts": 604277.52, "Whole Foods": 660021.84, "Regional Group": 405015.60, "Kroger": 732306.96, "Walmart": 736404.00, "Costco": 414120.96},
    "2024-04-01": {"UNFI": 713710.56, "DPI Northwest": 453092.64, "KeHE": 716297.28, "DTC": 47414.13, "Sprouts": 627695.28, "Whole Foods": 781570.32, "Regional Group": 466826.40, "Kroger": 859376.88, "Walmart": 834786.00, "Costco": 530876.16},
    "2024-07-01": {"UNFI": 783793.20, "DPI Northwest": 500992.80, "KeHE": 702199.20, "DTC": 43143.72, "Sprouts": 666017.28, "Whole Foods": 826634.64, "Regional Group": 497460.72, "Kroger": 841364.88, "Walmart": 877194.00, "Costco": 533577.60},
    "2024-10-01": {"UNFI": 843865.92, "DPI Northwest": 545946.72, "KeHE": 947960.64, "DTC": 59159.58, "Sprouts": 940725.36, "Whole Foods": 1103853.36, "Regional Group": 649236.00, "Kroger": 1117475.76, "Walmart": 1229928.00, "Costco": 752290.56},
    "2025-01-01": {"UNFI": 639274.56, "DPI Northwest": 300680.16, "KeHE": 619940.16, "DTC": 37686.36, "Sprouts": 576412.08, "Whole Foods": 627978.96, "Regional Group": 406133.28, "Kroger": 784469.52, "Walmart": 689790.00, "Costco": 497306.88},
    "2025-04-01": {"UNFI": 704353.68, "DPI Northwest": 434718.24, "KeHE": 703010.64, "DTC": 43862.04, "Sprouts": 713106.48, "Whole Foods": 765715.44, "Regional Group": 491775.36, "Kroger": 859692.96, "Walmart": 838830.00, "Costco": 501287.04},
    "2025-07-01": {"UNFI": 808690.32, "DPI Northwest": 410625.60, "KeHE": 744493.44, "DTC": 41697.18, "Sprouts": 666447.84, "Whole Foods": 751898.64, "Regional Group": 457241.76, "Kroger": 763318.80, "Walmart": 813822.00, "Costco": 470718.72},
    "2025-10-01": {"UNFI": 957223.44, "DPI Northwest": 579406.08, "KeHE": 953955.36, "DTC": 59426.50, "Sprouts": 825065.52, "Whole Foods": 1010808.96, "Regional Group": 711400.32, "Kroger": 1143063.60, "Walmart": 1220400.00, "Costco": 706959.36},
    "2026-01-01": {"UNFI": 18645.60, "DPI Northwest": 12608.64, "KeHE": 36371.28, "DTC": 2287.90, "Sprouts": 17965.92, "Whole Foods": 19020.96, "Regional Group": 15330.00, "Kroger": 23084.88, "Walmart": 22518.00, "Costco": 25107.84},
}

# Quarterly deductions, all types (fines included), by deduction_date quarter.
# Retailers and distributors: fct_retailer_deductions / fct_distributor_deductions,
# the 2026-06-30 pull (where-the-money-comes-from snapshot); each channel sums to
# its DEDUCTIONS total above. The earlier constants came from an older pull and
# ran ~20% high. DTC: shipping, platform fees, refunds, chargebacks (unchanged).
QUARTERLY_DEDUCTIONS = {
    "2023-01-01": {"UNFI": 4674.07, "DPI Northwest": 1501.72, "KeHE": 2956.16, "DTC": 10597.70, "Sprouts": 6172.49, "Whole Foods": 6307.32, "Regional Group": 3332.48, "Kroger": 7377.72, "Walmart": 9258.93, "Costco": 6412.62},
    "2023-04-01": {"UNFI": 8112.15, "DPI Northwest": 3011.84, "KeHE": 5158.29, "DTC": 13201.96, "Sprouts": 15684.71, "Whole Foods": 14912.44, "Regional Group": 9941.11, "Kroger": 14685.91, "Walmart": 18333.29, "Costco": 11136.36},
    "2023-07-01": {"UNFI": 9813.07, "DPI Northwest": 4455.48, "KeHE": 7108.74, "DTC": 13633.83, "Sprouts": 12910.50, "Whole Foods": 19242.37, "Regional Group": 10338.98, "Kroger": 18167.01, "Walmart": 18233.33, "Costco": 10224.99},
    "2023-10-01": {"UNFI": 9964.35, "DPI Northwest": 5160.41, "KeHE": 9869.74, "DTC": 18135.62, "Sprouts": 17663.39, "Whole Foods": 19384.73, "Regional Group": 12213.32, "Kroger": 22693.44, "Walmart": 22363.41, "Costco": 15797.80},
    "2024-01-01": {"UNFI": 12443.87, "DPI Northwest": 3804.12, "KeHE": 7863.94, "DTC": 12478.75, "Sprouts": 16772.88, "Whole Foods": 21105.18, "Regional Group": 11011.83, "Kroger": 22256.97, "Walmart": 22492.70, "Costco": 10927.46},
    "2024-04-01": {"UNFI": 9163.25, "DPI Northwest": 3767.27, "KeHE": 6855.48, "DTC": 13578.96, "Sprouts": 14257.80, "Whole Foods": 16163.14, "Regional Group": 8692.23, "Kroger": 18637.64, "Walmart": 20362.81, "Costco": 11042.73},
    "2024-07-01": {"UNFI": 8442.04, "DPI Northwest": 3034.21, "KeHE": 6714.66, "DTC": 12320.15, "Sprouts": 16282.15, "Whole Foods": 19614.66, "Regional Group": 10147.50, "Kroger": 17664.59, "Walmart": 18623.80, "Costco": 13084.00},
    "2024-10-01": {"UNFI": 6000.61, "DPI Northwest": 7485.41, "KeHE": 7953.98, "DTC": 18890.78, "Sprouts": 17741.45, "Whole Foods": 20981.92, "Regional Group": 12139.96, "Kroger": 19575.09, "Walmart": 24868.54, "Costco": 12398.46},
    "2025-01-01": {"UNFI": 6231.51, "DPI Northwest": 2949.24, "KeHE": 9176.57, "DTC": 11263.85, "Sprouts": 17245.77, "Whole Foods": 16569.67, "Regional Group": 13659.24, "Kroger": 23267.25, "Walmart": 22123.62, "Costco": 14104.20},
    "2025-04-01": {"UNFI": 6702.67, "DPI Northwest": 3257.38, "KeHE": 6594.96, "DTC": 12889.56, "Sprouts": 14939.25, "Whole Foods": 16948.83, "Regional Group": 8751.64, "Kroger": 17757.60, "Walmart": 18462.72, "Costco": 11112.00},
    "2025-07-01": {"UNFI": 6933.29, "DPI Northwest": 2881.68, "KeHE": 6529.48, "DTC": 12123.76, "Sprouts": 14673.58, "Whole Foods": 19200.20, "Regional Group": 10327.58, "Kroger": 19794.62, "Walmart": 17743.01, "Costco": 13042.06},
    "2025-10-01": {"UNFI": 10484.15, "DPI Northwest": 3847.17, "KeHE": 5963.19, "DTC": 18808.01, "Sprouts": 16991.25, "Whole Foods": 19445.46, "Regional Group": 12286.72, "Kroger": 20503.72, "Walmart": 24808.31, "Costco": 13075.09},
    "2026-01-01": {"UNFI": 281.76, "DPI Northwest": 165.07, "KeHE": 819.65, "DTC": 582.63, "Sprouts": 297.22, "Whole Foods": 864.01, "Regional Group": 320.77, "Kroger": 110.85, "Walmart": 488.52, "Costco": 133.02},
}


# Quarterly promo spend by retailer: fct_promotions, assigned to the quarter of
# start_week (promotions run at most 27 days, so a few straddle a quarter end).
# Retailer replica, 2026-06-30 pull; sums to PROMO_COSTS. Promotions end Oct 2024.
QUARTERLY_PROMO = {
    "2023-01-01": {"Walmart": 14690.45, "Sprouts": 13782.15, "Kroger": 2127.59, "Whole Foods": 1547.73, "Costco": 12992.71, "Regional Group": 2158.27},
    "2023-04-01": {"Walmart": 9707.98, "Kroger": 16775.68, "Costco": 8390.07, "Sprouts": 6821.53, "Regional Group": 1119.01, "Whole Foods": 9570.67},
    "2023-07-01": {"Kroger": 2763.06, "Costco": 3719.02, "Sprouts": 8385.95, "Whole Foods": 7218.71, "Walmart": 9205.49, "Regional Group": 3551.42},
    "2023-10-01": {"Whole Foods": 8531.57, "Walmart": 8766.00, "Costco": 17663.15, "Sprouts": 10505.10, "Kroger": 10079.71, "Regional Group": 4439.92},
    "2024-01-01": {"Regional Group": 9130.42, "Walmart": 2122.64, "Sprouts": 9756.65, "Costco": 8282.88, "Whole Foods": 3565.55},
    "2024-04-01": {"Walmart": 18530.12, "Whole Foods": 10701.71, "Costco": 12993.86, "Sprouts": 5354.12, "Regional Group": 2034.24, "Kroger": 302.10},
    "2024-07-01": {"Sprouts": 12103.69, "Regional Group": 7848.57, "Kroger": 5902.68, "Walmart": 12485.27, "Costco": 3534.48, "Whole Foods": 5509.79},
    "2024-10-01": {"Walmart": 4219.17},
}

# Quarterly chargeback counts by retailer (fct_chargebacks.month), retailer
# replica 2026-06-30; sums to CHARGEBACKS. Distributor and DTC chargebacks have
# no quarterly source offline, so their labour is spread by revenue share.
QUARTERLY_CHARGEBACKS = {
    "2023-01-01": {"Walmart": 63, "Sprouts": 22, "Regional Group": 7, "Whole Foods": 16, "Kroger": 36, "Costco": 8},
    "2023-04-01": {"Walmart": 70, "Costco": 26, "Whole Foods": 30, "Regional Group": 13, "Sprouts": 24, "Kroger": 47},
    "2023-07-01": {"Walmart": 81, "Costco": 16, "Whole Foods": 24, "Sprouts": 22, "Kroger": 47, "Regional Group": 7},
    "2023-10-01": {"Walmart": 107, "Costco": 35, "Sprouts": 34, "Kroger": 98, "Regional Group": 15, "Whole Foods": 58},
    "2024-01-01": {"Walmart": 77, "Costco": 16, "Whole Foods": 20, "Sprouts": 24, "Kroger": 42, "Regional Group": 11},
    "2024-04-01": {"Walmart": 70, "Costco": 15, "Kroger": 57, "Regional Group": 11, "Whole Foods": 17, "Sprouts": 23},
    "2024-07-01": {"Walmart": 88, "Costco": 17, "Kroger": 56, "Whole Foods": 32, "Sprouts": 26, "Regional Group": 9},
    "2024-10-01": {"Walmart": 126, "Costco": 32, "Whole Foods": 63, "Sprouts": 45, "Kroger": 92, "Regional Group": 18},
    "2025-01-01": {"Walmart": 69, "Costco": 16, "Sprouts": 27, "Kroger": 57, "Regional Group": 8, "Whole Foods": 21},
    "2025-04-01": {"Costco": 23, "Whole Foods": 33, "Kroger": 40, "Regional Group": 6, "Walmart": 62, "Sprouts": 20},
    "2025-07-01": {"Walmart": 86, "Costco": 17, "Whole Foods": 24, "Sprouts": 31, "Kroger": 53, "Regional Group": 8},
    "2025-10-01": {"Walmart": 136, "Costco": 27, "Whole Foods": 53, "Kroger": 79, "Sprouts": 32, "Regional Group": 21},
    "2026-01-01": {"Walmart": 12, "Costco": 4, "Whole Foods": 1, "Sprouts": 2, "Kroger": 7, "Regional Group": 5},
}

QUARTER_LABELS = {
    "2023-01-01": "Q1 2023", "2023-04-01": "Q2 2023",
    "2023-07-01": "Q3 2023", "2023-10-01": "Q4 2023",
    "2024-01-01": "Q1 2024", "2024-04-01": "Q2 2024",
    "2024-07-01": "Q3 2024", "2024-10-01": "Q4 2024",
    "2025-01-01": "Q1 2025", "2025-04-01": "Q2 2025",
    "2025-07-01": "Q3 2025", "2025-10-01": "Q4 2025",
    "2026-01-01": "Q1 2026",
}


def _pg_connect():
    if not _HAS_PG:
        return None
    dsn = os.environ.get("DATABASE_URL")
    if not dsn:  # no login is guessed: the snapshot is used
        if os.environ.get("POSTGRES_PASSWORD"):
            _warn_fallback("connect", RuntimeError("DATABASE_URL is not set"))
        return None
    prod_guard.check(dsn)  # refuses a fly tunnel to production
    try:
        return psycopg2.connect(dsn)
    except Exception as e:
        _warn_fallback("connect", e)
        return None


def _secrets_in_env():
    """Credential strings that must never reach stderr."""
    found = []
    dsn = os.environ.get("DATABASE_URL")
    if dsn:
        found.append(dsn)
        try:
            pw = urlsplit(dsn).password
        except ValueError:
            pw = None
        if pw:
            found += [pw, unquote(pw)]
    for var in ("POSTGRES_PASSWORD", "PGPASSWORD"):
        if os.environ.get(var):
            found.append(os.environ[var])
    # Longest first, so a DSN is masked whole before its password part.
    return sorted({s for s in found if s}, key=len, reverse=True)


def _describe(err):
    """The error's class and first line. libpq parse errors can quote part of the
    DSN, so any credential from the environment is masked."""
    msg = str(err).strip()
    first_line = msg.splitlines()[0] if msg else ""
    for secret in _secrets_in_env():
        first_line = first_line.replace(secret, "***")
    return f"{type(err).__name__}: {first_line}" if first_line else type(err).__name__


def _warn_fallback(stage, err):
    """Say why the live read failed."""
    print(f"Postgres {stage} failed ({_describe(err)}); falling back to the snapshot.",
          file=sys.stderr)


def fetch_live_channel_data():
    """Fetch per-channel economics (channel_economics.read) and chargeback counts from Postgres."""
    conn = _pg_connect()
    if conn is None:
        return None, None
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            def query(sql):
                cur.execute(sql)
                return [{k: None if v is None else str(v) for k, v in r.items()} for r in cur.fetchall()]

            econ = channel_economics.read(query)
            # Chargeback counts, the base for the dispute-labour assumption
            cur.execute("""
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
                ) combined
            """)
            chargebacks = {r["channel"]: int(r["chargebacks"]) for r in cur.fetchall()}
        return econ, {"chargebacks": chargebacks}
    except Exception as e:
        _warn_fallback("query", e)
        return None, None
    finally:
        conn.close()


def compute_channel_data():
    """Compute all derived values for each channel (annual averages)."""
    channels = []
    for name in CHANNEL_ORDER:
        revenue = round(FISCAL_REVENUE[name] / YEARS, 2)
        cogs = round(revenue * COGS_RATIOS[name], 2)
        gross_margin = round(revenue - cogs, 2)

        deductions = DEDUCTIONS.get(name, {})
        if CHANNEL_TYPES[name] == "DTC":
            trade_ded = round(sum(deductions.get(t, (0, 0))[0] for t in DTC_CHANNEL_COST_TYPES) / YEARS, 2)
            quality_fines = round(sum(deductions.get(t, (0, 0))[0] for t in DTC_RETURNS_TYPES) / YEARS, 2)
            logistics_fines = 0
        else:
            trade_ded = round(sum(deductions.get(t, (0, 0))[0] for t in TRADE_TYPES) / YEARS, 2)
            quality_fines = round(sum(deductions.get(t, (0, 0))[0] for t in QUALITY_FINE_TYPES) / YEARS, 2)
            logistics_fines = round(sum(deductions.get(t, (0, 0))[0] for t in LOGISTICS_FINE_TYPES) / YEARS, 2)
        total_deductions = round(trade_ded + quality_fines + logistics_fines, 2)

        promo = round(PROMO_COSTS.get(name, 0) / YEARS, 2)
        allowance = round(TRADE_ALLOWANCE.get(name, 0) / YEARS, 2)
        dispute = DISPUTE_DATA.get(name, {"disputes": 0, "events": 0})
        disputes_annual = round(dispute["disputes"] / YEARS)
        events_annual = round(dispute["events"] / YEARS)
        chargebacks_3yr = CHARGEBACKS.get(name, 0)
        # Assumed dispute labour (see LABOUR_HOURS_PER_CHARGEBACK note above)
        overhead = round(chargebacks_3yr * LABOUR_HOURS_PER_CHARGEBACK * OVERHEAD_RATE / YEARS, 2)

        layer_1 = gross_margin
        layer_2 = round(layer_1 - allowance - trade_ded - promo, 2)
        layer_3 = round(layer_2 - quality_fines - logistics_fines, 2)
        layer_4 = round(layer_3 - overhead, 2)

        channels.append({
            "channel_id": CHANNEL_IDS[name],
            "channel_name": name,
            "channel_type": CHANNEL_TYPES[name],
            "gross_revenue": revenue,
            "total_cogs": cogs,
            "gross_margin": gross_margin,
            "trade_deductions": round(trade_ded, 2),
            "quality_fines": round(quality_fines, 2),
            "logistics_fines": round(logistics_fines, 2),
            "total_deductions": round(total_deductions, 2),
            "promo_costs": promo,
            "trade_allowance": allowance,
            "operational_overhead": overhead,
            "disputes_filed": disputes_annual,
            "total_deduction_events": events_annual,
            "chargebacks": round(chargebacks_3yr / YEARS),
            "layer_1": layer_1,
            "layer_2": layer_2,
            "layer_3": layer_3,
            "layer_4": layer_4,
        })
    return channels


def generate_channels(channel_data):
    return [
        {
            "channel_id": ch["channel_id"],
            "channel_name": ch["channel_name"],
            "channel_type": ch["channel_type"],
            "gross_revenue": ch["gross_revenue"],
            "total_cogs": ch["total_cogs"],
            "total_deductions": ch["total_deductions"],
            "disputes_filed": ch["disputes_filed"],
            "total_deduction_events": ch["total_deduction_events"],
            "chargebacks": ch["chargebacks"],
        }
        for ch in channel_data
    ]


def generate_layers(channel_data):
    layers = []

    layers.append({
        "id": 0, "label": "Revenue", "subtitle": "What the CFO sees",
        "channels": [
            {"channel_name": ch["channel_name"], "channel_type": ch["channel_type"],
             "value": ch["gross_revenue"], "breakdown": []}
            for ch in channel_data
        ]
    })

    layers.append({
        "id": 1, "label": "Gross Margin", "subtitle": "After cost of goods sold",
        "channels": [
            {"channel_name": ch["channel_name"], "channel_type": ch["channel_type"],
             "value": ch["layer_1"], "previous_value": ch["gross_revenue"],
             "breakdown": [{"label": "Cost of Goods Sold", "amount": ch["total_cogs"]}]}
            for ch in channel_data
        ]
    })

    # Layer 2: After Trade Deductions (DTC: channel operating costs)
    layer2_channels = []
    for ch in channel_data:
        name = ch["channel_name"]
        breakdown = []
        types_l2 = DTC_CHANNEL_COST_TYPES if CHANNEL_TYPES[name] == "DTC" else TRADE_TYPES
        if name in DEDUCTIONS:
            for dtype in types_l2:
                amount, count = DEDUCTIONS[name].get(dtype, (0, 0))
                if amount > 0:
                    breakdown.append({"label": TYPE_LABELS[dtype], "type": dtype,
                                      "amount": round(amount / YEARS, 2),
                                      "count": round(count / YEARS)})
            breakdown.sort(key=lambda x: x["amount"], reverse=True)
        if ch["promo_costs"] > 0:
            breakdown.append({"label": "Promotional Costs", "amount": ch["promo_costs"]})
        if ch["trade_allowance"] > 0:
            breakdown.insert(0, {"label": "Trade allowance", "amount": ch["trade_allowance"]})
        layer2_channels.append({
            "channel_name": name, "channel_type": ch["channel_type"],
            "value": ch["layer_2"], "previous_value": ch["layer_1"],
            # the part of this step that is the allowance, so the page can show it as its own
            **({"trade_allowance": ch["trade_allowance"]} if TRADE_ALLOWANCE else {}),
            "breakdown": breakdown
        })
    layers.append({
        "id": 2, "label": "After Trade Deductions",
        "subtitle": ("Trade allowance, then short" if TRADE_ALLOWANCE else "Short") + " ships, promo billbacks, slotting fees",
        "channels": layer2_channels
    })

    # Layer 3: After Deductions and Fines (DTC: returns & chargebacks)
    layer3_channels = []
    for ch in channel_data:
        name = ch["channel_name"]
        breakdown = []
        types_l3 = DTC_RETURNS_TYPES if CHANNEL_TYPES[name] == "DTC" else COMPLIANCE_TYPES
        if name in DEDUCTIONS:
            for dtype in types_l3:
                amount, count = DEDUCTIONS[name].get(dtype, (0, 0))
                if amount > 0:
                    breakdown.append({"label": TYPE_LABELS[dtype], "type": dtype,
                                      "amount": round(amount / YEARS, 2),
                                      "count": round(count / YEARS)})
            breakdown.sort(key=lambda x: x["amount"], reverse=True)
        layer3_channels.append({
            "channel_name": name, "channel_type": ch["channel_type"],
            "value": ch["layer_3"], "previous_value": ch["layer_2"],
            "breakdown": breakdown
        })
    layers.append({
        "id": 3, "label": "After Deductions and Fines",
        "subtitle": "Damage, labels, late loads, counts and audit claims",
        "channels": layer3_channels
    })

    layers.append({
        "id": 4, "label": "Net Contribution",
        "subtitle": "What the channel actually earns",
        "channels": [
            {"channel_name": ch["channel_name"], "channel_type": ch["channel_type"],
             "value": ch["layer_4"], "previous_value": ch["layer_3"],
             "breakdown": [{"label": LABOUR_LABEL, "amount": ch["operational_overhead"]}]
             if ch["operational_overhead"] > 0 else []}
            for ch in channel_data
        ]
    })

    return layers


def generate_trends():
    """Generate quarterly trends using mart COGS ratios applied to quarterly revenue."""
    # Structural ratio: what fraction of total deductions are compliance fines (vs trade)
    fine_ratios = {}
    for name in CHANNEL_ORDER:
        deds = DEDUCTIONS.get(name, {})
        if CHANNEL_TYPES[name] == "DTC":
            fines_total = sum(deds.get(t, (0, 0))[0] for t in DTC_RETURNS_TYPES)
            trade_total = sum(deds.get(t, (0, 0))[0] for t in DTC_CHANNEL_COST_TYPES)
        else:
            fines_total = sum(deds.get(t, (0, 0))[0] for t in COMPLIANCE_TYPES)
            trade_total = sum(deds.get(t, (0, 0))[0] for t in TRADE_TYPES)
        total = trade_total + fines_total
        fine_ratios[name] = fines_total / total if total > 0 else 0

    trends = []
    for quarter_key in sorted(QUARTERLY_REVENUE.keys()):
        quarter_label = QUARTER_LABELS[quarter_key]
        quarter_data = []

        for name in CHANNEL_ORDER:
            revenue = QUARTERLY_REVENUE[quarter_key].get(name, 0)
            deductions = QUARTERLY_DEDUCTIONS.get(quarter_key, {}).get(name, 0)
            cogs = round(revenue * COGS_RATIOS[name], 2)
            allowance = round(QUARTERLY_ALLOWANCE.get(quarter_key, {}).get(name, 0), 2)
            contribution = round(revenue - cogs - allowance - deductions, 2)
            margin_pct = round((contribution / revenue) * 100, 1) if revenue > 0 else 0

            fines = round(deductions * fine_ratios[name], 2)

            annual_revenue = FISCAL_REVENUE[name] / YEARS
            rev_share = revenue / annual_revenue if annual_revenue > 0 else 0
            dispute = DISPUTE_DATA.get(name, {"disputes": 0, "events": 0})
            if CHANNEL_TYPES[name] == "retailer":
                chargebacks_q = QUARTERLY_CHARGEBACKS.get(quarter_key, {}).get(name, 0)
            else:
                chargebacks_q = (CHARGEBACKS.get(name, 0) / YEARS) * rev_share
            # Assumed dispute labour (1.5 h x $35 per chargeback)
            overhead = round(chargebacks_q * LABOUR_HOURS_PER_CHARGEBACK * OVERHEAD_RATE, 2)
            promo = QUARTERLY_PROMO.get(quarter_key, {}).get(name, 0.0)
            disputes_filed = round((dispute["disputes"] / YEARS) * rev_share)

            quarter_data.append({
                "channel_name": name,
                "channel_type": CHANNEL_TYPES[name],
                "revenue": round(revenue, 2),
                "cogs": cogs,
                # deductions = ALL types, fines included; fines is the part of
                # deductions that is compliance fines. Count fines once.
                "deductions": round(deductions, 2),
                "fines": fines,
                **({"trade_allowance": allowance} if TRADE_ALLOWANCE else {}),  # already off contribution and margin_pct
                "promo": round(promo, 2),
                "chargebacks": round(chargebacks_q, 2),
                "overhead": overhead,
                "disputes_filed": disputes_filed,
                "contribution": contribution,
                "margin_pct": margin_pct,
            })

        trends.append({"quarter": quarter_label, "channels": quarter_data})

    return trends


def generate_method(channel_data):
    """Totals for the method note: margin before/after the labour assumption,
    and a bridge from this tool's total contribution to the canon's
    margin.contribution_commercial_pct. Annual averages, like the rest of the
    tool. Every line is computed here; the note renders them, it states none."""
    canon_path = Path(__file__).parent.parent / "reference" / "canonical_values.json"
    canon = json.loads(canon_path.read_text(encoding="utf-8"))
    canon_pct = canon["margin"]["contribution_commercial_pct"]["all_time"]

    revenue = round(sum(ch["gross_revenue"] for ch in channel_data), 2)
    contribution = round(sum(ch["layer_4"] for ch in channel_data), 2)
    labour = round(sum(ch["operational_overhead"] for ch in channel_data), 2)
    before_labour = round(contribution + labour, 2)
    recoveries = round(RETAILER_RECOVERIES_3YR / YEARS, 2)
    chargeback_dollars = round(RETAILER_CHARGEBACK_DOLLARS_3YR / YEARS, 2)
    canon_dollars = round(revenue * canon_pct / 100, 2)
    residual = round(canon_dollars - (before_labour + recoveries - chargeback_dollars), 2)

    def pts(x):
        return round(x / revenue * 100, 2)

    bridge = [
        {"label": "This tool: total contribution (definition R)", "amount": contribution, "pts": pts(contribution)},
        {"label": "Add back dispute labour (an assumption here; the canon counts no labour)", "amount": labour, "pts": pts(labour)},
        {"label": "Add retailer dispute recoveries (the canon nets recoveries; R uses deductions before recoveries)", "amount": recoveries, "pts": pts(recoveries)},
        {"label": "Subtract retailer chargeback dollars (the canon subtracts them; R charges only the labour on them)", "amount": -chargeback_dollars, "pts": -pts(chargeback_dollars)},
        # Residual points close the column exactly, so the lines sum to the canon
        {"label": "Not separated: distributor recoveries and chargebacks, COGS basis, rounding of the canon figure", "amount": residual,
         "pts": round(canon_pct - (pts(contribution) + pts(labour) + pts(recoveries) - pts(chargeback_dollars)), 2)},
        {"label": "Canon: contribution_commercial_pct", "amount": canon_dollars, "pts": canon_pct},
    ]
    basis = {}
    if TRADE_ALLOWANCE:
        bridge = channel_economics.bridge(contribution, labour, PLATFORM, YEARS)
        canon_pct = bridge[-1]["pts"]
        allowance = round(sum(ch["trade_allowance"] for ch in channel_data), 2)
        basis = {
            "trade_allowance": allowance,
            "margin_before_allowance_pct": pts(contribution + allowance),
            "promo_in_data": bool(PROMO_COSTS),
            "canon_before_allowance_pct": round(PLATFORM["before_allowance"] / PLATFORM["revenue"] * 100, 2),
        }
    return {
        **basis,
        "revenue": revenue,
        "contribution": contribution,
        "margin_pct": pts(contribution),
        "labour": labour,
        "margin_before_labour_pct": pts(before_labour),
        "labour_hours_per_chargeback": LABOUR_HOURS_PER_CHARGEBACK,
        "labour_rate": OVERHEAD_RATE,
        "recorded_dispute_hours_3yr": PLATFORM.get("recorded_hours", RECORDED_DISPUTE_HOURS_3YR),
        "assumed_dispute_hours_3yr": round(sum(CHARGEBACKS.values()) * LABOUR_HOURS_PER_CHARGEBACK, 2),
        "data_copy_date": DATA_COPY_DATE,
        "deductions_basis": "before recoveries",
        "canon_pct": canon_pct,
        "bridge": bridge,
    }


def main():
    out_dir = Path(__file__).parent.parent / "src" / "data"
    out_dir.mkdir(parents=True, exist_ok=True)

    live_rev, live_extra = fetch_live_channel_data()
    if live_rev:
        matched = 0
        PLATFORM.update(live_rev["platform"])
        if live_rev["promo"] is None:
            PROMO_COSTS.clear()
            QUARTERLY_PROMO.clear()
        for name in CHANNEL_ORDER:
            if name in live_rev["channels"]:
                figures = live_rev["channels"][name]
                FISCAL_REVENUE[name] = figures["revenue"]
                COGS_RATIOS[name] = figures["cogs"] / figures["revenue"]
                TRADE_ALLOWANCE[name] = figures["trade"]
                matched += 1
            if name in live_extra["chargebacks"]:
                CHARGEBACKS[name] = live_extra["chargebacks"][name]
            if CHANNEL_TYPES[name] == "retailer" and live_rev["promo"] is not None:
                PROMO_COSTS[name] = live_rev["promo"].get(name, 0.0)
        print(f"Revenue, promo, chargebacks: live from Postgres ({matched}/{len(CHANNEL_ORDER)} channels matched)")
    else:
        print("Revenue: using hardcoded snapshot (Postgres unavailable)")

    channel_data = compute_channel_data()

    channels = generate_channels(channel_data)
    with open(out_dir / "channels.json", "w") as f:
        json.dump(channels, f, indent=2)
    print(f"channels.json: {len(channels)} channels")

    layers = generate_layers(channel_data)
    with open(out_dir / "layers.json", "w") as f:
        json.dump(layers, f, indent=2)
    print(f"layers.json: {len(layers)} layers")

    trends = generate_trends()
    with open(out_dir / "trends.json", "w") as f:
        json.dump(trends, f, indent=2)
    print(f"trends.json: {len(trends)} quarters")

    method = generate_method(channel_data)
    with open(out_dir / "method.json", "w") as f:
        json.dump(method, f, indent=2)
    print(f"method.json: bridge to canon {method['canon_pct']}%")

    total_revenue = sum(ch["gross_revenue"] for ch in channel_data)
    total_contribution = sum(ch["layer_4"] for ch in channel_data)
    source = "live Postgres" if live_rev else "hardcoded snapshot"
    print(f"\nChannel profitability — annual averages, FY2024–FY2026 ({source}):")
    print(f"  Total revenue/yr: ${total_revenue:,.2f}")
    print(f"  Total contribution/yr: ${total_contribution:,.2f}")
    print(f"  Overall margin: {(total_contribution/total_revenue)*100:.1f}%")

    for ch in channel_data:
        margin = (ch["layer_4"] / ch["gross_revenue"]) * 100
        print(f"  {ch['channel_name']:20s}: ${ch['gross_revenue']:>12,.2f} -> ${ch['layer_4']:>10,.2f} ({margin:.1f}%)")


if __name__ == "__main__":
    main()
