export interface Channel {
  channel_id: string;
  channel_name: string;
  channel_type: string;
  gross_revenue: number;
  total_cogs: number;
  total_deductions: number;
  disputes_filed: number;
  total_deduction_events: number;
  /** Annual chargeback count: the base for the dispute-labour assumption */
  chargebacks?: number;
}

export interface TrendChannel {
  channel_name: string;
  channel_type: string;
  revenue: number;
  cogs: number;
  /** All deduction types, compliance fines included */
  deductions: number;
  /** The compliance-fine part of `deductions` (not an extra cost) */
  fines: number;
  /** Trade allowance in the quarter: already off `contribution` and `margin_pct`. Absent when the data has none. */
  trade_allowance?: number;
  promo: number;
  /** Chargebacks in the quarter: the base for the assumed dispute labour */
  chargebacks: number;
  overhead: number;
  disputes_filed: number;
  contribution: number;
  margin_pct: number;
}

export interface TrendQuarter {
  quarter: string;
  channels: TrendChannel[];
}

export interface FiscalYear {
  label: string;
  quarters: string[];
  partial?: boolean;
}

// FY runs Q2-Q1 (e.g. FY2026 = Q2'25 through Q1'26). FY2026 is still in
// progress: its Q1'26 is a stub (~3% of a normal quarter), so the year totals
// ~$20.3M, not a full ~$25.7M (FY2025 combined). Flagged partial so the default
// view and labels don't overstate a partial year. (Hero cites CY2025 combined
// ~$25.3M; cumulative 2023-2025 is $76.44M.)
export const FISCAL_YEARS: FiscalYear[] = [
  { label: 'FY2024', quarters: ['Q2 2023', 'Q3 2023', 'Q4 2023', 'Q1 2024'] },
  { label: 'FY2025', quarters: ['Q2 2024', 'Q3 2024', 'Q4 2024', 'Q1 2025'] },
  { label: 'FY2026', quarters: ['Q2 2025', 'Q3 2025', 'Q4 2025', 'Q1 2026'], partial: true },
];

export const ALL_QUARTERS = FISCAL_YEARS.flatMap(fy => fy.quarters);

export function getQuartersForFilter(filter: string): string[] {
  if (filter === 'full') return ALL_QUARTERS;
  const fy = FISCAL_YEARS.find(f => f.label === filter);
  if (fy) return fy.quarters;
  return [filter];
}

export function getFilterLabel(filter: string): string {
  // channels.json / layers.json hold ANNUAL AVERAGES (full corpus / 3), so the
  // unfiltered view must say so — "Full Range" would misread as 3-year totals.
  if (filter === 'full') return 'Annual average (2023-2025)';
  const fy = FISCAL_YEARS.find(f => f.label === filter);
  if (fy) return fy.label;
  const parts = filter.split(' ');
  if (parts.length === 2) {
    return parts[0] + "'" + parts[1].slice(2);
  }
  return 'Annual average (2023-2025)';
}

interface TrendAgg {
  type: string;
  revenue: number;
  cogs: number;
  deductions: number;
  fines: number;
  allowance: number;
  promo: number;
  chargebacks: number;
  overhead: number;
  disputes_filed: number;
  contribution: number;
}

export function synthesizeFromTrends(
  trends: TrendQuarter[],
  quarters: string[],
): { channels: Channel[]; layers: Layer[] } {
  const filtered = trends.filter(t => quarters.includes(t.quarter));

  const agg = new Map<string, TrendAgg>();
  for (const q of filtered) {
    for (const c of q.channels) {
      const prev = agg.get(c.channel_name) ?? { type: c.channel_type, revenue: 0, cogs: 0, deductions: 0, fines: 0, allowance: 0, promo: 0, chargebacks: 0, overhead: 0, disputes_filed: 0, contribution: 0 };
      prev.revenue += c.revenue;
      prev.cogs += c.cogs;
      prev.deductions += c.deductions;
      prev.fines += c.fines;
      prev.allowance += c.trade_allowance ?? 0;
      prev.promo += c.promo;
      prev.chargebacks += c.chargebacks;
      prev.overhead += c.overhead;
      prev.disputes_filed += c.disputes_filed;
      prev.contribution += c.contribution;
      agg.set(c.channel_name, prev);
    }
  }

  const channels: Channel[] = Array.from(agg.entries()).map(([name, d]) => ({
    channel_id: name.toLowerCase().replace(/\s+/g, '-'),
    channel_name: name,
    channel_type: d.type,
    gross_revenue: d.revenue,
    total_cogs: d.cogs,
    total_deductions: d.deductions,
    disputes_filed: Math.round(d.disputes_filed),
    total_deduction_events: 0,
    chargebacks: Math.round(d.chargebacks),
  }));

  const layerChannels = (fn: (d: TrendAgg) => number): LayerChannel[] =>
    Array.from(agg.entries()).map(([name, d]) => ({
      channel_name: name,
      channel_type: d.type,
      value: fn(d),
    }));

  // trends.json `contribution` = revenue - cogs - trade allowance (if the data
  // has one) - deductions, where deductions
  // already include compliance fines (`fines` is that part, not an extra cost).
  // So the stack moves fines from the deductions step to the fines step and
  // counts them once, then subtracts promo and the assumed dispute labour:
  // net = revenue - COGS - deductions - promo - labour (definition R), which
  // matches layers.json over the same quarters.
  const layers: Layer[] = [
    { id: 0, label: 'Revenue', subtitle: '', channels: layerChannels(d => d.revenue) },
    { id: 1, label: 'Gross Margin', subtitle: '', channels: layerChannels(d => d.revenue - d.cogs) },
    { id: 2, label: 'After Deductions', subtitle: '', channels: layerChannels(d => d.contribution + d.fines - d.promo).map(c => ({ ...c, trade_allowance: agg.get(c.channel_name)!.allowance })) },
    { id: 3, label: 'After Fines', subtitle: '', channels: layerChannels(d => d.contribution - d.promo) },
    { id: 4, label: 'Net Contribution', subtitle: '', channels: layerChannels(d => d.contribution - d.promo - d.overhead) },
  ];

  return { channels, layers };
}

export interface LayerChannel {
  channel_name: string;
  channel_type: string;
  value: number;
  previous_value?: number;
  /** On layer 2: the part of the step that is the trade allowance */
  trade_allowance?: number;
  breakdown?: BreakdownItem[];
}

export interface Layer {
  id: number;
  label: string;
  subtitle: string;
  channels: LayerChannel[];
}

export interface BreakdownItem {
  label: string;
  type?: string;
  amount: number;
  count?: number;
}

export interface CostProfile {
  revenue: number;
  cogs: number;
  grossMargin: number;
  tradeAllowance: number;
  tradeDeductions: number;
  afterDeductions: number;
  complianceFines: number;
  afterFines: number;
  disputeOverhead: number;
  netContribution: number;
  marginPct: number;
  /** Margin before the assumed dispute-labour step (after fines) */
  marginBeforeLabourPct: number;
  /** The same margin with the trade allowance added back */
  marginBeforeAllowancePct: number;
}

export interface SegmentSummary extends CostProfile {
  name: string;
  type: string;
  channelCount: number;
}

export interface ChannelSummary extends CostProfile {
  name: string;
  type: string;
  deductionBreakdown: BreakdownItem[];
  fineBreakdown: BreakdownItem[];
  overheadBreakdown: BreakdownItem[];
}

export interface WaterfallStep {
  label: string;
  value: number;
  type: 'start' | 'subtract' | 'total';
  runningTotal: number;
}

/** A margin over no sales is not 0%: a partner that had not started, or has left, says so. */
export const marginText = (revenue: number, pct: number): string => (revenue > 0 ? `${pct.toFixed(1)}%` : 'No sales');

export const SEGMENT_DISPLAY: Record<string, string> = {
  retailer: 'Retailers',
  distributor: 'Distributors',
  DTC: 'DTC',
};

const SEGMENT_ORDER = ['retailer', 'distributor', 'DTC'];

export function computeSegmentSummaries(channels: Channel[], layers: Layer[]): SegmentSummary[] {
  return SEGMENT_ORDER.map(type => {
    const segChannels = channels.filter(c => c.channel_type === type);
    const channelNames = new Set(segChannels.map(c => c.channel_name));

    const sumLayer = (layerId: number) => {
      const layer = layers.find(l => l.id === layerId);
      if (!layer) return 0;
      return layer.channels
        .filter(c => channelNames.has(c.channel_name))
        .reduce((sum, c) => sum + c.value, 0);
    };

    const revenue = sumLayer(0);
    const afterCogs = sumLayer(1);
    const afterDeductions = sumLayer(2);
    const afterFines = sumLayer(3);
    const netContribution = sumLayer(4);
    const tradeAllowance = (layers.find(l => l.id === 2)?.channels ?? [])
      .filter(c => channelNames.has(c.channel_name))
      .reduce((sum, c) => sum + (c.trade_allowance ?? 0), 0);

    return {
      name: SEGMENT_DISPLAY[type],
      type,
      revenue,
      cogs: revenue - afterCogs,
      grossMargin: afterCogs,
      tradeAllowance,
      tradeDeductions: afterCogs - afterDeductions - tradeAllowance,
      afterDeductions,
      complianceFines: afterDeductions - afterFines,
      afterFines,
      disputeOverhead: afterFines - netContribution,
      netContribution,
      marginPct: revenue > 0 ? (netContribution / revenue) * 100 : 0,
      marginBeforeLabourPct: revenue > 0 ? (afterFines / revenue) * 100 : 0,
      marginBeforeAllowancePct: revenue > 0 ? ((netContribution + tradeAllowance) / revenue) * 100 : 0,
      channelCount: segChannels.length,
    };
  });
}

export function computeChannelSummary(channelName: string, layers: Layer[]): ChannelSummary | null {
  const findInLayer = (layerId: number) => {
    const layer = layers.find(l => l.id === layerId);
    return layer?.channels.find(c => c.channel_name === channelName) ?? null;
  };

  const l0 = findInLayer(0);
  if (!l0) return null;

  const l1 = findInLayer(1);
  const l2 = findInLayer(2);
  const l3 = findInLayer(3);
  const l4 = findInLayer(4);

  const revenue = l0.value;
  const afterCogs = l1?.value ?? revenue;
  const afterDeductions = l2?.value ?? afterCogs;
  const afterFines = l3?.value ?? afterDeductions;
  const netContribution = l4?.value ?? afterFines;
  const tradeAllowance = l2?.trade_allowance ?? 0;

  return {
    name: channelName,
    type: l0.channel_type,
    revenue,
    cogs: revenue - afterCogs,
    grossMargin: afterCogs,
    tradeAllowance,
    tradeDeductions: afterCogs - afterDeductions - tradeAllowance,
    afterDeductions,
    complianceFines: afterDeductions - afterFines,
    afterFines,
    disputeOverhead: afterFines - netContribution,
    netContribution,
    marginPct: revenue > 0 ? (netContribution / revenue) * 100 : 0,
    marginBeforeLabourPct: revenue > 0 ? (afterFines / revenue) * 100 : 0,
    marginBeforeAllowancePct: revenue > 0 ? ((netContribution + tradeAllowance) / revenue) * 100 : 0,
    deductionBreakdown: (l2?.breakdown ?? []).filter(b => b.amount > 0),
    fineBreakdown: (l3?.breakdown ?? []).filter(b => b.amount > 0),
    overheadBreakdown: (l4?.breakdown ?? []).filter(b => b.amount > 0),
  };
}

export function buildWaterfallSteps(profile: CostProfile): WaterfallStep[] {
  const all: WaterfallStep[] = [
    { label: 'Revenue', value: profile.revenue, type: 'start', runningTotal: profile.revenue },
    { label: 'COGS', value: profile.cogs, type: 'subtract', runningTotal: profile.grossMargin },
    { label: 'Trade', value: profile.tradeAllowance, type: 'subtract', runningTotal: profile.grossMargin - profile.tradeAllowance },
    { label: 'Deductions', value: profile.tradeDeductions, type: 'subtract', runningTotal: profile.afterDeductions },
    { label: 'Fines', value: profile.complianceFines, type: 'subtract', runningTotal: profile.afterFines },
    { label: 'Labour*', value: profile.disputeOverhead, type: 'subtract', runningTotal: profile.netContribution },
    { label: 'Net', value: profile.netContribution, type: 'total', runningTotal: profile.netContribution },
  ];
  return all.filter(s => s.type !== 'subtract' || s.value > 0.01);
}
