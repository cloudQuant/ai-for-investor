import type {
  AgentPipelineMetadata,
  AgentStageTraceItem,
  AssetResearchDepthTier,
  AssetResearchReportSection,
  PublicNumericClaimItem,
} from '@/api/assetResearch'
import type { StockAiStageEntry, StockAnalysisReport } from '@/types/stockAnalysisReport'

export const CANONICAL_STAGE_IDS = [
  'stage_1_domain_analysts',
  'stage_2_debate',
  'stage_3_risk_compliance',
  'stage_4_synthesis',
] as const

export type CanonicalStageId = (typeof CANONICAL_STAGE_IDS)[number]

export interface GroupedStageBucket {
  stageId: string
  stageOrder: number
  agents: AgentStageTraceItem[]
}

export interface BullBearDebatePair {
  bullAgentId: string
  bullText: string
  bearAgentId: string
  bearText: string
}

export interface EnrichedClaimItem extends PublicNumericClaimItem {
  sectionId: string
  sectionTitle: string
}

export function formatClaimDisplayValue(claim: PublicNumericClaimItem): string {
  const val = Number(claim.value)
  if (!Number.isFinite(val)) return `-- ${claim.unit}`
  if (claim.unit === 'ratio') {
    const isProb = claim.metric_code.endsWith('_probability')
    const pct = (val * 100).toFixed(2)
    const prefix = !isProb && val > 0 ? '+' : ''
    return `${prefix}${pct}%`
  }
  if (claim.unit === 'bps') {
    return `${val > 0 ? '+' : ''}${val.toFixed(1)} bps`
  }
  if (claim.unit === 'vol_pts') {
    return `${val > 0 ? '+' : ''}${val.toFixed(2)} vol_pts`
  }
  if (claim.unit === 'count' || claim.unit === 'days') {
    return `${Math.round(val)} ${claim.unit}`
  }
  return `${val.toFixed(2)} ${claim.unit}`
}

export function extractBullBearDebate(
  pipeline?: AgentPipelineMetadata | null,
): BullBearDebatePair | null {
  const summary = pipeline?.debate_summary
  if (!summary) return null
  let bullAgentId = ''
  let bullText = ''
  let bearAgentId = ''
  let bearText = ''
  for (const [agentKey, note] of Object.entries(summary)) {
    const cleaned = String(note ?? '').trim()
    if (!cleaned) continue
    const lower = agentKey.toLowerCase()
    if (!bullText && lower.includes('bull')) {
      bullAgentId = agentKey
      bullText = cleaned
    } else if (!bearText && lower.includes('bear')) {
      bearAgentId = agentKey
      bearText = cleaned
    }
  }
  if (!bullText && !bearText) return null
  return { bullAgentId, bullText, bearAgentId, bearText }
}

export function groupStagesForTimeline(stages: AgentStageTraceItem[] = []): GroupedStageBucket[] {
  const byStage = new Map<string, AgentStageTraceItem[]>()
  for (const item of stages) {
    const list = byStage.get(item.stage_id) ?? []
    list.push(item)
    byStage.set(item.stage_id, list)
  }
  const orderedIds: string[] = [...CANONICAL_STAGE_IDS].filter((id) => byStage.has(id))
  for (const key of byStage.keys()) {
    if (!orderedIds.includes(key)) orderedIds.push(key)
  }
  return orderedIds.map((stageId, index) => ({
    stageId,
    stageOrder: index + 1,
    agents: byStage.get(stageId) ?? [],
  }))
}

export function collectVerifiedClaims(
  sections: AssetResearchReportSection[] = [],
): EnrichedClaimItem[] {
  const out: EnrichedClaimItem[] = []
  for (const section of sections) {
    for (const claim of section.claims ?? []) {
      out.push({
        ...claim,
        sectionId: section.section_id,
        sectionTitle: section.title,
      })
    }
  }
  return out
}

const STOCK_STAGE_MAP: Array<{
  compatKey: string
  stageKey: string
  canonicalStage: CanonicalStageId
  agentId: string
}> = [
  { compatKey: 'market_report', stageKey: 'market', canonicalStage: 'stage_1_domain_analysts', agentId: 'equity_market_analyst' },
  { compatKey: 'fundamentals_report', stageKey: 'fundamentals', canonicalStage: 'stage_1_domain_analysts', agentId: 'equity_fundamentals_analyst' },
  { compatKey: 'news_report', stageKey: 'news', canonicalStage: 'stage_1_domain_analysts', agentId: 'equity_news_analyst' },
  { compatKey: 'sentiment_report', stageKey: 'sentiment', canonicalStage: 'stage_1_domain_analysts', agentId: 'equity_sentiment_analyst' },
  { compatKey: 'bull_researcher', stageKey: 'bull_researcher', canonicalStage: 'stage_2_debate', agentId: 'equity_bull_researcher' },
  { compatKey: 'bear_researcher', stageKey: 'bear_researcher', canonicalStage: 'stage_2_debate', agentId: 'equity_bear_researcher' },
  { compatKey: 'risk_management_decision', stageKey: 'risk_manager', canonicalStage: 'stage_3_risk_compliance', agentId: 'equity_risk_officer' },
  { compatKey: 'final_trade_decision', stageKey: 'final_trade_decision', canonicalStage: 'stage_4_synthesis', agentId: 'equity_chief_synthesizer' },
]

function normalizeStockDepthTier(rawDepth?: string): AssetResearchDepthTier {
  const val = String(rawDepth ?? '').toUpperCase()
  if (
    val.includes('DEEP')
    || val.includes('FULL')
    || val.includes('深')
    || val.includes('4')
    || val.includes('5')
  ) {
    return 'DEEP'
  }
  if (val.includes('QUICK') || val.includes('FAST') || val.includes('快') || val.includes('1')) {
    return 'FAST'
  }
  return 'STANDARD'
}

export function buildStockAgentPipelineMetadata(
  report?: StockAnalysisReport | null,
): AgentPipelineMetadata | null {
  if (!report) return null
  const compat = report.tradingagents_compat as Record<string, string | undefined> | undefined
  const aiGen = report.ai_stage_generation
  const rawStages = aiGen?.stages ?? {}
  if (!compat && !Object.keys(rawStages).length) return null

  const traces: AgentStageTraceItem[] = []
  let totalLatency = 0
  for (const spec of STOCK_STAGE_MAP) {
    const stageRaw = rawStages[spec.stageKey]
    const hasCompat = Boolean(compat?.[spec.compatKey]?.trim())
    if (!hasCompat && stageRaw === undefined) continue
    const obj: StockAiStageEntry =
      stageRaw && typeof stageRaw === 'object' ? (stageRaw as StockAiStageEntry) : {}
    const latency = typeof obj.latency_ms === 'number' ? obj.latency_ms : 0
    totalLatency += latency
    traces.push({
      stage_id: spec.canonicalStage,
      agent_id: spec.agentId,
      role_title: obj.role_title || spec.agentId,
      status: obj.status || (typeof stageRaw === 'string' ? stageRaw : 'SUCCEEDED'),
      latency_ms: latency,
      error_code: obj.error_code ?? null,
    })
  }
  const bull = compat?.bull_researcher?.trim() ?? ''
  const bear = compat?.bear_researcher?.trim() ?? ''
  if (!traces.length && !bull && !bear) return null

  return {
    pipeline_version: 'stock-4stage-v2',
    depth_tier: normalizeStockDepthTier(report.meta?.research_depth),
    locale: aiGen?.locale,
    verified_agent_section_count: report.sections?.length ?? traces.length,
    degraded_section_count: traces.filter((t) => t.status === 'DEGRADED').length,
    wall_clock_timed_out: false,
    total_latency_ms: totalLatency,
    debate_summary:
      bull || bear
        ? {
            ...(bull ? { equity_bull_researcher: bull } : {}),
            ...(bear ? { equity_bear_researcher: bear } : {}),
          }
        : undefined,
    degraded_sections: [],
    stages: traces,
  }
}
