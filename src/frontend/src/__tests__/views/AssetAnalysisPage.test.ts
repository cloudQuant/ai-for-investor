import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type {
  AssetResearchAssetType,
  AssetResearchCapabilities,
  AssetResearchTask,
  InstrumentIdentity,
  InstrumentSearchResponse,
} from '@/api/assetResearch'
import { elStubs } from '@/test/stubs'
import AssetAnalysisPage from '@/views/investment/AssetAnalysisPage.vue'

const mocks = vi.hoisted(() => ({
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
  createPositionContext: vi.fn(),
  getPositionContext: vi.fn(),
  createReportExport: vi.fn(),
  createReportPublication: vi.fn(),
  downloadReportExport: vi.fn(),
}))

const knowledgeBaseMocks = vi.hoisted(() => ({
  list: vi.fn(),
}))

vi.mock('@/api/assetResearch', () => ({
  assetResearchApi: mocks,
}))

vi.mock('@/api/knowledgeBase', () => ({
  knowledgeBaseApi: knowledgeBaseMocks,
}))

function mountPage(assetType = 'futures') {
  return mount(AssetAnalysisPage, {
    props: { assetType },
    global: { stubs: elStubs },
  })
}

function deferred<T>() {
  let resolve!: (value: T) => void
  const promise = new Promise<T>((nextResolve) => {
    resolve = nextResolve
  })
  return { promise, resolve }
}

describe('AssetAnalysisPage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mocks.getCapabilities.mockResolvedValue({
      execution_disabled: true,
      asset_types: [
        {
          asset_type: 'futures',
          research_enabled: true,
          short_open_research_allowed: false,
          reason_codes: [],
        },
      ],
    })
    mocks.resolveInstrument.mockResolvedValue({
      asset_type: 'futures',
      identity_level: 'CONTRACT',
      canonical_id: 'futures:CFFEX:IF2609:CNY',
      display_symbol: 'IF2609',
      name: '沪深300股指期货2609',
      timezone: 'Asia/Shanghai',
      identifier_type: 'CONTRACT',
      identifier_value: 'IF2609',
      metadata_version: 'v1',
      details: {},
    })
    mocks.searchInstruments.mockResolvedValue({
      asset_type: 'futures',
      items: [
        {
          asset_type: 'futures',
          identity_level: 'CONTRACT',
          symbol: 'IF2609',
          name: '沪深300股指期货2609',
          market: 'CFFEX',
          canonical_id: 'futures:CFFEX:IF2609:CNY',
          metadata_version: 'v1',
        },
      ],
    })
    mocks.createTask.mockResolvedValue({
      task_id: 'task-1',
      status: 'QUEUED',
      asset_type: 'futures',
      canonical_id: 'futures:CFFEX:IF2609:CNY',
      progress: 0,
      created_at: '2026-08-01T10:00:00Z',
    })
    mocks.getTask.mockResolvedValue({
      task_id: 'task-1',
      status: 'SUCCEEDED',
      asset_type: 'futures',
      canonical_id: 'futures:CFFEX:IF2609:CNY',
      progress: 100,
      report_id: 'report-1',
      prediction_id: 'prediction-1',
      created_at: '2026-08-01T10:00:00Z',
    })
    mocks.getTaskResult.mockResolvedValue({
      task_id: 'task-1',
      status: 'SUCCEEDED',
      report_id: 'report-1',
      prediction_id: 'prediction-1',
      published_decision: {
        asset_type: 'futures',
        market_view: 'NEUTRAL',
        normalized_direction: 'NEUTRAL',
        position_context: 'UNKNOWN',
        horizon_code: 'standard',
        quality_status: 'ELIGIBLE',
        recommendation: 'HOLD',
        actionability: 'RESEARCH_ONLY',
        trade_intent: 'NONE',
        reason_codes: ['MODEL_NOT_PROMOTED'],
        invalidation_conditions: ['合约流动性显著恶化'],
        execution_disabled: true,
      },
      report: {
        sections: [
          {
            section_id: 'futures',
            title: '合约研究',
            markdown: '结论：谨慎观察。',
            evidence_ids: ['source_snapshot', 'futures:contract_mapping'],
          },
        ],
        disclaimer: '仅用于研究。',
      },
    })
    mocks.getSignalHistory.mockResolvedValue({ items: [], next_cursor: null })
    mocks.getSignalEvidence.mockResolvedValue({
      prediction_id: 'prediction-1',
      canonical_id: 'futures:CFFEX:IF2609:CNY',
      asset_type: 'futures',
      source: {
        source_id: 'fixture-source',
        license_status: 'RESEARCH_APPROVED',
        capabilities: ['price', 'contract_calendar'],
      },
      source_snapshot_hash: 'a'.repeat(64),
      license_tags: ['research-only'],
      versions: {
        feature_version: 'fixture-feature-v1',
        model_version: 'fixture-model-v1',
      },
      reason_codes: ['COMMON.MODEL_NOT_PROMOTED'],
    })
    mocks.createPositionContext.mockImplementation(async (payload: Record<string, unknown>) => ({
      snapshot_id: 'pos-snapshot-1',
      canonical_id: String(payload.canonical_id ?? ''),
      position_context: payload.position_context,
      long_quantity: String(payload.long_quantity ?? '0'),
      short_quantity: String(payload.short_quantity ?? '0'),
      as_of_at: String(payload.as_of_at ?? '2026-08-01T10:00:00Z'),
      expires_at: String(payload.expires_at ?? '2026-08-02T10:00:00Z'),
      source: 'MANUAL_USER_DECLARED',
    }))
    mocks.getPositionContext.mockResolvedValue(null)
    mocks.getPredictionModelCards.mockResolvedValue([])
    knowledgeBaseMocks.list.mockResolvedValue({
      total: 1,
      items: [
        {
          id: 'knowledge-base-1',
          owner_id: 'user-1',
          name: '我的投研知识库',
          document_count: 0,
          is_public: false,
          created_at: '2026-08-01T10:00:00Z',
          updated_at: '2026-08-01T10:00:00Z',
        },
      ],
      skip: 0,
      limit: 100,
    })
    mocks.createReportPublication.mockResolvedValue({
      publication_id: 'publication-1',
      report_id: 'report-1',
      target_type: 'KNOWLEDGE_BASE',
      target_ref: 'knowledge-base-1',
      status: 'SUCCEEDED',
      created_at: '2026-08-01T10:00:00Z',
      completed_at: '2026-08-01T10:00:01Z',
    })
    mocks.getSignalSummary.mockResolvedValue({
      asset_type: 'futures',
      canonical_id: 'futures:CFFEX:IF2609:CNY',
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
      actioned_success_rate: null,
      coverage_rate: null,
      maturity_rate: null,
      brier_score: null,
      brier_skill_score: null,
      average_net_return: null,
      max_drawdown: null,
      calibration_bins: [],
      action_breakdown: [],
    })
  })

  it('requires an explicit candidate confirmation before creating research, then displays only the published decision', async () => {
    const wrapper = mountPage()
    await flushPromises()
    await wrapper.find('.instrument-input input').setValue('IF2609')
    const searchButton = wrapper.findAll('button').find((button) => button.text().includes('搜索候选'))
    expect(searchButton).toBeDefined()
    await searchButton!.trigger('click')
    await flushPromises()

    expect(mocks.searchInstruments).toHaveBeenCalledWith('futures', 'IF2609', 20)
    expect(mocks.resolveInstrument).not.toHaveBeenCalled()
    expect(mocks.createTask).not.toHaveBeenCalled()

    const candidateButton = wrapper.findAll('button').find((button) => button.text().includes('确认 IF2609'))
    expect(candidateButton).toBeDefined()
    await candidateButton!.trigger('click')
    await flushPromises()

    expect(mocks.resolveInstrument).toHaveBeenCalledWith({
      asset_type: 'futures',
      query: 'IF2609',
      venue: 'CFFEX',
      canonical_id: 'futures:CFFEX:IF2609:CNY',
      identity_level: 'CONTRACT',
    })
    expect(mocks.createTask).not.toHaveBeenCalled()

    const submitButton = wrapper.findAll('button').find((button) => button.text().includes('开始 期货研究'))
    expect(submitButton).toBeDefined()
    await submitButton!.trigger('click')
    await flushPromises()

    expect(mocks.createTask).toHaveBeenCalledWith(
      expect.objectContaining({
        asset_type: 'futures',
        canonical_id: 'futures:CFFEX:IF2609:CNY',
        position_context: 'UNKNOWN',
      }),
      expect.any(String),
    )
    expect(wrapper.text()).toContain('AI期货')
    expect(wrapper.text()).toContain('持有')
    expect(wrapper.text()).toContain('规范方向')
    expect(wrapper.text()).toContain('持仓上下文')
    expect(wrapper.text()).toContain('执行状态')
    expect(wrapper.text()).toContain('已禁用')
    expect(wrapper.text()).toContain('失效条件')
    expect(wrapper.text()).toContain('合约流动性显著恶化')
    expect(wrapper.text()).toContain('研究用途，不能直接下单')
    expect(wrapper.text()).toContain('预测成绩单')
    expect(wrapper.text()).toContain('Brier 分数')
    expect(wrapper.text()).toContain('平均净收益')
    expect(wrapper.text()).toContain('最大回撤')
    expect(wrapper.text()).toContain('历史预测')
    expect(mocks.getSignalEvidence).toHaveBeenCalledWith('prediction-1')
    expect(wrapper.text()).toContain('公开证据清单')
    expect(wrapper.text()).toContain('fixture-source')
    expect(wrapper.text()).toContain('source_snapshot')
    expect(wrapper.text()).toContain('候选决策始终不向前端公开')
    expect(wrapper.text()).not.toContain('prediction_heads')
  })

  it('uses the identity level declared by an approved fund candidate instead of a page default', async () => {
    mocks.getCapabilities.mockResolvedValue({
      execution_disabled: true,
      asset_types: [
        {
          asset_type: 'fund',
          research_enabled: true,
          short_open_research_allowed: false,
          reason_codes: [],
        },
      ],
    })
    mocks.searchInstruments.mockResolvedValue({
      asset_type: 'fund',
      items: [
        {
          asset_type: 'fund',
          symbol: '000001',
          name: '示例基金 A 类',
          canonical_id: 'fund:share_class:CN:000001:A:CNY',
          metadata_version: 'fund-v1',
          identity_level: 'PRODUCT',
        },
      ],
    })
    mocks.resolveInstrument.mockResolvedValue({
      asset_type: 'fund',
      identity_level: 'PRODUCT',
      canonical_id: 'fund:share_class:CN:000001:A:CNY',
      display_symbol: '000001',
      name: '示例基金 A 类',
      timezone: 'Asia/Shanghai',
      identifier_type: 'FUND_CODE',
      identifier_value: '000001',
      metadata_version: 'fund-v1',
      details: {},
    })

    const wrapper = mountPage('fund')
    await flushPromises()
    await wrapper.find('.instrument-input input').setValue('000001')
    const searchButton = wrapper.findAll('button').find((button) => button.text().includes('搜索候选'))
    expect(searchButton).toBeDefined()
    await searchButton!.trigger('click')
    await flushPromises()

    expect(mocks.searchInstruments).toHaveBeenCalledWith('fund', '000001', 20)

    const candidateButton = wrapper.findAll('button').find((button) => button.text().includes('确认 000001'))
    expect(candidateButton).toBeDefined()
    await candidateButton!.trigger('click')
    await flushPromises()

    expect(mocks.resolveInstrument).toHaveBeenCalledWith({
      asset_type: 'fund',
      query: '000001',
      venue: undefined,
      canonical_id: 'fund:share_class:CN:000001:A:CNY',
      identity_level: 'PRODUCT',
    })
  })

  it('clears a completed asset result before rendering another asset type', async () => {
    const wrapper = mountPage()
    await flushPromises()
    await wrapper.find('.instrument-input input').setValue('IF2609')
    const searchButton = wrapper.findAll('button').find((button) => button.text().includes('搜索候选'))
    await searchButton!.trigger('click')
    await flushPromises()
    const candidateButton = wrapper.findAll('button').find((button) => button.text().includes('确认 IF2609'))
    await candidateButton!.trigger('click')
    await flushPromises()
    const submitButton = wrapper.findAll('button').find((button) => button.text().includes('开始 期货研究'))
    await submitButton!.trigger('click')
    await flushPromises()

    expect(wrapper.find('.decision-panel').exists()).toBe(true)
    expect(wrapper.find('.report-panel').exists()).toBe(true)
    await wrapper.setProps({ assetType: 'option' })
    await flushPromises()

    expect(wrapper.text()).toContain('AI期权')
    expect(wrapper.find('.decision-panel').exists()).toBe(false)
    expect(wrapper.find('.report-panel').exists()).toBe(false)
  })

  it('saves only a published report to a selected caller knowledge base', async () => {
    const wrapper = mountPage()
    await flushPromises()
    await wrapper.find('.instrument-input input').setValue('IF2609')
    const searchButton = wrapper.findAll('button').find((button) => button.text().includes('搜索候选'))
    await searchButton!.trigger('click')
    await flushPromises()
    const candidateButton = wrapper.findAll('button').find((button) => button.text().includes('确认 IF2609'))
    await candidateButton!.trigger('click')
    await flushPromises()
    const submitButton = wrapper.findAll('button').find((button) => button.text().includes('开始 期货研究'))
    await submitButton!.trigger('click')
    await flushPromises()

    const saveButton = wrapper.findAll('button').find((button) => button.text().includes('保存到知识库'))
    expect(saveButton).toBeDefined()
    await saveButton!.trigger('click')
    await flushPromises()

    expect(knowledgeBaseMocks.list).toHaveBeenCalledWith({ limit: 100 })
    expect(wrapper.text()).toContain('仅保存已发布研究结论')
    expect((wrapper.find('.knowledge-base-select').element as HTMLSelectElement).value).toBe('knowledge-base-1')
    await wrapper.find('.publication-title .el-input').setValue('期货研究归档')
    const confirmButton = wrapper.findAll('button').find((button) => button.text().includes('确认保存'))
    expect(confirmButton).toBeDefined()
    await confirmButton!.trigger('click')
    await flushPromises()

    expect(mocks.createReportPublication).toHaveBeenCalledWith(
      'report-1',
      {
        target_type: 'KNOWLEDGE_BASE',
        target_ref: 'knowledge-base-1',
        title: '期货研究归档',
      },
      expect.any(String),
    )
    expect(wrapper.text()).toContain('已保存到知识库；保存的是已发布研究结论。')
  })

  it('changes the requirements and copy for an option rather than reusing futures terminology', async () => {
    const wrapper = mountPage('option')
    await flushPromises()

    expect(wrapper.text()).toContain('AI期权')
    expect(wrapper.text()).toContain('完整期权链、合约条款与标的行情')
    expect(wrapper.text()).toContain('到期日、行权价与看涨/看跌')
    expect(wrapper.text()).not.toContain('展期与基差')
  })

  it('keeps the crypto research page free of trade, account, and marketing controls', async () => {
    const wrapper = mountPage('crypto')
    await flushPromises()

    expect(wrapper.text()).toContain('研究用途，不能直接下单')
    expect(wrapper.findAll('a')).toHaveLength(0)
    expect(wrapper.text()).not.toMatch(/交易链接|连接账户|开通账户|立即交易|去交易/)
    expect(wrapper.findAll('button').map((button) => button.text())).not.toEqual(
      expect.arrayContaining([
        expect.stringMatching(/下单|买入|卖出|交易|账户/),
      ]),
    )
  })

  it('labels public shadow history instead of presenting it as the caller\'s own research', async () => {
    mocks.getSignalHistory.mockResolvedValue({
      items: [
        {
          prediction_id: 'public-shadow-1',
          owner_scope: 'PUBLIC_SHADOW',
          asset_type: 'futures',
          canonical_id: 'futures:CFFEX:IF2609:CNY',
          as_of_at: '2026-08-01T10:00:00Z',
          horizon_code: 'standard',
          actionability: 'RESEARCH_ONLY',
          quality_status: 'ELIGIBLE',
          published_decision: { recommendation: 'HOLD' },
        },
      ],
      next_cursor: null,
    })
    const wrapper = mountPage()
    await flushPromises()
    await wrapper.find('.instrument-input input').setValue('IF2609')
    const searchButton = wrapper.findAll('button').find((button) => button.text().includes('搜索候选'))
    await searchButton!.trigger('click')
    await flushPromises()
    const candidateButton = wrapper.findAll('button').find((button) => button.text().includes('确认 IF2609'))
    await candidateButton!.trigger('click')
    await flushPromises()

    expect(wrapper.text()).toContain('公共影子')
    expect(wrapper.text()).not.toContain('我的研究')
  })

  it('shows independent failure states for history and scorecard instead of presenting failed requests as empty data', async () => {
    mocks.getSignalHistory.mockRejectedValue(new Error('历史接口超时'))
    mocks.getSignalSummary.mockRejectedValue(new Error('成绩单接口超时'))
    const wrapper = mountPage()
    await flushPromises()
    await wrapper.find('.instrument-input input').setValue('IF2609')
    const searchButton = wrapper.findAll('button').find((button) => button.text().includes('搜索候选'))
    await searchButton!.trigger('click')
    await flushPromises()
    const candidateButton = wrapper.findAll('button').find((button) => button.text().includes('确认 IF2609'))
    await candidateButton!.trigger('click')
    await flushPromises()

    expect(wrapper.find('.history-panel').text()).toContain('无法读取历史预测：历史接口超时')
    expect(wrapper.find('.history-panel').text()).not.toContain('尚无已发布的历史预测。')
    expect(wrapper.find('.scorecard-panel').text()).toContain('无法读取预测成绩单：成绩单接口超时')
    expect(wrapper.find('.scorecard-panel').text()).not.toContain('确认标的后，将显示这个资产的历史评分覆盖率与成熟度。')
  })

  it('keeps a published decision visible and explains when secondary report rendering failed', async () => {
    mocks.getTask.mockResolvedValue({
      task_id: 'task-1',
      status: 'SUCCEEDED',
      asset_type: 'futures',
      canonical_id: 'futures:CFFEX:IF2609:CNY',
      progress: 100,
      error_code: 'REPORT_RENDER_FAILED',
      prediction_id: 'prediction-1',
      created_at: '2026-08-01T10:00:00Z',
    })
    mocks.getTaskResult.mockResolvedValue({
      task_id: 'task-1',
      status: 'SUCCEEDED',
      prediction_id: 'prediction-1',
      published_decision: {
        asset_type: 'futures',
        market_view: 'NEUTRAL',
        normalized_direction: 'NEUTRAL',
        position_context: 'UNKNOWN',
        horizon_code: 'standard',
        quality_status: 'ELIGIBLE',
        recommendation: 'HOLD',
        actionability: 'RESEARCH_ONLY',
        trade_intent: 'NONE',
        reason_codes: ['MODEL_NOT_PROMOTED'],
        invalidation_conditions: [],
        execution_disabled: true,
      },
      report: null,
    })
    const wrapper = mountPage()
    await flushPromises()
    await wrapper.find('.instrument-input input').setValue('IF2609')
    const searchButton = wrapper.findAll('button').find((button) => button.text().includes('搜索候选'))
    await searchButton!.trigger('click')
    await flushPromises()
    const candidateButton = wrapper.findAll('button').find((button) => button.text().includes('确认 IF2609'))
    await candidateButton!.trigger('click')
    await flushPromises()
    const submitButton = wrapper.findAll('button').find((button) => button.text().includes('开始 期货研究'))
    await submitButton!.trigger('click')
    await flushPromises()

    expect(wrapper.find('.decision-panel').exists()).toBe(true)
    expect(wrapper.find('.report-panel').text()).toContain('研报正文暂不可用')
    expect(wrapper.find('.report-panel').text()).toContain('已发布结构化结论仍可查看')
  })

  it('keeps task submission closed when the server has no approved source capability', async () => {
    mocks.getCapabilities.mockResolvedValue({
      execution_disabled: true,
      asset_types: [
        {
          asset_type: 'futures',
          research_enabled: false,
          availability_reason: 'SOURCE_CAPABILITY_UNAVAILABLE',
          short_open_research_allowed: false,
          reason_codes: [],
        },
      ],
    })
    const wrapper = mountPage()
    await flushPromises()
    await wrapper.find('.instrument-input input').setValue('IF2609')
    const submitButton = wrapper.findAll('button').find((button) => button.text().includes('开始 期货研究'))

    expect(wrapper.text()).toContain('当前尚无获批的数据源')
    await submitButton?.trigger('click')
    expect(mocks.resolveInstrument).not.toHaveBeenCalled()
  })

  it('keeps task submission closed when a source is approved but no master identity is available', async () => {
    mocks.getCapabilities.mockResolvedValue({
      execution_disabled: true,
      asset_types: [
        {
          asset_type: 'futures',
          source_capability_enabled: true,
          instrument_catalog_ready: false,
          research_enabled: false,
          availability_reason: 'INSTRUMENT_CATALOG_UNAVAILABLE',
          short_open_research_allowed: false,
          reason_codes: [],
        },
      ],
    })
    const wrapper = mountPage()
    await flushPromises()

    expect(wrapper.text()).toContain('尚无可解析的获批标的主数据')
    await wrapper.find('.instrument-input input').setValue('IF2609')
    const submitButton = wrapper.findAll('button').find((button) => button.text().includes('开始 期货研究'))
    await submitButton?.trigger('click')
    expect(mocks.resolveInstrument).not.toHaveBeenCalled()
  })

  it('requests an explicit scorecard cohort instead of aggregating mixed target definitions', async () => {
    const firstHeadSpecHash = 'a'.repeat(64)
    const secondHeadSpecHash = 'b'.repeat(64)
    mocks.getSignalSummary.mockImplementation((_: string, __: string, headSpecHash?: string) =>
      Promise.resolve({
        asset_type: 'futures',
        canonical_id: 'futures:CFFEX:IF2609:CNY',
        head_spec_hash: headSpecHash ?? null,
        available_head_spec_hashes: [firstHeadSpecHash, secondHeadSpecHash],
        cohort_selection_required: !headSpecHash,
        total_generated_count: 2,
        excluded_prediction_count: headSpecHash ? 1 : 2,
        generated_count: headSpecHash ? 1 : 0,
        scorable_count: 0,
        actioned_generated_count: 0,
        actioned_scorable_count: 0,
        actioned_success_count: 0,
        actioned_success_rate: null,
        coverage_rate: null,
        maturity_rate: null,
        brier_score: null,
        brier_skill_score: null,
        average_net_return: null,
        max_drawdown: null,
        calibration_bins: [],
        action_breakdown: [],
      }),
    )
    const wrapper = mountPage()
    await flushPromises()
    await wrapper.find('.instrument-input input').setValue('IF2609')
    const searchButton = wrapper.findAll('button').find((button) => button.text().includes('搜索候选'))
    await searchButton!.trigger('click')
    await flushPromises()
    const candidateButton = wrapper.findAll('button').find((button) => button.text().includes('确认 IF2609'))
    await candidateButton!.trigger('click')
    await flushPromises()
    const submitButton = wrapper.findAll('button').find((button) => button.text().includes('开始 期货研究'))
    await submitButton!.trigger('click')
    await flushPromises()

    expect(mocks.getSignalSummary).toHaveBeenCalledWith(
      'futures',
      'futures:CFFEX:IF2609:CNY',
      firstHeadSpecHash,
    )
    expect(wrapper.find('.scorecard-panel').text()).toContain('样本不足')
    expect(wrapper.find('.scorecard-panel').text()).not.toContain('0.0%')
  })

  it('uses the option identity and confirmed position when submitting a multi-asset request', async () => {
    const assetType: AssetResearchAssetType = 'option'
    const capabilities: AssetResearchCapabilities = {
      capability_version: 'v1',
      execution_disabled: true,
      asset_types: [
        {
          asset_type: assetType,
          research_enabled: true,
          short_open_research_allowed: false,
          reason_codes: [],
        },
      ],
    }
    const optionIdentity: InstrumentIdentity = {
      asset_type: assetType,
      identity_level: 'CONTRACT',
      canonical_id: 'option:CFFEX:IO2609-C-3800:CNY',
      display_symbol: 'IO2609-C-3800',
      name: '沪深300股指期权 2609 看涨 3800',
      venue: 'CFFEX',
      currency: 'CNY',
      timezone: 'Asia/Shanghai',
      identifier_type: 'OPTION_CONTRACT',
      identifier_value: 'IO2609-C-3800',
      metadata_version: 'option-v1',
      details: { strike: 3800, option_type: 'CALL' },
    }
    const searchResponse: InstrumentSearchResponse = {
      asset_type: assetType,
      items: [
        {
          asset_type: assetType,
          symbol: optionIdentity.display_symbol,
          name: optionIdentity.name,
          market: 'CFFEX',
          canonical_id: optionIdentity.canonical_id,
          metadata_version: optionIdentity.metadata_version,
          asset_research_identity: optionIdentity,
        },
      ],
    }
    mocks.getCapabilities.mockResolvedValue(capabilities)
    mocks.searchInstruments.mockResolvedValue(searchResponse)
    mocks.resolveInstrument.mockResolvedValue(optionIdentity)

    const wrapper = mountPage(assetType)
    await flushPromises()
    await wrapper.find('.instrument-input input').setValue('IO2609-C-3800')
    const searchButton = wrapper.findAll('button').find((button) => button.text().includes('搜索候选'))
    await searchButton!.trigger('click')
    await flushPromises()

    expect(mocks.searchInstruments).toHaveBeenCalledWith('option', 'IO2609-C-3800', 20)
    const candidateButton = wrapper.findAll('button').find((button) => button.text().includes('确认 IO2609-C-3800'))
    await candidateButton!.trigger('click')
    await flushPromises()
    expect(mocks.resolveInstrument).toHaveBeenCalledWith({
      asset_type: 'option',
      query: 'IO2609-C-3800',
      venue: 'CFFEX',
      canonical_id: 'option:CFFEX:IO2609-C-3800:CNY',
      identity_level: 'CONTRACT',
    })

    const vm = wrapper.vm as unknown as {
      form: { positionContext: string; positionQuantity: string; horizonCode: string }
    }
    vm.form.positionContext = 'SHORT'
    vm.form.horizonCode = 'standard'
    await wrapper.vm.$nextTick()
    const submitButton = wrapper.findAll('button').find((button) => button.text().includes('开始 期权研究'))
    await submitButton!.trigger('click')
    await flushPromises()

    expect(mocks.createPositionContext).not.toHaveBeenCalled()
    expect(mocks.createTask).not.toHaveBeenCalled()

    vm.form.positionQuantity = '2'
    await wrapper.vm.$nextTick()
    await submitButton!.trigger('click')
    await flushPromises()

    expect(mocks.createPositionContext).toHaveBeenCalledWith(
      expect.objectContaining({
        canonical_id: 'option:CFFEX:IO2609-C-3800:CNY',
        position_context: 'SHORT',
        long_quantity: '0',
        short_quantity: '2',
      }),
      expect.any(String),
    )
    expect(mocks.createTask).toHaveBeenCalledWith(
      {
        asset_type: 'option',
        canonical_id: 'option:CFFEX:IO2609-C-3800:CNY',
        horizon_code: 'standard',
        position_context: 'SHORT',
        position_context_snapshot_id: 'pos-snapshot-1',
      },
      expect.any(String),
    )
    expect(wrapper.text()).toContain('AI期权')
    wrapper.unmount()
  })

  it('does not attach a late task response to a different asset after switching routes', async () => {
    const pendingTask = deferred<AssetResearchTask>()
    mocks.createTask.mockReturnValueOnce(pendingTask.promise)
    const wrapper = mountPage('futures')
    await flushPromises()
    await wrapper.find('.instrument-input input').setValue('IF2609')
    const searchButton = wrapper.findAll('button').find((button) => button.text().includes('搜索候选'))
    await searchButton!.trigger('click')
    await flushPromises()
    const candidateButton = wrapper.findAll('button').find((button) => button.text().includes('确认 IF2609'))
    await candidateButton!.trigger('click')
    await flushPromises()
    const submitButton = wrapper.findAll('button').find((button) => button.text().includes('开始 期货研究'))
    await submitButton!.trigger('click')

    expect(mocks.createTask).toHaveBeenCalledWith(
      expect.objectContaining({
        asset_type: 'futures',
        canonical_id: 'futures:CFFEX:IF2609:CNY',
      }),
      expect.any(String),
    )
    await wrapper.setProps({ assetType: 'option' })
    await flushPromises()
    pendingTask.resolve({
      task_id: 'late-futures-task',
      status: 'QUEUED',
      asset_type: 'futures',
      canonical_id: 'futures:CFFEX:IF2609:CNY',
      progress: 0,
      created_at: '2026-08-01T10:00:00Z',
    })
    await flushPromises()

    expect(wrapper.text()).toContain('AI期权')
    expect(wrapper.find('.resolved-instrument').exists()).toBe(false)
    expect(wrapper.find('.task-panel').exists()).toBe(false)
    expect(mocks.getTask).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('submits FLAT snapshot without quantity, renders ModelCardPanel, and shows position downgrade notice', async () => {
    mocks.getPredictionModelCards.mockResolvedValue([
      {
        prediction_id: 'prediction-1',
        signal_head: 'futures.contract_pnl',
        horizon_code: 'standard',
        head_spec_hash: 'a'.repeat(64),
        model_name: 'futures.contract_pnl (fixture-model-v1)',
        model_version: 'fixture-model-v1',
        calibration_version: 'calibration-v1',
        status: 'SHADOW',
        owner: 'quant-team',
        evaluation_manifest_hash: '3'.repeat(64),
        model_card_hash: '4'.repeat(64),
        training_cutoff_at: '2026-07-01T00:00:00Z',
        limitations: ['仅适用于单合约到期前窗口'],
        failure_modes: ['交易所临时提高保证金'],
      },
    ])
    mocks.getTaskResult.mockResolvedValueOnce({
      task_id: 'task-1',
      status: 'SUCCEEDED',
      report_id: 'report-1',
      prediction_id: 'prediction-1',
      published_decision: {
        asset_type: 'futures',
        market_view: 'NEUTRAL',
        normalized_direction: 'NEUTRAL',
        position_context: 'UNKNOWN',
        horizon_code: 'standard',
        quality_status: 'ELIGIBLE',
        recommendation: 'HOLD',
        actionability: 'RESEARCH_ONLY',
        trade_intent: 'NONE',
        reason_codes: ['COMMON.POSITION_CONTEXT_DOWNGRADED'],
        invalidation_conditions: [],
        execution_disabled: true,
      },
      report: null,
    })

    const wrapper = mountPage('futures')
    await flushPromises()
    await wrapper.find('.instrument-input input').setValue('IF2609')
    await wrapper.findAll('button').find((b) => b.text().includes('搜索候选'))!.trigger('click')
    await flushPromises()
    await wrapper.findAll('button').find((b) => b.text().includes('确认 IF2609'))!.trigger('click')
    await flushPromises()

    const vm = wrapper.vm as unknown as {
      form: { positionContext: string; positionQuantity: string }
    }
    vm.form.positionContext = 'FLAT'
    await wrapper.vm.$nextTick()
    await wrapper.findAll('button').find((b) => b.text().includes('开始 期货研究'))!.trigger('click')
    await flushPromises()

    expect(mocks.createPositionContext).toHaveBeenCalledWith(
      expect.objectContaining({
        canonical_id: 'futures:CFFEX:IF2609:CNY',
        position_context: 'FLAT',
        long_quantity: '0',
        short_quantity: '0',
      }),
      expect.any(String),
    )
    expect(mocks.createTask).toHaveBeenCalledWith(
      expect.objectContaining({
        position_context: 'FLAT',
        position_context_snapshot_id: 'pos-snapshot-1',
      }),
      expect.any(String),
    )
    expect(mocks.getPredictionModelCards).toHaveBeenCalledWith('prediction-1')
    expect(wrapper.find('.position-downgraded-notice').exists()).toBe(true)
    expect(wrapper.find('.model-card-panel').text()).toContain('quant-team')
    expect(wrapper.find('.model-card-panel').text()).toContain('仅适用于单合约到期前窗口')
    wrapper.unmount()
  })

  it('submits selected DEEP depth_tier and renders AgentDebateTimeline plus chapter degradation badges', async () => {
    mocks.getTaskResult.mockResolvedValueOnce({
      task_id: 'task-1',
      status: 'SUCCEEDED',
      report_id: 'report-1',
      prediction_id: 'prediction-1',
      published_decision: {
        asset_type: 'futures',
        market_view: 'NEUTRAL',
        normalized_direction: 'NEUTRAL',
        position_context: 'UNKNOWN',
        horizon_code: 'standard',
        quality_status: 'ELIGIBLE',
        recommendation: 'HOLD',
        actionability: 'RESEARCH_ONLY',
        trade_intent: 'NONE',
        reason_codes: [],
        invalidation_conditions: ['基差与持仓量背离扩大'],
        execution_disabled: true,
      },
      report: {
        sections: [
          {
            section_id: 'summary',
            title: '合约概览',
            markdown: '基差处于中性区间。',
            evidence_ids: ['ev-basis-1'],
            claims: [
              {
                claim_id: 'claim-basis-1',
                claim_role: 'auxiliary_forecast',
                metric_code: 'futures_basis_ratio',
                value: -0.0042,
                unit: 'ratio',
                horizon_code: '5d',
                tolerance: 0.0005,
                canonical_id: 'futures:CFFEX:IF2609:CNY',
                evidence_id: 'ev-basis-1',
                stage_id: 'stage_1_domain_analysts',
                agent_id: 'futures_basis_carry',
              },
            ],
          },
          {
            section_id: 'risk',
            title: '展期与保证金风险',
            markdown: '该章节因上游专家超时降级为模板说明。',
            evidence_ids: ['ev-risk-1'],
            claims: [],
          },
        ],
        evidence_pack: { items: [] },
        agent_pipeline: {
          pipeline_version: 'v2-4stage',
          depth_tier: 'DEEP',
          locale: 'zh-CN',
          wall_clock_timed_out: false,
          total_latency_ms: 612,
          verified_agent_section_count: 1,
          degraded_section_count: 1,
          stages: [
            {
              stage_id: 'stage_1_domain_analysts',
              agent_id: 'futures_basis_carry',
              role_title: '基差与展期收益分析师',
              status: 'SUCCEEDED',
              latency_ms: 215,
              error_code: null,
            },
            {
              stage_id: 'stage_2_debate',
              agent_id: 'futures_bull_researcher',
              role_title: '多头研究员',
              status: 'SUCCEEDED',
              latency_ms: 241,
              error_code: null,
            },
            {
              stage_id: 'stage_3_risk_compliance',
              agent_id: 'futures_risk_officer',
              role_title: '风控合规官',
              status: 'SUCCEEDED',
              latency_ms: 82,
              error_code: null,
            },
            {
              stage_id: 'stage_4_synthesis',
              agent_id: 'chief_synthesizer',
              role_title: '首席期货综合员',
              status: 'DEGRADED',
              latency_ms: 74,
              error_code: 'AGENT.STAGE2_TIMEOUT_FALLBACK',
            },
          ],
          debate_summary: {
            futures_bull_researcher: '贴水收敛提供展期缓冲（ev-basis-1）',
            futures_bear_researcher: '交割月前保证金上调压缩流动性（ev-risk-1）',
          },
          degraded_sections: [
            {
              section_id: 'risk',
              degraded: true,
              fallback_reason_code: 'AGENT.STAGE2_TIMEOUT_FALLBACK',
              stage_id: 'stage_1_domain_analysts',
              agent_id: 'futures_margin_roll',
            },
          ],
        },
      },
    })

    const wrapper = mountPage('futures')
    await flushPromises()
    await wrapper.find('.instrument-input input').setValue('IF2609')
    await wrapper.findAll('button').find((b) => b.text().includes('搜索候选'))!.trigger('click')
    await flushPromises()
    await wrapper.findAll('button').find((b) => b.text().includes('确认 IF2609'))!.trigger('click')
    await flushPromises()

    const vm = wrapper.vm as unknown as {
      form: { depthTier?: string }
    }
    vm.form.depthTier = 'DEEP'
    await wrapper.vm.$nextTick()
    await wrapper.findAll('button').find((b) => b.text().includes('开始 期货研究'))!.trigger('click')
    await flushPromises()
    await new Promise((resolve) => setTimeout(resolve, 40))
    await flushPromises()

    expect(mocks.createTask).toHaveBeenCalledWith(
      expect.objectContaining({
        canonical_id: 'futures:CFFEX:IF2609:CNY',
        request_options: {
          depth_tier: 'DEEP',
          locale: 'zh-CN',
        },
      }),
      expect.any(String),
    )
    expect(wrapper.find('[data-testid="agent-debate-timeline"]').exists()).toBe(true)
    expect(wrapper.text()).toContain('贴水收敛提供展期缓冲')
    expect(wrapper.text()).toContain('已降级：AGENT.STAGE2_TIMEOUT_FALLBACK')
    wrapper.unmount()
  })

  it('falls back to the bond page for an unsupported asset route', async () => {
    const wrapper = mountPage('unsupported-asset')
    await flushPromises()

    expect(wrapper.text()).toContain('AI债券')
    expect(wrapper.text()).not.toContain('AIunsupported-asset')
    expect(mocks.getCapabilities).toHaveBeenCalledTimes(1)
    wrapper.unmount()
  })
})
