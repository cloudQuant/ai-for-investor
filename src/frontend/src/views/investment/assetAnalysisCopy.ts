import type {
  AssetResearchAssetType,
  AssetResearchSignalSummary,
} from '@/api/assetResearch'
import { renderMarkdown } from '@/utils/markdown-sanitizer'

export type PositionContext = 'FLAT' | 'LONG' | 'SHORT' | 'UNKNOWN'

export interface AssetConfig {
  title: string
  shortTitle: string
  description: string
  identityLevelLabel: string
  identityLabel: string
  placeholder: string
  requirement: string
  focus: string
  identityRequirement: string
  nonSubstitutable: string
}

export const supportedAssetTypes: AssetResearchAssetType[] = [
  'bond',
  'fund',
  'futures',
  'option',
  'fx',
  'crypto',
]

// Values are i18n keys; `resolveAssetConfig` resolves them through `t()` so all
// asset-type copy renders in the active locale.
export const assetConfigs: Record<AssetResearchAssetType, AssetConfig> = {
  bond: {
    title: 'assetResearch.config.bond.title',
    shortTitle: 'assetResearch.config.bond.shortTitle',
    description: 'assetResearch.config.bond.description',
    identityLevelLabel: 'assetResearch.config.bond.identityLevelLabel',
    identityLabel: 'assetResearch.config.bond.identityLabel',
    placeholder: 'assetResearch.config.bond.placeholder',
    requirement: 'assetResearch.config.bond.requirement',
    focus: 'assetResearch.config.bond.focus',
    identityRequirement: 'assetResearch.config.bond.identityRequirement',
    nonSubstitutable: 'assetResearch.config.bond.nonSubstitutable',
  },
  fund: {
    title: 'assetResearch.config.fund.title',
    shortTitle: 'assetResearch.config.fund.shortTitle',
    description: 'assetResearch.config.fund.description',
    identityLevelLabel: 'assetResearch.config.fund.identityLevelLabel',
    identityLabel: 'assetResearch.config.fund.identityLabel',
    placeholder: 'assetResearch.config.fund.placeholder',
    requirement: 'assetResearch.config.fund.requirement',
    focus: 'assetResearch.config.fund.focus',
    identityRequirement: 'assetResearch.config.fund.identityRequirement',
    nonSubstitutable: 'assetResearch.config.fund.nonSubstitutable',
  },
  futures: {
    title: 'assetResearch.config.futures.title',
    shortTitle: 'assetResearch.config.futures.shortTitle',
    description: 'assetResearch.config.futures.description',
    identityLevelLabel: 'assetResearch.config.futures.identityLevelLabel',
    identityLabel: 'assetResearch.config.futures.identityLabel',
    placeholder: 'assetResearch.config.futures.placeholder',
    requirement: 'assetResearch.config.futures.requirement',
    focus: 'assetResearch.config.futures.focus',
    identityRequirement: 'assetResearch.config.futures.identityRequirement',
    nonSubstitutable: 'assetResearch.config.futures.nonSubstitutable',
  },
  option: {
    title: 'assetResearch.config.option.title',
    shortTitle: 'assetResearch.config.option.shortTitle',
    description: 'assetResearch.config.option.description',
    identityLevelLabel: 'assetResearch.config.option.identityLevelLabel',
    identityLabel: 'assetResearch.config.option.identityLabel',
    placeholder: 'assetResearch.config.option.placeholder',
    requirement: 'assetResearch.config.option.requirement',
    focus: 'assetResearch.config.option.focus',
    identityRequirement: 'assetResearch.config.option.identityRequirement',
    nonSubstitutable: 'assetResearch.config.option.nonSubstitutable',
  },
  fx: {
    title: 'assetResearch.config.fx.title',
    shortTitle: 'assetResearch.config.fx.shortTitle',
    description: 'assetResearch.config.fx.description',
    identityLevelLabel: 'assetResearch.config.fx.identityLevelLabel',
    identityLabel: 'assetResearch.config.fx.identityLabel',
    placeholder: 'assetResearch.config.fx.placeholder',
    requirement: 'assetResearch.config.fx.requirement',
    focus: 'assetResearch.config.fx.focus',
    identityRequirement: 'assetResearch.config.fx.identityRequirement',
    nonSubstitutable: 'assetResearch.config.fx.nonSubstitutable',
  },
  crypto: {
    title: 'assetResearch.config.crypto.title',
    shortTitle: 'assetResearch.config.crypto.shortTitle',
    description: 'assetResearch.config.crypto.description',
    identityLevelLabel: 'assetResearch.config.crypto.identityLevelLabel',
    identityLabel: 'assetResearch.config.crypto.identityLabel',
    placeholder: 'assetResearch.config.crypto.placeholder',
    requirement: 'assetResearch.config.crypto.requirement',
    focus: 'assetResearch.config.crypto.focus',
    identityRequirement: 'assetResearch.config.crypto.identityRequirement',
    nonSubstitutable: 'assetResearch.config.crypto.nonSubstitutable',
  },
}

export function isSupportedAssetType(value: string): value is AssetResearchAssetType {
  return supportedAssetTypes.includes(value as AssetResearchAssetType)
}

export function resolveAssetConfig(
  assetType: AssetResearchAssetType,
  t: (key: string) => string,
): AssetConfig {
  const {
    title,
    shortTitle,
    description,
    identityLevelLabel,
    identityLabel,
    placeholder,
    requirement,
    focus,
    identityRequirement,
    nonSubstitutable,
  } = assetConfigs[assetType]
  return {
    title: t(title),
    shortTitle: t(shortTitle),
    description: t(description),
    identityLevelLabel: t(identityLevelLabel),
    identityLabel: t(identityLabel),
    placeholder: t(placeholder),
    requirement: t(requirement),
    focus: t(focus),
    identityRequirement: t(identityRequirement),
    nonSubstitutable: t(nonSubstitutable),
  }
}

export function createIdempotencyKey(prefix: string): string {
  const uuid = globalThis.crypto?.randomUUID?.()
  return uuid ? `${prefix}-${uuid}` : `${prefix}-${Date.now()}-${Math.random().toString(36).slice(2)}`
}

export function errorToText(error: unknown): string {
  if (!error) return ''
  if (error instanceof Error && error.message) return error.message
  return '请求失败，请检查标的、数据许可状态或稍后重试。'
}

export function statusLabel(status: string): string {
  return ({
    QUEUED: '已排队',
    RUNNING: '研究中',
    SUCCEEDED: '已完成',
    FAILED: '失败',
    CANCELLED: '已取消',
  } as Record<string, string>)[status] ?? status
}

export function recommendationLabel(value: string): string {
  return ({ BUY: '买入', SELL: '卖出', HOLD: '持有', AVOID: '回避' } as Record<string, string>)[value] ?? value
}

export function actionabilityLabel(value: string): string {
  return ({
    ACTIONABLE: '已准入研究信号',
    RESEARCH_ONLY: '仅研究',
    INSUFFICIENT_DATA: '数据不足',
    REGION_RESTRICTED: '区域受限',
  } as Record<string, string>)[value] ?? value
}

export function marketViewLabel(value: string): string {
  return ({ BULLISH: '偏多', BEARISH: '偏空', NEUTRAL: '中性', INDETERMINATE: '无法判定' } as Record<string, string>)[value] ?? value
}

export function normalizedDirectionLabel(value: string): string {
  return ({ LONG: '多头', SHORT: '空头', NEUTRAL: '中性', INDETERMINATE: '无法判定' } as Record<string, string>)[value] ?? value
}

export function positionContextLabel(value: string): string {
  return ({ FLAT: '无持仓', LONG: '持有多头', SHORT: '持有空头', UNKNOWN: '未知' } as Record<string, string>)[value] ?? value
}

export function qualityLabel(value: string): string {
  return ({ ELIGIBLE: '可研究', DEGRADED: '降级', REJECTED: '拒绝发布' } as Record<string, string>)[value] ?? value
}

export function tradeIntentLabel(value: string): string {
  return ({ OPEN: '开仓研究', ADD: '加仓研究', REDUCE: '减仓研究', CLOSE: '平仓研究', KEEP: '继续持有', NONE: '无' } as Record<string, string>)[value] ?? value
}

export function decisionTagType(value: string): 'success' | 'danger' | 'warning' | 'info' {
  if (value === 'BUY') return 'success'
  if (value === 'SELL' || value === 'AVOID') return 'danger'
  return 'info'
}

export function decisionSafetyText(actionability: string): string {
  if (actionability === 'ACTIONABLE') {
    return '该结论仍为研究信号，不连接账户、不生成订单；实际操作必须经过独立风控与人工确认。'
  }
  if (actionability === 'INSUFFICIENT_DATA') {
    return '必要数据或许可不足，系统不会将此结论转化为交易建议。'
  }
  return '模型尚未满足发布为可行动信号的验证门槛；该结论仅用于研究，不能直接下单。'
}

export function formatPercent(value?: number | null): string {
  return typeof value === 'number' ? `${(value * 100).toFixed(1)}%` : '样本不足'
}

export function formatScore(value?: number | null): string {
  return typeof value === 'number' ? value.toFixed(3) : '样本不足'
}

export function shortHeadSpecHash(value: string): string {
  return `${value.slice(0, 8)}…${value.slice(-6)}`
}

export function calibrationSummary(
  bins: NonNullable<AssetResearchSignalSummary['calibration_bins']>,
): string {
  return bins
    .map((bin) => `${Math.round(bin.lower_bound * 100)}–${Math.round(bin.upper_bound * 100)}%：${bin.sample_count}`)
    .join('；')
}

export function formatDate(value: string): string {
  const date = new Date(value)
  return Number.isNaN(date.valueOf()) ? value : date.toLocaleDateString('zh-CN')
}

export function renderReportMarkdown(markdown: string): string {
  return renderMarkdown(markdown, { allowImages: false, allowLinks: false })
}

export function evidenceEntries(
  values: Record<string, unknown> | Record<string, string | null | undefined> | undefined,
): Array<{ key: string; value: string }> {
  return Object.entries(values ?? {})
    .filter(([, value]) => value !== null && value !== undefined && value !== '')
    .sort(([left], [right]) => left.localeCompare(right))
    .map(([key, value]) => ({ key, value: formatEvidenceValue(value) }))
}

export function formatEvidenceValue(value: unknown): string {
  if (Array.isArray(value)) return value.map((item) => String(item)).join('，') || '—'
  if (typeof value === 'string' || typeof value === 'number' || typeof value === 'boolean') {
    return String(value)
  }
  return '已记录'
}
