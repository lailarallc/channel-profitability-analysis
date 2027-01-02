import { FONTS, CHART_COLORS } from './charts/chartUtils';
import method from '../data/method.json';
import { COUNTS_ALLOWANCE, PROMO_IN_DATA, type Basis } from '../lib/basis';

// Every figure here is computed by scripts/generate_json.py (generate_method);
// this component states none of its own. Fixed to the annual-average view,
// whatever the time filter shows above it.

const dollars = (v: number) => `${v < 0 ? '−' : ''}$${Math.abs(Math.round(v)).toLocaleString('en-US')}`;
const points = (v: number) => `${v < 0 ? '−' : ''}${Math.abs(v).toFixed(2)}`;

const text = { fontFamily: FONTS.sans, fontSize: '14px', lineHeight: 1.6, color: CHART_COLORS.ink, margin: '0 0 12px' };
const cell = { padding: '6px 12px', borderBottom: `1px solid ${CHART_COLORS.gridline}` };
const num = { ...cell, textAlign: 'right' as const, fontVariantNumeric: 'tabular-nums' as const, whiteSpace: 'nowrap' as const };

export default function MethodNote() {
  const rows = method.bridge;
  const { margin_before_allowance_pct: before, canon_before_allowance_pct: companyBefore } = method as Basis;
  const recorded = Math.round(method.recorded_dispute_hours_3yr);
  const assumed = Math.round(method.assumed_dispute_hours_3yr);
  return (
    <section style={{ marginTop: '64px', maxWidth: '820px' }} aria-labelledby="method-note">
      <h3 id="method-note" style={{ fontFamily: FONTS.serif, fontSize: '22px', fontWeight: 700, color: CHART_COLORS.ink, margin: '0 0 12px' }}>
        How contribution is measured
      </h3>
      <p style={text}>
        Contribution is revenue minus cost of goods, {COUNTS_ALLOWANCE ? 'trade allowance, ' : ''}every retailer and distributor deduction,
        {PROMO_IN_DATA ? ' promotional spend,' : ''} and, for direct-to-consumer, shipping and fulfilment, platform and payment fees, refunds and
        chargebacks. It then subtracts dispute labour. Deductions are counted before any money recovered
        through disputes.
      </p>
      {COUNTS_ALLOWANCE && (
        <p style={text}>
          The trade allowance is what retailers and distributors take off each order under their trade terms.
          Across all channels the margin is {method.margin_pct.toFixed(2)}% after it and {before?.toFixed(2)}%
          before it. Cost of goods is the standard manufacturing cost, before inbound freight and overhead.
          {PROMO_IN_DATA ? '' : ' What promotions cost is not in this data, so nothing is subtracted for it.'}
        </p>
      )}
      <p style={text}>
        Dispute labour is an assumption, not a recorded cost: {method.labour_hours_per_chargeback} hours at
        ${method.labour_rate} for every chargeback, whether or not it was disputed. It is shown as its own
        step. Across all channels the annual-average margin is {method.margin_before_labour_pct.toFixed(2)}%
        before it and {method.margin_pct.toFixed(2)}% after it. Recorded dispute hours in the data run{' '}
        {recorded > assumed ? 'higher' : 'lower'}: {recorded.toLocaleString('en-US')} hours across all
        channels over FY2024-2026{COUNTS_ALLOWANCE ? '' : ', in an earlier pull of the data'}, against{' '}
        {assumed.toLocaleString('en-US')} assumed here. Labour here is
        therefore likely {recorded > assumed ? 'understated' : 'overstated'}.
      </p>
      <p style={text}>
        Figures were built from the {method.data_copy_date} data copy and not re-checked against the
        live database.
      </p>
      {COUNTS_ALLOWANCE ? (
        <p style={text}>
          Cinderhaven's company margin is {method.canon_pct.toFixed(2)}% after the trade allowance and{' '}
          {companyBefore?.toFixed(2)}% before the retailers' and distributors' share of it. It adds money recovered
          through disputes, subtracts chargeback dollars, counts no labour, and includes small accounts and
          Amazon. The bridge below, in annual averages, goes from this tool to that figure. Points are of the
          company's revenue, and anything left over has its own line.
        </p>
      ) : (
        <p style={text}>
          The Cinderhaven canon reports a commercial contribution margin of {method.canon_pct}%. It nets
          dispute recoveries, subtracts chargeback dollars and counts no labour. The bridge below, in annual
          averages, accounts for the difference. The last adjusting line could not be split further from
          the data this tool holds.
        </p>
      )}
      <table style={{ borderCollapse: 'collapse', fontFamily: FONTS.sans, fontSize: '13px', width: '100%' }}>
        <thead>
          <tr style={{ borderBottom: `2px solid ${CHART_COLORS.gridline}`, textAlign: 'left' }}>
            <th style={{ padding: '6px 12px' }}>Step</th>
            <th style={{ padding: '6px 12px', textAlign: 'right' }}>$ per year</th>
            <th style={{ padding: '6px 12px', textAlign: 'right' }}>Points of revenue</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => {
            const isEnd = i === 0 || i === rows.length - 1;
            return (
              <tr key={r.label} style={{ fontWeight: isEnd ? 600 : 400 }}>
                <td style={cell}>{r.label}</td>
                <td style={num}>{dollars(r.amount)}</td>
                <td style={num}>{isEnd ? `${r.pts.toFixed(2)}%` : points(r.pts)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </section>
  );
}
