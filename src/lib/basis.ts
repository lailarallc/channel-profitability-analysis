// What the margins on this page count. Both facts come from the data: a copy pulled before the trade allowance was
// counted has neither field, and the page then reads as it always has.
import methodJson from '../data/method.json';

export interface Basis {
  trade_allowance?: number;
  margin_before_allowance_pct?: number;
  canon_before_allowance_pct?: number;
  promo_in_data?: boolean;
}

const method = methodJson as Basis;

export const COUNTS_ALLOWANCE = (method.trade_allowance ?? 0) > 0;
export const PROMO_IN_DATA = method.promo_in_data ?? true;
