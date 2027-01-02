import { marginText } from '../../lib/computeMetrics';
import { useState, useMemo, Fragment } from 'react';
import { FONTS, CHART_COLORS, SEGMENT_COLORS, formatCompact } from './chartUtils';
import { channelLabel } from '../../lib/displayLabels';

export interface MarginRow {
  channel_name: string;
  channel_type: string;
  revenue: number;
  contribution: number;
  margin_pct: number;
  /** Margin before the assumed dispute-labour step */
  margin_before_labour_pct: number;
  /** Margin with the trade allowance added back; shown only when the data has an allowance */
  margin_before_allowance_pct: number;
  erosion: number;
}

interface MarginTableProps {
  rows: MarginRow[];
  highlight?: string;
  periodLabel?: string;
  showBeforeAllowance?: boolean;
}

type SortKey = 'channel_name' | 'revenue' | 'contribution' | 'margin_before_labour_pct' | 'margin_pct' | 'margin_before_allowance_pct' | 'erosion';

const SEGMENT_DOT: Record<string, string> = {
  retailer: SEGMENT_COLORS.retailer,
  distributor: SEGMENT_COLORS.distributor,
  DTC: SEGMENT_COLORS.dtc,
};

type Column = { key: SortKey; label: string; align: 'left' | 'right' };

const BEFORE_ALLOWANCE: Column = { key: 'margin_before_allowance_pct', label: 'Before trade allowance', align: 'right' };

const COLUMNS: Column[] = [
  { key: 'channel_name', label: 'Channel', align: 'left' },
  { key: 'revenue', label: 'Revenue', align: 'right' },
  { key: 'contribution', label: 'Net Contribution', align: 'right' },
  { key: 'margin_before_labour_pct', label: 'Margin before labour', align: 'right' },
  { key: 'margin_pct', label: 'Margin after labour*', align: 'right' },
  { key: 'erosion', label: 'Erosion', align: 'right' },
];

export default function MarginTable({ rows, highlight, periodLabel, showBeforeAllowance }: MarginTableProps) {
  const columns = showBeforeAllowance ? [...COLUMNS.slice(0, 5), BEFORE_ALLOWANCE, COLUMNS[5]] : COLUMNS;
  const [sortKey, setSortKey] = useState<SortKey>('margin_pct');
  const [sortAsc, setSortAsc] = useState(false);

  const medianMargin = useMemo(() => {
    const margins = rows.filter(r => r.revenue > 0).map(r => r.margin_pct).sort((a, b) => a - b);
    if (margins.length === 0) return 0;
    const mid = Math.floor(margins.length / 2);
    return margins.length % 2 !== 0 ? margins[mid] : (margins[mid - 1] + margins[mid]) / 2;
  }, [rows]);

  const sorted = useMemo(() => {
    const copy = [...rows];
    copy.sort((a, b) => {
      // Sort the Channel column by the label the reader sees, not the data key.
      const av = sortKey === 'channel_name' ? channelLabel(a.channel_name) : a[sortKey];
      const bv = sortKey === 'channel_name' ? channelLabel(b.channel_name) : b[sortKey];
      if (typeof av === 'string' && typeof bv === 'string') {
        return sortAsc ? av.localeCompare(bv) : bv.localeCompare(av);
      }
      return sortAsc ? (av as number) - (bv as number) : (bv as number) - (av as number);
    });
    return copy;
  }, [rows, sortKey, sortAsc]);

  const medianInsertIndex = useMemo(() => {
    return sorted.filter(r => r.margin_pct >= medianMargin).length;
  }, [sorted, medianMargin]);

  const handleSort = (key: SortKey) => {
    if (key === sortKey) {
      setSortAsc(!sortAsc);
    } else {
      setSortKey(key);
      setSortAsc(key === 'channel_name');
    }
  };

  const arrow = (key: SortKey) => {
    if (key !== sortKey) return '';
    return sortAsc ? ' ▲' : ' ▼';
  };

  return (
    <div className="margin-table-wrap" style={{ overflowX: 'auto' }}>
      <table className="margin-table" role="table" style={{ width: '100%', borderCollapse: 'collapse', fontFamily: FONTS.sans, fontSize: '14px' }}>
        <thead role="rowgroup">
          <tr role="row" style={{ borderBottom: `2px solid ${CHART_COLORS.gridline}`, textAlign: 'left' }}>
            {columns.map(col => (
              <th
                key={col.key}
                role="columnheader"
                onClick={() => handleSort(col.key)}
                style={{
                  padding: '8px 12px',
                  fontWeight: 600,
                  textAlign: col.align,
                  cursor: 'pointer',
                  userSelect: 'none',
                  whiteSpace: 'nowrap',
                }}
              >
                {col.label}{arrow(col.key)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody role="rowgroup">
          {sorted.map((m, i) => (
            <Fragment key={m.channel_name}>
              {i === medianInsertIndex && (
                <tr role="row" style={{
                  borderTop: `2px dashed ${CHART_COLORS.reference}`,
                  borderBottom: `2px dashed ${CHART_COLORS.reference}`,
                }}>
                  <td role="cell" style={{
                    padding: '8px 12px',
                    fontWeight: 600,
                    fontStyle: 'italic',
                    color: CHART_COLORS.reference,
                  }}>
                    Median
                  </td>
                  <td role="cell" style={{ padding: '8px 12px' }} />
                  <td role="cell" style={{ padding: '8px 12px' }} />
                  <td role="cell" style={{ padding: '8px 12px' }} />
                  <td role="cell" data-label={COLUMNS[4].label} style={{
                    padding: '8px 12px',
                    textAlign: 'right',
                    fontWeight: 600,
                    fontVariantNumeric: 'tabular-nums',
                    color: CHART_COLORS.reference,
                  }}>
                    {medianMargin.toFixed(1)}%
                  </td>
                  {showBeforeAllowance && <td role="cell" style={{ padding: '8px 12px' }} />}
                  <td role="cell" style={{ padding: '8px 12px' }} />
                </tr>
              )}
              <tr
                role="row"
                style={{
                  borderBottom: `1px solid ${CHART_COLORS.gridline}`,
                  backgroundColor: highlight && m.channel_name === highlight ? '#e1ede8' : 'transparent',
                }}
              >
                <td role="cell" style={{ padding: '8px 12px' }}>
                  <span style={{
                    display: 'inline-block',
                    width: '8px',
                    height: '8px',
                    borderRadius: '50%',
                    backgroundColor: SEGMENT_DOT[m.channel_type] ?? CHART_COLORS.axisText,
                    marginRight: '8px',
                    verticalAlign: 'middle',
                  }} />
                  {channelLabel(m.channel_name)}
                </td>
                <td role="cell" data-label={COLUMNS[1].label} style={{ padding: '8px 12px', textAlign: 'right', fontVariantNumeric: 'tabular-nums' }}>
                  {formatCompact(m.revenue)}
                </td>
                <td role="cell" data-label={COLUMNS[2].label} style={{ padding: '8px 12px', textAlign: 'right', fontVariantNumeric: 'tabular-nums' }}>
                  {formatCompact(m.contribution)}
                </td>
                <td role="cell" data-label={COLUMNS[3].label} style={{ padding: '8px 12px', textAlign: 'right', fontVariantNumeric: 'tabular-nums' }}>
                  {marginText(m.revenue, m.margin_before_labour_pct)}
                </td>
                <td role="cell" data-label={COLUMNS[4].label} style={{ padding: '8px 12px', textAlign: 'right', fontVariantNumeric: 'tabular-nums' }}>
                  {marginText(m.revenue, m.margin_pct)}
                </td>
                {showBeforeAllowance && (
                  <td role="cell" data-label={BEFORE_ALLOWANCE.label} style={{ padding: '8px 12px', textAlign: 'right', fontVariantNumeric: 'tabular-nums' }}>
                    {marginText(m.revenue, m.margin_before_allowance_pct)}
                  </td>
                )}
                <td role="cell" data-label={COLUMNS[5].label} style={{ padding: '8px 12px', textAlign: 'right', fontVariantNumeric: 'tabular-nums' }}>
                  {formatCompact(m.erosion)}
                </td>
              </tr>
            </Fragment>
          ))}
          {medianInsertIndex >= sorted.length && (
            <tr role="row" style={{
              borderTop: `2px dashed ${CHART_COLORS.reference}`,
              borderBottom: `2px dashed ${CHART_COLORS.reference}`,
            }}>
              <td role="cell" style={{
                padding: '8px 12px',
                fontWeight: 600,
                fontStyle: 'italic',
                color: CHART_COLORS.reference,
              }}>
                Median
              </td>
              <td role="cell" style={{ padding: '8px 12px' }} />
              <td role="cell" style={{ padding: '8px 12px' }} />
              <td role="cell" style={{ padding: '8px 12px' }} />
              <td role="cell" data-label={COLUMNS[4].label} style={{
                padding: '8px 12px',
                textAlign: 'right',
                fontWeight: 600,
                fontVariantNumeric: 'tabular-nums',
                color: CHART_COLORS.reference,
              }}>
                {medianMargin.toFixed(1)}%
              </td>
              {showBeforeAllowance && <td role="cell" style={{ padding: '8px 12px' }} />}
              <td role="cell" style={{ padding: '8px 12px' }} />
            </tr>
          )}
        </tbody>
      </table>
      {periodLabel && (
        <p style={{
          fontFamily: FONTS.sans, fontSize: '11px', fontStyle: 'italic',
          color: CHART_COLORS.axisText, marginTop: '4px',
        }}>
          {periodLabel} · *Dispute labour is an assumption: 1.5 hours at $35 per chargeback, applied to every chargeback whether disputed or not · Click column headers to sort
        </p>
      )}
    </div>
  );
}
