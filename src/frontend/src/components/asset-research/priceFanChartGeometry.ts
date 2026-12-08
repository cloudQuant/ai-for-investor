import type { AssetReferenceSeriesResponse, PublicTermForecastItem } from '@/api/assetResearch'
import type { AuxiliaryAxisOption } from '@/composables/useAssetTermForecasts'

export const FAN_LEFT_X = 64
export const FAN_CUTOFF_X = 340
export const FAN_RIGHT_X = 724
export const FAN_TOP_Y = 26
export const FAN_BOTTOM_Y = 236

export interface ConeNode {
  horizonCode: string
  effectiveCode: string
  x: number
  p10: number
  p25: number
  p50: number
  p75: number
  p90: number
  coneOnly: boolean
}

export function resolveBaseReferencePrice(
  forecasts: PublicTermForecastItem[],
  referenceSeries: AssetReferenceSeriesResponse | null | undefined,
): number | null {
  const pts = referenceSeries?.points ?? []
  if (pts.length && Number.isFinite(pts[pts.length - 1].value) && pts[pts.length - 1].value > 0) {
    return pts[pts.length - 1].value
  }
  for (const row of forecasts) {
    const num = Number(row.base_reference_value ?? NaN)
    if (Number.isFinite(num) && num > 0) return num
  }
  return null
}

export function extractHistoryValuesForAxis(
  referenceSeries: AssetReferenceSeriesResponse | null | undefined,
  activeAxis: string,
  basePrice: number | null,
  auxOpt: AuxiliaryAxisOption | null,
): number[] {
  const pts = referenceSeries?.points ?? []
  if (!pts.length) return []
  const recent = pts.slice(-90)

  if (activeAxis === 'price') {
    return recent.map((pt) => pt.value).filter((v) => Number.isFinite(v))
  }
  if (activeAxis === 'return') {
    const lastPtVal = recent[recent.length - 1]?.value
    const anchor =
      typeof lastPtVal === 'number' && lastPtVal > 0 ? lastPtVal : basePrice
    if (!anchor || anchor <= 0) return []
    return recent.map((pt) => ((pt.value / anchor) - 1) * 100)
  }
  if (auxOpt?.metricCode === 'bond.ytm_change_bps') {
    const lastBps = recent[recent.length - 1]?.auxiliary_values?.['bond.ytm_bps']
    if (typeof lastBps === 'number' && Number.isFinite(lastBps)) {
      return recent
        .map((pt) => pt.auxiliary_values?.['bond.ytm_bps'])
        .filter((v): v is number => typeof v === 'number' && Number.isFinite(v))
        .map((v) => v - lastBps)
    }
  }
  if (auxOpt?.metricCode === 'fund.etf_premium_discount_bps') {
    return recent
      .map((pt) => pt.auxiliary_values?.['fund.etf_premium_discount_bps'])
      .filter((v): v is number => typeof v === 'number' && Number.isFinite(v))
  }
  if (auxOpt?.metricCode === 'fund.etf_market_price_cny') {
    return recent
      .map((pt) => pt.auxiliary_values?.['fund.etf_market_price_cny'])
      .filter((v): v is number => typeof v === 'number' && Number.isFinite(v))
  }
  if (auxOpt?.metricCode === 'option.iv_change_vol_pts') {
    const lastIv = recent[recent.length - 1]?.auxiliary_values?.['option.implied_vol_pct']
    if (typeof lastIv === 'number' && Number.isFinite(lastIv)) {
      return recent
        .map((pt) => pt.auxiliary_values?.['option.implied_vol_pct'])
        .filter((v): v is number => typeof v === 'number' && Number.isFinite(v))
        .map((v) => v - lastIv)
    }
  }
  return []
}

export function buildForecastConeNodes(
  forecasts: PublicTermForecastItem[],
  activeAxis: string,
  auxOpt: AuxiliaryAxisOption | null,
): ConeNode[] {
  const rawNodes: Array<Omit<ConeNode, 'x'>> = []

  for (const row of forecasts) {
    let qMap: Record<string, number> | undefined
    let scale = 1
    if (activeAxis === 'price') {
      qMap = row.price_quantiles
    } else if (activeAxis === 'return') {
      qMap = row.return_quantiles
      scale = 100
    } else if (auxOpt) {
      const found = row.auxiliary_projections?.find((a) => a.metric_code === auxOpt.metricCode)
      qMap = found?.quantiles
      scale = auxOpt.unit === 'ratio' ? 100 : 1
    }
    if (!qMap || typeof qMap.p10 !== 'number' || typeof qMap.p50 !== 'number' || typeof qMap.p90 !== 'number') {
      continue
    }
    rawNodes.push({
      horizonCode: row.horizon_code,
      effectiveCode: row.effective_horizon_code,
      p10: qMap.p10 * scale,
      p25: (typeof qMap.p25 === 'number' ? qMap.p25 : (qMap.p10 + qMap.p50) / 2) * scale,
      p50: qMap.p50 * scale,
      p75: (typeof qMap.p75 === 'number' ? qMap.p75 : (qMap.p50 + qMap.p90) / 2) * scale,
      p90: qMap.p90 * scale,
      coneOnly: row.disclosure_tier === 'SCENARIO_CONE_ONLY',
    })
  }

  if (!rawNodes.length) return []
  const step = (FAN_RIGHT_X - FAN_CUTOFF_X) / rawNodes.length
  return rawNodes.map((node, idx) => ({
    ...node,
    x: Number((FAN_CUTOFF_X + step * (idx + 1)).toFixed(2)),
  }))
}

export function computeYDomain(
  historyPoints: number[],
  anchorValue: number | null,
  coneNodes: ConeNode[],
): [number, number] {
  const vals: number[] = [...historyPoints]
  if (anchorValue !== null) vals.push(anchorValue)
  for (const n of coneNodes) vals.push(n.p10, n.p90)
  if (!vals.length) return [0, 1]
  let min = Math.min(...vals)
  let max = Math.max(...vals)
  if (Math.abs(max - min) < 1e-6) {
    const pad = Math.max(Math.abs(max) * 0.05, 1)
    min -= pad
    max += pad
  } else {
    const pad = (max - min) * 0.08
    min -= pad
    max += pad
  }
  return [min, max]
}

export function mapValueToSvgY(val: number, domain: [number, number]): number {
  const [min, max] = domain
  const ratio = (val - min) / (max - min || 1)
  return Number((FAN_BOTTOM_Y - ratio * (FAN_BOTTOM_Y - FAN_TOP_Y)).toFixed(2))
}

export function formatFanAxisValue(
  val: number,
  activeAxis: string,
  auxOpt: AuxiliaryAxisOption | null,
): string {
  if (!Number.isFinite(val)) return '-'
  if (activeAxis === 'return' || auxOpt?.unit === 'ratio') {
    return `${val >= 0 ? '+' : ''}${val.toFixed(2)}%`
  }
  if (auxOpt?.unit === 'bps') {
    return `${val >= 0 ? '+' : ''}${val.toFixed(1)} bps`
  }
  if (auxOpt?.unit === 'vol_pts') {
    return `${val >= 0 ? '+' : ''}${val.toFixed(2)} vol`
  }
  if (Math.abs(val) >= 1000) return val.toFixed(1)
  if (Math.abs(val) >= 10) return val.toFixed(2)
  return val.toFixed(4)
}
