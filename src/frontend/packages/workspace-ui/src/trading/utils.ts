export interface AggregatedPositionRow {
  unit_id: string
  unit_name: string
  symbol: string
  symbol_name?: string | null
  trading_mode: string
  long_position: number
  short_position: number
  avg_price: number | null
  latest_price: number | null
  position_pnl: number
  market_value: number
  long_market_value?: number
  short_market_value?: number
  margin_value?: number | null
  leverage?: number | null
  commission?: number | null
  position_source?: string | null
  asset_spec_source?: string | null
  valuation_status?: string | null
  valuation_warnings?: string[]
}

export interface UnitRunBadgeTarget {
  state?: string | null
  mode?: string | null
  lock_trading?: boolean
  lock_running?: boolean
}

export function formatPositionQuantity(value: number | null | undefined): string {
  if (value == null || Number.isNaN(value)) return '-'
  const num = Number(value)
  if (!Number.isFinite(num) || num === 0) return '-'
  if (Math.abs(num) < 0.0001) {
    return num.toFixed(8).replace(/\.?0+$/, '')
  }
  return num.toFixed(4)
}

export function formatFixedNumber(value: number | null | undefined, digits = 2): string {
  if (value == null || Number.isNaN(value)) return '-'
  const num = Number(value)
  if (!Number.isFinite(num)) return '-'
  return num.toFixed(digits)
}

export function formatSignedValue(
  value: number | null | undefined,
  digits = 2,
  suffix = '',
): string {
  if (value == null || Number.isNaN(value)) return '-'
  const num = Number(value)
  if (!Number.isFinite(num)) return '-'
  return `${num >= 0 ? '+' : ''}${num.toFixed(digits)}${suffix}`
}

export function signedTextClass(value: number | null | undefined): string {
  if (value == null || Number.isNaN(value)) return 'text-slate-600'
  const num = Number(value)
  if (!Number.isFinite(num) || num === 0) return 'text-slate-600'
  return num > 0 ? 'text-red-600' : 'text-green-600'
}
