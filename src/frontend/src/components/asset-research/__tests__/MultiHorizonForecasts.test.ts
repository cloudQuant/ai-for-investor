import { flushPromises, mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'

import type {
  AssetReferenceSeriesResponse,
  PublicTermForecastItem,
} from '@/api/assetResearch'
import CalibrationReliabilityBadge from '@/components/asset-research/CalibrationReliabilityBadge.vue'
import MultiHorizonProbMatrix from '@/components/asset-research/MultiHorizonProbMatrix.vue'
import PriceFanChart from '@/components/asset-research/PriceFanChart.vue'
import { elStubs } from '@/test/stubs'
import AssetAnalysisPage from '@/views/investment/AssetAnalysisPage.vue'

const apiMocks = vi.hoisted(() => ({
  getCapabilities: vi.fn(),
  searchInstruments: vi.fn(),
  resolveInstrument: vi.fn(),
  createTask: vi.fn(),
  getTask: vi.fn(),
  getTaskResult: vi.fn(),
  cancelTask: vi.fn(),
  retryTask: vi.fn(),
  getSignalHistory: vi.fn(),
  getSignalSummary: vi.fn(),
  getSignalEvidence: vi.fn(),
  getPredictionModelCards: vi.fn(),
  getPredictionTermForecasts: vi.fn(),
  getPredictionReferenceSeries: vi.fn(),
  createPositionContext: vi.fn(),
  getPositionContext: vi.fn(),
  createReportExport: vi.fn(),
  createReportPublication: vi.fn(),
  downloadReportExport: vi.fn(),
}))

vi.mock('@/api/assetResearch', () => ({
  assetResearchApi: apiMocks,
}))

vi.mock('@/api/knowledgeBase', () => ({
  knowledgeBaseApi: { list: vi.fn().mockResolvedValue({ total: 0, items: [], skip: 0, limit: 100 }) },
}))

function buildBondSixHorizonForecasts(): PublicTermForecastItem[] {
  const horizons = ['1d', '7d', '30d', '90d', '180d', '365d'] as const
  return horizons.map((h, idx) => {
    const isConeOnly = h === '180d' || h === '365d'
    const isCapped = h === '365d'
    return {
      horizon_code: h,
      requested_horizon_code: h,
      effective_horizon_code: isCapped ? 'EXPIRY_CAPPED_240D' : h,
      primary_metric_code: 'bond.dirty_total_return_ratio',
      unit: 'ratio',
      return_basis: 'dirty_total_return_equiv',
      price_basis: 'dirty_total_return_equiv_cny',
      currency: 'CNY',
      base_reference_value: '102.50',
      neutral_band_tau: '0.0015',
      cost_rate_assumed: '0.0012',
      up_probability: isConeOnly ? null : 0.46,
      flat_probability: isConeOnly ? null : 0.22,
      down_probability: isConeOnly ? null : 0.32,
      gross_up_probability: isConeOnly ? null : 0.52,
      return_quantiles: {
        p10: -0.008 * (idx + 1),
        p25: -0.003 * (idx + 1),
        p50: 0.002 * (idx + 1),
        p75: 0.007 * (idx + 1),
        p90: 0.012 * (idx + 1),
      },
      price_quantiles: {
        p10: 102.5 * (1 - 0.008 * (idx + 1)),
        p25: 102.5 * (1 - 0.003 * (idx + 1)),
        p50: 102.5 * (1 + 0.002 * (idx + 1)),
        p75: 102.5 * (1 + 0.007 * (idx + 1)),
        p90: 102.5 * (1 + 0.012 * (idx + 1)),
      },
      n_eff: isConeOnly ? 6.0 : 34.5,
      disclosure_tier: isConeOnly ? 'SCENARIO_CONE_ONLY' : 'OOF_CALIBRATED',
      maturity_at: `2026-08-0${Math.min(idx + 2, 9)}T09:00:00Z`,
      maturity_reason: isCapped ? 'EXPIRY_CAPPED' : 'HORIZON_REACHED',
      calendar_code: 'IB_CN_BOND',
      calendar_version: 'GOV_2026_V1',
      head_spec_hash: 'e'.repeat(64),
      head_lineage: 'v2_stable',
      model_version: 'term-cone-canonical-v2',
      calibration_version: 'identity-prior-v2',
      reason_codes: [],
      auxiliary_projections: [
        {
          metric_code: 'bond.ytm_change_bps',
          unit: 'bps',
          base_value: '230.0',
          point_estimate: -4.5 * (idx + 1),
          quantiles: {
            p10: -18.0 * (idx + 1),
            p25: -10.5 * (idx + 1),
            p50: -4.5 * (idx + 1),
            p75: 3.0 * (idx + 1),
            p90: 11.0 * (idx + 1),
          },
          outcome_kind: 'bond.ytm_change_bps',
          reason_codes: [],
        },
      ],
    }
  })
}

function buildReferenceSeries(): AssetReferenceSeriesResponse {
  return {
    prediction_id: 'pred-bond-1',
    asset_type: 'bond',
    canonical_id: 'bond:IB:240011:CNY',
    cutoff_at: '2026-07-01T09:00:00Z',
    primary_metric_code: 'bond.dirty_total_return_ratio',
    price_basis: 'dirty_total_return_equiv_cny',
    currency: 'CNY',
    price_convention: null,
    points: [
      {
        observed_at: '2026-06-29T09:00:00Z',
        value: 102.1,
        auxiliary_values: { 'bond.ytm_bps': 236.0 },
      },
      {
        observed_at: '2026-06-30T09:00:00Z',
        value: 102.3,
        auxiliary_values: { 'bond.ytm_bps': 233.0 },
      },
      {
        observed_at: '2026-07-01T09:00:00Z',
        value: 102.5,
        auxiliary_values: { 'bond.ytm_bps': 230.0 },
      },
    ],
  }
}

describe('IT209-12 Multi-Horizon Probability Matrix, Dual-Axis Fan Chart & Reliability Badge', () => {
  it('renders 6 horizons, EXPIRY_CAPPED badge, and SCENARIO_CONE_ONLY probability-free cone view without fake 0%', () => {
    const forecasts = buildBondSixHorizonForecasts()
    const wrapper = mount(MultiHorizonProbMatrix, {
      props: { forecasts },
    })

    const rows = wrapper.findAll('tbody tr')
    expect(rows).toHaveLength(6)
    expect(wrapper.text()).toContain('bond.dirty_total_return_ratio')
    expect(wrapper.text()).toContain('46.0%')
    expect(wrapper.text()).toContain('52.0%')
    expect(wrapper.text()).toContain('EXPIRY_CAPPED_240D')
    expect(wrapper.text()).toContain('到期收益率变动 (bps)')

    // 180d & 365d are SCENARIO_CONE_ONLY -> must withhold directional odds instead of displaying 0.0%
    const row180 = wrapper.find('tr[data-horizon="180d"]')
    expect(row180.attributes('data-tier')).toBe('SCENARIO_CONE_ONLY')
    expect(row180.text()).toContain('仅展示参考区间锥')
    expect(row180.text()).not.toContain('0.0%')
  })

  it('renders REGION_RESTRICTED redaction notice and CalibrationReliabilityBadge across tiers', () => {
    const restricted = buildBondSixHorizonForecasts().map((item) => ({
      ...item,
      disclosure_tier: 'REGION_RESTRICTED' as const,
      up_probability: null,
      flat_probability: null,
      down_probability: null,
      gross_up_probability: null,
      return_quantiles: {},
      price_quantiles: {},
      auxiliary_projections: [],
    }))
    const matrix = mount(MultiHorizonProbMatrix, {
      props: { forecasts: restricted },
    })
    expect(matrix.text()).toContain('辖区合规')

    const badge = mount(CalibrationReliabilityBadge, {
      props: {
        tier: 'PROMOTED_SKILLFUL',
        nEff: 48.25,
        calibrationVersion: 'isotonic-v2',
        headSpecHash: '1234567890abcdef'.repeat(4),
      },
    })
    expect(badge.text()).toContain('48.3')
    expect(badge.text()).toContain('isotonic-v2')
    expect(badge.text()).toContain('12345678')
  })

  it('switches PriceFanChart across Price, Net Return (%), and Bond YTM (bps) axes and toggles accessible data table', async () => {
    const forecasts = buildBondSixHorizonForecasts()
    const series = buildReferenceSeries()
    const wrapper = mount(PriceFanChart, {
      props: {
        forecasts,
        referenceSeries: series,
        auxiliaryOptions: [
          {
            axisKey: 'aux:bond.ytm_change_bps',
            metricCode: 'bond.ytm_change_bps',
            unit: 'bps',
          },
        ],
        activeAxis: 'price',
        hasPriceQuantiles: true,
      },
    })

    const svg = wrapper.find('svg.fan-svg')
    expect(svg.exists()).toBe(true)
    expect(svg.attributes('role')).toBe('img')
    expect(svg.attributes('aria-label')).toContain('价格 / 估值')
    expect(wrapper.find('polyline.history-line').exists()).toBe(true)
    expect(wrapper.find('polygon.outer-fan-area').exists()).toBe(true)
    expect(wrapper.findAll('circle.marker-cone-only')).toHaveLength(2)

    // Switch to Bond YTM Change (bps) auxiliary axis
    const ytmBtn = wrapper.findAll('button.axis-btn').find((b) => b.text().includes('bps'))
    expect(ytmBtn).toBeDefined()
    await ytmBtn!.trigger('click')
    expect(wrapper.emitted('update:activeAxis')?.[0]).toEqual(['aux:bond.ytm_change_bps'])

    await wrapper.setProps({ activeAxis: 'aux:bond.ytm_change_bps' })
    expect(wrapper.find('svg.fan-svg').attributes('aria-label')).toContain('bps')

    // Accessible data table toggle
    const tableToggle = wrapper.find('button.table-toggle-btn')
    expect(tableToggle.attributes('aria-pressed')).toBe('false')
    expect(wrapper.find('table.fan-data-table').exists()).toBe(false)
    await tableToggle.trigger('click')
    expect(tableToggle.attributes('aria-pressed')).toBe('true')
    const table = wrapper.find('table.fan-data-table')
    expect(table.exists()).toBe(true)
    expect(table.text()).toContain('bps')
    expect(table.findAll('tbody tr')).toHaveLength(7) // 1 PIT anchor row + 6 horizons
  })

  it('lazy-loads MultiHorizonProbMatrix and PriceFanChart inside AssetAnalysisPage', async () => {
    const forecasts = buildBondSixHorizonForecasts()
    const series = buildReferenceSeries()

    apiMocks.getCapabilities.mockResolvedValue({
      execution_disabled: true,
      asset_types: [
        {
          asset_type: 'bond',
          research_enabled: true,
          short_open_research_allowed: false,
          reason_codes: [],
        },
      ],
    })
    apiMocks.searchInstruments.mockResolvedValue({
      asset_type: 'bond',
      items: [
        {
          asset_type: 'bond',
          identity_level: 'PRODUCT',
          symbol: '240011.IB',
          name: '24附息国债11',
          market: 'IB',
          canonical_id: 'bond:IB:240011:CNY',
          metadata_version: 'v1',
        },
      ],
    })
    apiMocks.resolveInstrument.mockResolvedValue({
      asset_type: 'bond',
      identity_level: 'PRODUCT',
      canonical_id: 'bond:IB:240011:CNY',
      display_symbol: '240011.IB',
      name: '24附息国债11',
      venue: 'IB',
      currency: 'CNY',
      timezone: 'Asia/Shanghai',
      identifier_type: 'BOND_CODE',
      identifier_value: '240011',
      metadata_version: 'v1',
      details: {},
    })
    apiMocks.createTask.mockResolvedValue({
      task_id: 'task-bond-1',
      status: 'QUEUED',
      asset_type: 'bond',
      canonical_id: 'bond:IB:240011:CNY',
      progress: 0,
      created_at: '2026-07-01T09:00:00Z',
    })
    apiMocks.getTask.mockResolvedValue({
      task_id: 'task-bond-1',
      status: 'SUCCEEDED',
      asset_type: 'bond',
      canonical_id: 'bond:IB:240011:CNY',
      progress: 100,
      prediction_id: 'pred-bond-1',
      report_id: 'rep-bond-1',
      created_at: '2026-07-01T09:00:00Z',
    })
    apiMocks.getTaskResult.mockResolvedValue({
      task_id: 'task-bond-1',
      status: 'SUCCEEDED',
      prediction_id: 'pred-bond-1',
      report_id: 'rep-bond-1',
      published_decision: {
        asset_type: 'bond',
        market_view: 'NEUTRAL',
        normalized_direction: 'NEUTRAL',
        position_context: 'UNKNOWN',
        horizon_code: '7d',
        quality_status: 'ELIGIBLE',
        recommendation: 'HOLD',
        actionability: 'RESEARCH_ONLY',
        trade_intent: 'NONE',
        reason_codes: [],
        execution_disabled: true,
      },
      term_forecasts: forecasts,
      report: null,
    })
    apiMocks.getPredictionTermForecasts.mockResolvedValue(forecasts)
    apiMocks.getPredictionReferenceSeries.mockResolvedValue(series)
    apiMocks.getPredictionModelCards.mockResolvedValue([])
    apiMocks.getSignalHistory.mockResolvedValue({ items: [], next_cursor: null })
    apiMocks.getSignalSummary.mockResolvedValue({
      asset_type: 'bond',
      canonical_id: 'bond:IB:240011:CNY',
      head_spec_hash: null,
      available_head_spec_hashes: [],
      cohort_selection_required: false,
      total_generated_count: 0,
      excluded_prediction_count: 0,
      generated_count: 0,
      scorable_count: 0,
      actioned_generated_count: 0,
      actioned_scorable_count: 0,
      actioned_success_count: 0,
      calibration_bins: [],
      action_breakdown: [],
    })
    apiMocks.getSignalEvidence.mockResolvedValue({
      prediction_id: 'pred-bond-1',
      canonical_id: 'bond:IB:240011:CNY',
      asset_type: 'bond',
      source: { source_id: 'fixture' },
      source_snapshot_hash: 'b'.repeat(64),
      license_tags: ['research-v1'],
      versions: {},
      reason_codes: [],
    })

    const wrapper = mount(AssetAnalysisPage, {
      props: { assetType: 'bond' },
      global: { stubs: elStubs },
    })
    await flushPromises()
    await wrapper.find('.instrument-input input').setValue('240011')
    await wrapper.findAll('button').find((b) => b.text().includes('搜索候选'))!.trigger('click')
    await flushPromises()
    await wrapper.findAll('button').find((b) => b.text().includes('确认 240011.IB'))!.trigger('click')
    await flushPromises()
    await wrapper.findAll('button').find((b) => b.text().includes('开始 债券研究'))!.trigger('click')
    await flushPromises()
    // Allow defineAsyncComponent dynamic imports to resolve
    await new Promise((resolve) => setTimeout(resolve, 30))
    await flushPromises()

    expect(apiMocks.getPredictionReferenceSeries).toHaveBeenCalledWith('pred-bond-1', { limit: 180 })
    expect(wrapper.find('.multi-horizon-matrix-panel').exists()).toBe(true)
    expect(wrapper.find('.price-fan-chart-panel').exists()).toBe(true)
    wrapper.unmount()
  })
})
