"""Each channel's revenue, cost of goods, trade allowance and promotion cost, as the platform's own margin table counts them.

The same file sits in channel-profitability-analysis and where-the-money-comes-from, so the two tools cannot drift apart.
Revenue is what shipped and was invoiced, cost of goods is the standard cost of those same units, and trade is the allowance
each order accrued: the basis of public_marts.mart_channel_contribution (owner, 2027-01-01: the margin counts the trade
allowance, and every page shows the figure before it beside it). `query` runs SQL and returns dicts of text, "" for NULL.
"""
from __future__ import annotations

# One row per invoiced line, and one per order for what it accrued in trade. DTC accrues none.
_LINES = """
    SELECT COALESCE(r.retailer_name, d.distributor_name) AS channel, i.po_date AS day, i.units_invoiced AS units,
           i.invoiced_value AS revenue, i.units_invoiced * c.cogs_per_unit AS cogs, 0 AS trade
    FROM public_intermediate.int_invoiced_lines i
    LEFT JOIN public_staging.stg_sku_costs c ON c.sku = i.sku
    LEFT JOIN public_marts.dim_retailers r ON i.channel_type = 'retailer' AND r.retailer_id = i.partner_id
    LEFT JOIN public_marts.dim_distributors d ON i.channel_type = 'distributor' AND d.distributor_id = i.partner_id
    WHERE i.channel_type IN ('retailer', 'distributor')
    UNION ALL
    SELECT r.retailer_name, o.po_date, 0, 0, 0, o.trade_allowance
    FROM public_staging.stg_retailer_orders o JOIN public_marts.dim_retailers r ON r.retailer_id = o.retailer_id
    UNION ALL
    SELECT d.distributor_name, o.po_date, 0, 0, 0, o.trade_allowance
    FROM public_staging.stg_distributor_orders o JOIN public_marts.dim_distributors d ON d.distributor_id = o.distributor_id
    UNION ALL
    SELECT 'DTC', created_at::date, total_units, gross_revenue, total_cogs, 0 FROM public_marts.fct_dtc_orders
"""
CHANNELS = f"""
SELECT channel, SUM(units) AS units, ROUND(SUM(revenue)::numeric, 2) AS revenue, ROUND(SUM(cogs)::numeric, 2) AS cogs,
       ROUND(SUM(trade)::numeric, 2) AS trade, COUNT(*) FILTER (WHERE cogs IS NULL) AS lines_with_no_cost
FROM ({_LINES}) x GROUP BY channel ORDER BY channel;
"""
QUARTERS = f"""
SELECT DATE_TRUNC('quarter', day)::date AS q, channel, ROUND(SUM(revenue)::numeric, 2) AS revenue,
       ROUND(SUM(cogs)::numeric, 2) AS cogs, ROUND(SUM(trade)::numeric, 2) AS trade
FROM ({_LINES}) x GROUP BY 1, 2 ORDER BY 1, 2;
"""
DTC_COSTS = """
SELECT DATE_TRUNC('quarter', created_at)::date AS q, COUNT(*) AS orders, ROUND(SUM(fulfillment_cost)::numeric, 2) AS shipping,
       ROUND(SUM(COALESCE(processing_fee, 0) + COALESCE(platform_fee, 0))::numeric, 2) AS fees,
       COALESCE(SUM(refund_count), 0) AS refunds, ROUND(COALESCE(SUM(total_refund_amount), 0)::numeric, 2) AS refunded,
       COALESCE(SUM(chargeback_count), 0) AS chargebacks, ROUND(COALESCE(SUM(total_chargeback_amount), 0)::numeric, 2) AS charged_back
FROM public_marts.fct_dtc_orders GROUP BY 1 ORDER BY 1;
"""
PROMOTIONS = """
SELECT DATE_TRUNC('quarter', start_week)::date AS q, retailer AS channel, ROUND(SUM(promo_cost)::numeric, 2) AS cost
FROM public_marts.fct_promotions GROUP BY 1, 2 ORDER BY 1, 2;
"""
PLATFORM = """
SELECT channel, gross_revenue, total_recovered, total_chargebacks, contribution_margin, contribution_before_allowance
FROM public_marts.mart_channel_contribution ORDER BY channel;
"""
DISPUTE_HOURS = """
SELECT ROUND(SUM(hours)::numeric, 2) AS hours FROM (
    SELECT dispute_labor_hours AS hours FROM public_marts.fct_retailer_deductions WHERE dispute_id IS NOT NULL
    UNION ALL
    SELECT dispute_labor_hours FROM public_marts.fct_distributor_deductions WHERE dispute_id IS NOT NULL) h;
"""
DTC_TYPES = (("shipping_fulfillment", "shipping", "orders"), ("platform_payment_fees", "fees", "orders"),
             ("returns_refunds", "refunded", "refunds"), ("chargebacks_dtc", "charged_back", "chargebacks"))


def read(query) -> dict:
    """{channels, quarters, dtc, dtc_quarters, promo, promo_quarters, platform}. promo is None when no promotion in the data
    has a cost: its cost is not in the data, which is not the same as $0."""
    rows = query(CHANNELS)
    uncosted = [r["channel"] for r in rows if int(r["lines_with_no_cost"])]
    if uncosted:
        raise ValueError(f"sold sizes with no standard cost, so no margin can be worked out: {uncosted}")
    channels = {r["channel"]: {k: float(r[k]) for k in ("units", "revenue", "cogs", "trade")} for r in rows}
    quarters: dict = {}
    for r in query(QUARTERS):
        quarters.setdefault(r["q"], {})[r["channel"]] = {k: float(r[k] or 0) for k in ("revenue", "cogs", "trade")}
    dtc_rows = query(DTC_COSTS)
    dtc = {kind: (round(sum(float(r[amount]) for r in dtc_rows), 2), sum(int(r[count]) for r in dtc_rows))
           for kind, amount, count in DTC_TYPES}
    dtc_quarters = {r["q"]: round(sum(float(r[amount]) for _, amount, _ in DTC_TYPES), 2) for r in dtc_rows}
    promo, promo_quarters = {}, {}
    for r in query(PROMOTIONS):
        if r["cost"]:
            promo[r["channel"]] = round(promo.get(r["channel"], 0) + float(r["cost"]), 2)
            promo_quarters.setdefault(r["q"], {})[r["channel"]] = float(r["cost"])
    rows = {r["channel"]: {k: float(v or 0) for k, v in r.items() if k != "channel"} for r in query(PLATFORM)}
    wholesale = [rows[c] for c in ("Retailer", "Distributor")]
    revenue = sum(r["gross_revenue"] for r in rows.values())
    platform = {
        "revenue": round(revenue, 2),
        "contribution": round(sum(r["contribution_margin"] for r in rows.values()), 2),
        "before_allowance": round(sum(r["contribution_before_allowance"] for r in rows.values()), 2),
        "recoveries": round(sum(r["total_recovered"] for r in wholesale), 2),
        "chargeback_dollars": round(sum(r["total_chargebacks"] for r in wholesale), 2),
        "other_channels": round(sum(r["contribution_margin"] for c, r in rows.items() if c in ("Small account", "Amazon")), 2),
        "recorded_hours": float(query(DISPUTE_HOURS)[0]["hours"] or 0),
    }
    return {"channels": channels, "quarters": quarters, "dtc": dtc, "dtc_quarters": dtc_quarters,
            "promo": promo or None, "promo_quarters": promo_quarters, "platform": platform}


def bridge(contribution: float, labour: float, platform: dict, years: int = 1) -> list[dict]:
    """From this tool's total to the platform's company margin, each step in dollars and in points of the company's revenue.
    The last step before the total is what is left over, so the column always adds up and a gap shows at its full size."""
    revenue = platform["revenue"] / years

    def step(label, amount):
        return {"label": label, "amount": round(amount, 2), "pts": round(amount / revenue * 100, 2)}

    rows = [
        step("This tool: total contribution", contribution),
        step("Add back dispute labour (an assumption here; the company margin counts no labour)", labour),
        step("Add dispute recoveries (the company margin counts them; this tool uses deductions before recoveries)", platform["recoveries"] / years),
        step("Subtract chargeback dollars (the company margin takes them off; this tool charges only the labour on them)", -platform["chargeback_dollars"] / years),
        step("Add small accounts and Amazon, which this tool leaves out", platform["other_channels"] / years),
    ]
    total = step("Cinderhaven's company contribution margin, after the trade allowance", platform["contribution"] / years)
    rows.append({"label": "Not explained", "amount": round(total["amount"] - sum(r["amount"] for r in rows), 2),
                 "pts": round(total["pts"] - sum(r["pts"] for r in rows), 2)})
    return [*rows, total]
