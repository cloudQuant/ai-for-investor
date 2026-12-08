import { flushPromises, mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import type { AgentPipelineMetadata, AssetResearchReportSection } from '@/api/assetResearch'
import AgentDebateTimeline from '@/components/asset-research/AgentDebateTimeline.vue'
import { buildStockAgentPipelineMetadata } from '@/components/asset-research/agentDebateHelpers'
import { elStubs } from '@/test/stubs'

const samplePipeline: AgentPipelineMetadata = {
  pipeline_version: 'v2-4stage',
  depth_tier: 'STANDARD',
  locale: 'zh-CN',
  verified_agent_section_count: 13,
  degraded_section_count: 1,
  wall_clock_timed_out: false,
  total_latency_ms: 342.6,
  debate_summary: {
    bond_bull_researcher: '票息保护垫充足，中短端骑乘收益具备相对吸引力。',
    bond_bear_researcher: '长端供给扰动尚未出清，久期暴露仍需保持审慎。',
  },
  degraded_sections: [
    {
      section_id: 'credit',
      stage_id: 'stage_1_domain_analysts',
      agent_id: 'bond_credit_covenant_analyst',
      degraded: true,
      fallback_reason_code: 'STAGE_TIMEOUT',
    },
  ],
  stages: [
    {
      stage_id: 'stage_1_domain_analysts',
      agent_id: 'bond_rates_curve_analyst',
      role_title: '利率曲线与骑乘分析师',
      status: 'SUCCEEDED',
      latency_ms: 112.4,
      error_code: null,
    },
    {
      stage_id: 'stage_1_domain_analysts',
      agent_id: 'bond_credit_covenant_analyst',
      role_title: '信用资质与条款分析师',
      status: 'TIMEOUT',
      latency_ms: 200.0,
      error_code: 'STAGE_TIMEOUT',
    },
    {
      stage_id: 'stage_2_debate',
      agent_id: 'bond_bull_researcher',
      role_title: '多头研究员',
      status: 'SUCCEEDED',
      latency_ms: 85.1,
      error_code: null,
    },
    {
      stage_id: 'stage_2_debate',
      agent_id: 'bond_bear_researcher',
      role_title: '空头研究员',
      status: 'SUCCEEDED',
      latency_ms: 82.9,
      error_code: null,
    },
    {
      stage_id: 'stage_3_risk_compliance',
      agent_id: 'bond_risk_method_officer',
      role_title: '校准与风险合规官',
      status: 'SUCCEEDED',
      latency_ms: 61.3,
      error_code: null,
    },
    {
      stage_id: 'stage_4_synthesis',
      agent_id: 'bond_chief_synthesizer',
      role_title: '首席债券研报综合员',
      status: 'SUCCEEDED',
      latency_ms: 74.2,
      error_code: null,
    },
  ],
}

const sampleSections: AssetResearchReportSection[] = [
  {
    section_id: 'scenarios',
    title: '牛/基准/熊总回报情景',
    markdown: '30d 全价总回报中枢 +2.40%，到期收益率变动 -12.5 bps。',
    evidence_ids: ['term_forecast:aaa111', 'auxiliary_projection:bbb222'],
    claims: [
      {
        claim_id: 'c_pri_1',
        claim_role: 'primary_forecast',
        metric_code: 'bond.dirty_total_return_ratio',
        horizon_code: '30d',
        quantile_key: 'p50',
        value: 0.024,
        unit: 'ratio',
        tolerance: 0.0001,
        canonical_id: 'bond:IB:240011:CNY',
        evidence_id: 'term_forecast:aaa111',
        stage_id: 'stage_4_synthesis',
        agent_id: 'bond_chief_synthesizer',
      },
      {
        claim_id: 'c_aux_1',
        claim_role: 'auxiliary_forecast',
        metric_code: 'bond.ytm_change_bps',
        horizon_code: '30d',
        quantile_key: 'p50',
        value: -12.5,
        unit: 'bps',
        tolerance: 0.05,
        canonical_id: 'bond:IB:240011:CNY',
        evidence_id: 'auxiliary_projection:bbb222',
        stage_id: 'stage_1_domain_analysts',
        agent_id: 'bond_rates_curve_analyst',
      },
    ],
  },
  {
    section_id: 'credit',
    title: '信用资质与偿付条款',
    markdown: '确定性模板回退章节。',
    evidence_ids: ['source_snapshot:ccc333'],
    claims: [],
  },
]

describe('AgentDebateTimeline', () => {
  it('renders 4-stage timeline, bull/bear debate, chapter degradation, and primary/auxiliary NumericClaim provenance popovers', async () => {
    const wrapper = mount(AgentDebateTimeline, {
      props: {
        pipeline: samplePipeline,
        sections: sampleSections,
      },
      global: { stubs: elStubs },
    })
    await flushPromises()

    expect(wrapper.find('.agent-debate-timeline').exists()).toBe(true)
    expect(wrapper.findAll('.stage-card')).toHaveLength(4)
    expect(wrapper.text()).toContain('利率曲线与骑乘分析师')
    expect(wrapper.text()).toContain('票息保护垫充足')
    expect(wrapper.text()).toContain('长端供给扰动尚未出清')
    expect(wrapper.text()).toContain('信用资质与偿付条款')
    expect(wrapper.text()).toContain('STAGE_TIMEOUT')
    expect(wrapper.text()).not.toMatch(/立即下单|一键买入|开通实盘/)

    const claimChips = wrapper.findAll('.claim-chip')
    expect(claimChips).toHaveLength(2)
    expect(claimChips[0].text()).toContain('+2.40%')
    expect(claimChips[0].text()).toContain('ratio')
    expect(claimChips[1].text()).toContain('-12.5 bps')

    await claimChips[1].trigger('click')
    await flushPromises()

    const popover = wrapper.find('.claim-provenance-popover')
    expect(popover.exists()).toBe(true)
    expect(popover.text()).toContain('bond.ytm_change_bps')
    expect(popover.text()).toContain('bps')
    expect(popover.text()).toContain('30d')
    expect(popover.text()).toContain('bond_rates_curve_analyst')
    expect(popover.text()).toContain('auxiliary_projection:bbb222')

    await wrapper.find('.popover-close').trigger('click')
    await flushPromises()
    expect(wrapper.find('.claim-provenance-popover').exists()).toBe(false)
  })

  it('normalizes StockAnalysisReport tradingagents_compat into 4-stage pipeline metadata', () => {
    const normalized = buildStockAgentPipelineMetadata({
      meta: { symbol: '600519.SH', research_depth: '深度' },
      sections: [{ id: 'tech', title: '技术面', summary: '区间震荡', findings: [] }],
      tradingagents_compat: {
        market_report: '技术面中性',
        fundamentals_report: '现金流稳健',
        bull_researcher: '高端龙头护城河稳固',
        bear_researcher: '估值分位处于中枢偏上',
        risk_management_decision: '建议保持审慎观察',
        final_trade_decision: '综合维持中性观察',
      },
      ai_stage_generation: {
        enabled: true,
        locale: 'zh-CN',
        stages: {
          market: { status: 'SUCCEEDED', latency_ms: 95 },
          bull_researcher: { status: 'SUCCEEDED', latency_ms: 110 },
          bear_researcher: { status: 'SUCCEEDED', latency_ms: 105 },
        },
      },
    })

    expect(normalized).not.toBeNull()
    expect(normalized!.depth_tier).toBe('DEEP')
    expect(normalized!.debate_summary?.equity_bull_researcher).toContain('高端龙头护城河稳固')
    expect(normalized!.debate_summary?.equity_bear_researcher).toContain('估值分位处于中枢偏上')
    expect(normalized!.stages.map((s) => s.stage_id)).toEqual(
      expect.arrayContaining([
        'stage_1_domain_analysts',
        'stage_2_debate',
        'stage_3_risk_compliance',
        'stage_4_synthesis',
      ]),
    )
  })
})
