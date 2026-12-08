import api from './index'

export type AssetResearchAssetType = 'bond' | 'fund' | 'futures' | 'option' | 'fx' | 'crypto'
export type AssetForecastHorizonCode = '1d' | '7d' | '30d' | '90d' | '180d' | '365d'
export type AssetPublicDisclosureTier =
  | 'INSUFFICIENT_DATA'
  | 'SCENARIO_CONE_ONLY'
  | 'BASELINE_UNCALIBRATED'
  | 'LOW_POWER_RESEARCH'
  | 'OOF_CALIBRATED'
  | 'OOF_SKILLFUL_PENDING_SHADOW'
  | 'PROMOTED_SKILLFUL'
  | 'REGION_RESTRICTED'
export type AssetMaturityReason =
  | 'HORIZON_REACHED'
  | 'EXPIRY'
  | 'EXPIRY_CAPPED'
  | 'MATURITY'
  | 'CALL'
  | 'REDEMPTION'
  | 'ROLL'
  | 'DELISTING'
  | 'LIQUIDATION'
  | 'EXERCISE'
export type AssetResearchTaskStatus = 'QUEUED' | 'RUNNING' | 'SUCCEEDED' | 'FAILED' | 'CANCELLED'
export type AssetResearchRecommendation = 'BUY' | 'SELL' | 'HOLD' | 'AVOID'
export type AssetResearchActionability = 'ACTIONABLE' | 'RESEARCH_ONLY' | 'INSUFFICIENT_DATA' | 'REGION_RESTRICTED'
export type AssetPositionContextValue = 'FLAT' | 'LONG' | 'SHORT' | 'UNKNOWN'
export type AssetResearchDepthTier = 'FAST' | 'STANDARD' | 'DEEP'
export type NumericClaimRole = 'primary_forecast' | 'auxiliary_forecast' | 'snapshot_fact'

export interface PublicNumericClaimItem {
  claim_id: string
  claim_role?: NumericClaimRole
  metric_code: string
  horizon_code?: string | null
  quantile_key?: string | null
  value: number
  unit: string
  tolerance?: number
  canonical_id: string
  as_of_at?: string | null
  evidence_id: string
  stage_id?: string | null
  agent_id?: string | null
}

export interface AgentStageTraceItem {
  stage_id: string
  agent_id: string
  role_title: string
  status: string
  latency_ms: number
  error_code?: string | null
}

export interface SectionDegradationItem {
  section_id: string
  stage_id: string
  agent_id: string
  degraded?: boolean
  fallback_reason_code: string
}

export interface AgentPipelineMetadata {
  pipeline_version: string
  depth_tier: AssetResearchDepthTier
  locale?: string
  verified_agent_section_count: number
  degraded_section_count: number
  wall_clock_timed_out: boolean
  total_latency_ms: number
  debate_summary?: Record<string, string>
  degraded_sections: SectionDegradationItem[]
  stages: AgentStageTraceItem[]
}

export interface AssetResearchReportSection {
  section_id: string
  title: string
  markdown: string
  evidence_ids?: string[]
  claims?: PublicNumericClaimItem[]
}

export interface TermMetricProjectionItem {
  metric_code: string
  unit: string
  base_value?: string | number | null
  point_estimate?: number | null
  quantiles: Record<string, number>
  outcome_kind?: string | null
  reason_codes: string[]
}

export interface PublicTermForecastItem {
  horizon_code: AssetForecastHorizonCode
  requested_horizon_code: AssetForecastHorizonCode
  effective_horizon_code: string
  primary_metric_code: string
  unit: 'ratio'
  return_basis: string
  price_basis?: string | null
  currency?: string | null
  base_reference_value?: string | number | null
  neutral_band_tau: string | number
  cost_rate_assumed: string | number
  up_probability: number | null
  flat_probability: number | null
  down_probability: number | null
  gross_up_probability: number | null
  return_quantiles: Record<string, number>
  price_quantiles: Record<string, number>
  n_eff?: number | null
  disclosure_tier: AssetPublicDisclosureTier
  maturity_at?: string | null
  maturity_reason?: AssetMaturityReason | null
  calendar_code?: string | null
  calendar_version?: string | null
  head_spec_hash: string
  head_lineage: 'v2_stable' | 'v1_legacy_cutoff_bound'
  model_version: string
  calibration_version: string
  reason_codes: string[]
  auxiliary_projections: TermMetricProjectionItem[]
}

export interface ReferenceSeriesPoint {
  observed_at: string
  value: number
  high?: number | null
  low?: number | null
  auxiliary_values: Record<string, number>
  vintage_available_at?: string | null
}

export interface AssetReferenceSeriesResponse {
  prediction_id: string
  asset_type: AssetResearchAssetType | 'stock'
  canonical_id: string
  cutoff_at: string
  primary_metric_code: string
  price_basis: string
  currency?: string | null
  price_convention?: string | null
  points: ReferenceSeriesPoint[]
}

export interface AssetResearchCapability {
  asset_type: AssetResearchAssetType
  source_capability_enabled?: boolean
  instrument_catalog_ready?: boolean
  research_enabled: boolean
  availability_reason?: string | null
  short_open_research_allowed: boolean
  reason_codes: string[]
}

export interface AssetResearchCapabilities {
  capability_version: string
  execution_disabled: true
  asset_types: AssetResearchCapability[]
}

export interface InstrumentIdentity {
  asset_type: AssetResearchAssetType
  identity_level: 'ASSET' | 'PRODUCT' | 'CONTRACT' | 'SERIES'
  canonical_id: string
  display_symbol: string
  name: string
  venue?: string | null
  currency?: string | null
  timezone: string
  identifier_type: string
  identifier_value: string
  product_type?: string | null
  metadata_version: string
  details: Record<string, unknown>
}

export interface InstrumentSearchCandidate {
  asset_type: AssetResearchAssetType
  identity_level?: InstrumentIdentity['identity_level']
  symbol: string
  name: string
  market?: string
  canonical_id?: string
  metadata_version?: string
  asset_research_identity?: InstrumentIdentity
}

export interface InstrumentSearchResponse {
  asset_type: AssetResearchAssetType
  items: InstrumentSearchCandidate[]
}

export interface PositionContextCreatePayload {
  canonical_id: string
  position_context: AssetPositionContextValue
  long_quantity: string | number
  short_quantity: string | number
  as_of_at: string
  expires_at?: string | null
}

export interface PositionContextSnapshot {
  snapshot_id: string
  asset_type: AssetResearchAssetType
  canonical_id: string
  identity_version: string
  position_context: AssetPositionContextValue
  long_quantity: string
  short_quantity: string
  as_of_at: string
  available_at: string
  expires_at?: string | null
  source_type: string
  account_connected: false
  content_hash: string
}

export interface AssetModelCard {
  registry_id: string
  model_name: string
  head_spec_hash: string
  owner: string
  evaluation_manifest_hash: string
  model_card_hash: string
  limitations: string[]
  failure_modes: string[]
}

export interface AssetResearchDecision {
  asset_type: AssetResearchAssetType
  market_view: 'BULLISH' | 'BEARISH' | 'NEUTRAL' | 'INDETERMINATE'
  normalized_direction: 'LONG' | 'SHORT' | 'NEUTRAL' | 'INDETERMINATE'
  position_context: AssetPositionContextValue
  horizon_code: string
  quality_status: 'ELIGIBLE' | 'DEGRADED' | 'REJECTED'
  recommendation: AssetResearchRecommendation
  actionability: AssetResearchActionability
  trade_intent: 'OPEN' | 'ADD' | 'REDUCE' | 'CLOSE' | 'KEEP' | 'NONE'
  confidence?: number | null
  reason_codes: string[]
  invalidation_conditions?: string[]
  asset_details?: Record<string, unknown> | null
  execution_disabled: true
}

export interface AssetResearchTask {
  task_id: string
  status: AssetResearchTaskStatus
  asset_type: AssetResearchAssetType
  canonical_id: string
  progress: number
  message?: string | null
  error_code?: string | null
  report_id?: string | null
  prediction_id?: string | null
  created_at: string
  started_at?: string | null
  completed_at?: string | null
}

export interface AssetResearchResult {
  task_id: string
  status: AssetResearchTaskStatus
  report_id?: string | null
  prediction_id?: string | null
  published_decision?: AssetResearchDecision | null
  term_forecasts?: PublicTermForecastItem[]
  report?: {
    meta?: Record<string, unknown>
    disclosure_mode?: 'STANDARD_PUBLIC' | 'RESEARCH_DISTRIBUTION_ONLY' | 'REGION_RESTRICTED'
    agent_pipeline?: AgentPipelineMetadata | null
    sections?: AssetResearchReportSection[]
    disclaimer?: string
  } | null
}

export interface AssetResearchReport {
  report_id: string
  task_id: string
  prediction_id?: string | null
  report: {
    meta?: Record<string, unknown>
    disclosure_mode?: 'STANDARD_PUBLIC' | 'RESEARCH_DISTRIBUTION_ONLY' | 'REGION_RESTRICTED'
    agent_pipeline?: AgentPipelineMetadata | null
    sections?: AssetResearchReportSection[]
    disclaimer?: string
    [key: string]: unknown
  }
  rendered_markdown: string
  content_hash: string
  created_at: string
}

export type AssetResearchExportFormat = 'MARKDOWN' | 'PDF'

export interface AssetResearchReportExport {
  export_id: string
  report_id: string
  format: AssetResearchExportFormat
  status: 'QUEUED' | 'SUCCEEDED' | 'FAILED'
  content_hash?: string | null
  error_code?: string | null
  download_url?: string | null
  created_at: string
  completed_at?: string | null
}

export type AssetResearchPublicationTargetType = 'KNOWLEDGE_BASE' | 'WORKSPACE'

export interface AssetResearchCreateReportPublication {
  target_type: AssetResearchPublicationTargetType
  target_ref: string
  title?: string
}

export interface AssetResearchReportPublication {
  publication_id: string
  report_id: string
  target_type: AssetResearchPublicationTargetType
  target_ref: string
  status: 'QUEUED' | 'SUCCEEDED' | 'FAILED'
  external_ref?: string | null
  content_hash?: string | null
  error_code?: string | null
  created_at: string
  completed_at?: string | null
}

export interface AssetResearchSignalHistoryItem {
  prediction_id: string
  owner_scope: 'USER' | 'PUBLIC_SHADOW'
  asset_type: AssetResearchAssetType
  canonical_id: string
  as_of_at: string
  horizon_code: string
  actionability: AssetResearchActionability
  quality_status: 'ELIGIBLE' | 'DEGRADED' | 'REJECTED'
  published_decision: AssetResearchDecision
}

export interface AssetResearchSignalHistory {
  items: AssetResearchSignalHistoryItem[]
  next_cursor?: string | null
}

export interface AssetResearchSignalEvidence {
  prediction_id: string
  canonical_id: string
  asset_type: AssetResearchAssetType
  source: Record<string, unknown>
  source_snapshot_hash?: string | null
  license_tags: string[]
  versions: Record<string, string | null | undefined>
  reason_codes: string[]
}

export interface AssetResearchSignalSummary {
  asset_type: AssetResearchAssetType
  canonical_id: string
  head_spec_hash?: string | null
  available_head_spec_hashes: string[]
  cohort_selection_required: boolean
  total_generated_count: number
  excluded_prediction_count: number
  generated_count: number
  scorable_count: number
  actioned_generated_count: number
  actioned_scorable_count: number
  actioned_success_count: number
  actioned_success_rate?: number | null
  coverage_rate?: number | null
  maturity_rate?: number | null
  brier_score?: number | null
  brier_skill_score?: number | null
  average_net_return?: number | null
  max_drawdown?: number | null
  calibration_bins: Array<{
    lower_bound: number
    upper_bound: number
    sample_count: number
    mean_confidence: number
    observed_frequency: number
  }>
  action_breakdown: Array<Record<string, unknown>>
}

export interface AssetResearchCreateTask {
  asset_type: AssetResearchAssetType
  canonical_id: string
  horizon_code?: string
  position_context?: AssetPositionContextValue
  position_context_snapshot_id?: string | null
  request_options?: Record<string, unknown>
}

function idempotencyConfig(idempotencyKey?: string) {
  return idempotencyKey ? { headers: { 'Idempotency-Key': idempotencyKey } } : undefined
}

export const assetResearchApi = {
  getCapabilities() {
    return api.get<AssetResearchCapabilities>('/asset-research/capabilities')
  },
  searchInstruments(
    assetType: AssetResearchAssetType,
    query: string,
    limit = 20,
    identityLevel?: InstrumentIdentity['identity_level'],
  ) {
    return api.get<InstrumentSearchResponse>('/asset-research/instruments/search', {
      params: {
        asset_type: assetType,
        query,
        limit,
        ...(identityLevel ? { identity_level: identityLevel } : {}),
      },
    })
  },
  resolveInstrument(data: {
    asset_type: AssetResearchAssetType
    query: string
    venue?: string
    canonical_id?: string
    identity_level?: InstrumentIdentity['identity_level']
  }) {
    return api.post<InstrumentIdentity>('/asset-research/instruments/resolve', data)
  },
  createPositionContext(data: PositionContextCreatePayload, idempotencyKey?: string) {
    return api.post<PositionContextSnapshot>(
      '/asset-research/position-contexts',
      data,
      idempotencyConfig(idempotencyKey),
    )
  },
  getPositionContext(snapshotId: string) {
    return api.get<PositionContextSnapshot>(`/asset-research/position-contexts/${snapshotId}`)
  },
  getPredictionModelCards(predictionId: string) {
    return api.get<AssetModelCard[]>(`/asset-research/predictions/${predictionId}/model-cards`)
  },
  getPredictionTermForecasts(predictionId: string) {
    return api.get<PublicTermForecastItem[]>(`/asset-research/predictions/${predictionId}/term-forecasts`)
  },
  getPredictionReferenceSeries(
    predictionId: string,
    params?: { cutoff_at?: string; limit?: number },
  ) {
    return api.get<AssetReferenceSeriesResponse>(
      `/asset-research/predictions/${predictionId}/reference-series`,
      params ? { params } : undefined,
    )
  },
  createTask(data: AssetResearchCreateTask, idempotencyKey?: string) {
    return api.post<AssetResearchTask>('/asset-research/tasks', data, idempotencyConfig(idempotencyKey))
  },
  getTask(taskId: string) {
    return api.get<AssetResearchTask>(`/asset-research/tasks/${taskId}`)
  },
  getTaskResult(taskId: string) {
    return api.get<AssetResearchResult>(`/asset-research/tasks/${taskId}/result`)
  },
  cancelTask(taskId: string) {
    return api.post<AssetResearchTask>(`/asset-research/tasks/${taskId}/cancel`)
  },
  retryTask(taskId: string) {
    return api.post<AssetResearchTask>(`/asset-research/tasks/${taskId}/retry`)
  },
  getSignalHistory(assetType: AssetResearchAssetType, canonicalId: string, limit = 30) {
    return api.get<AssetResearchSignalHistory>('/asset-research/signals', {
      params: { asset_type: assetType, canonical_id: canonicalId, limit },
    })
  },
  getSignalEvidence(predictionId: string) {
    return api.get<AssetResearchSignalEvidence>(`/asset-research/signals/${predictionId}/evidence`)
  },
  getSignalSummary(
    assetType: AssetResearchAssetType,
    canonicalId: string,
    headSpecHash?: string,
  ) {
    return api.get<AssetResearchSignalSummary>('/asset-research/signals/summary', {
      params: {
        asset_type: assetType,
        canonical_id: canonicalId,
        ...(headSpecHash ? { head_spec_hash: headSpecHash } : {}),
      },
    })
  },
  getLatestReport(assetType: AssetResearchAssetType, canonicalId: string) {
    return api.get<AssetResearchReport | null>('/asset-research/reports/latest', {
      params: { asset_type: assetType, canonical_id: canonicalId },
    })
  },
  getReport(reportId: string) {
    return api.get<AssetResearchReport>(`/asset-research/reports/${reportId}`)
  },
  createReportExport(
    reportId: string,
    format: AssetResearchExportFormat,
    idempotencyKey?: string,
  ) {
    return api.post<AssetResearchReportExport>(
      `/asset-research/reports/${reportId}/exports`,
      { format },
      idempotencyConfig(idempotencyKey),
    )
  },
  createReportPublication(
    reportId: string,
    data: AssetResearchCreateReportPublication,
    idempotencyKey?: string,
  ) {
    return api.post<AssetResearchReportPublication>(
      `/asset-research/reports/${reportId}/publications`,
      data,
      idempotencyConfig(idempotencyKey),
    )
  },
  getReportPublication(publicationId: string) {
    return api.get<AssetResearchReportPublication>(`/asset-research/publications/${publicationId}`)
  },
  downloadReportExport(downloadUrl: string) {
    const relativeUrl = downloadUrl.replace(/^\/api\/v1(?=\/)/, '')
    return api.get<Blob>(relativeUrl, { responseType: 'blob' })
  },
}
