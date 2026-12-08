import { computed, onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { ElMessage } from 'element-plus'

import { aiObservabilityApi, type AIModelOption } from '@/api/aiObservability'
import {
  stockAnalysisApi,
  type StockAnalysisCreateTaskParams,
  type StockAnalysisExportFormat,
  type StockAnalysisLatestResult,
  type StockAnalysisModule,
  type StockAnalysisResult,
  type StockAnalysisTask,
  type StockSignalRecord,
  type StockSignalSummary,
} from '@/api/stockAnalysis'
import { useStockAnalysisPolling } from '@/composables/useStockAnalysisPolling'
import type {
  AnalysisModuleOption,
  ReportDecision,
  ReportSection,
  ResearchDepthOption,
  StockAnalysisReport,
} from '@/types/stockAnalysisReport'
import { renderMarkdown } from '@/utils/markdown-sanitizer'

type TaskStatus = StockAnalysisTask['status']

export function useStockAnalysisWorkspace() {
  const route = useRoute()
  const { t, locale } = useI18n()

  const marketOptions = computed(() => [
    { label: t('stockAnalysis.marketCnA'), value: 'A股' },
    { label: t('stockAnalysis.marketHk'), value: '港股' },
    { label: t('stockAnalysis.marketUs'), value: '美股' },
  ])

  const depthOptions = computed<ResearchDepthOption[]>(() => [
    {
      value: '快速',
      label: t('stockAnalysis.depthQuickLabel'),
      description: t('stockAnalysis.depthQuickDesc'),
      time: t('stockAnalysis.depthQuickTime'),
      modules: ['market'],
      debateRounds: 1,
      riskRounds: 1,
      memoryEnabled: false,
    },
    {
      value: '基础',
      label: t('stockAnalysis.depthBaseLabel'),
      description: t('stockAnalysis.depthBaseDesc'),
      time: t('stockAnalysis.depthBaseTime'),
      modules: ['market', 'fundamentals'],
      debateRounds: 1,
      riskRounds: 1,
      memoryEnabled: true,
    },
    {
      value: '标准',
      label: t('stockAnalysis.depthStandardLabel'),
      description: t('stockAnalysis.depthStandardDesc'),
      time: t('stockAnalysis.depthStandardTime'),
      modules: ['market', 'fundamentals', 'news', 'risk'],
      debateRounds: 1,
      riskRounds: 2,
      memoryEnabled: true,
    },
    {
      value: '深度',
      label: t('stockAnalysis.depthDeepLabel'),
      description: t('stockAnalysis.depthDeepDesc'),
      time: t('stockAnalysis.depthDeepTime'),
      modules: ['market', 'fundamentals', 'news', 'social', 'risk'],
      debateRounds: 2,
      riskRounds: 2,
      memoryEnabled: true,
    },
    {
      value: '全面',
      label: t('stockAnalysis.depthFullLabel'),
      description: t('stockAnalysis.depthFullDesc'),
      time: t('stockAnalysis.depthFullTime'),
      modules: ['market', 'fundamentals', 'news', 'social', 'risk'],
      debateRounds: 3,
      riskRounds: 3,
      memoryEnabled: true,
    },
  ])

  const moduleOptions = computed<AnalysisModuleOption[]>(() => [
    { value: 'market', label: t('stockAnalysis.moduleMarket'), description: t('stockAnalysis.moduleMarketDesc') },
    { value: 'fundamentals', label: t('stockAnalysis.moduleFundamentals'), description: t('stockAnalysis.moduleFundamentalsDesc') },
    { value: 'news', label: t('stockAnalysis.moduleNews'), description: t('stockAnalysis.moduleNewsDesc') },
    { value: 'social', label: t('stockAnalysis.moduleSocial'), description: t('stockAnalysis.moduleSocialDesc') },
    { value: 'risk', label: t('stockAnalysis.moduleRisk'), description: t('stockAnalysis.moduleRiskDesc') },
  ])

  const exportFormats: StockAnalysisExportFormat[] = ['markdown', 'html', 'docx', 'pdf']

  const today = new Date().toISOString().slice(0, 10)
  const initialSymbol = typeof route.query.symbol === 'string' ? route.query.symbol : '000001.SZ'

  const form = reactive({
    symbol: initialSymbol,
    marketType: 'A股',
    analysisDate: today,
    researchDepth: '标准',
    selectedModules: ['market', 'fundamentals', 'news', 'risk'] as StockAnalysisModule[],
    modelId: '',
  })

  const loadingModels = ref(false)
  const submitting = ref(false)
  const cancelling = ref(false)
  const exporting = ref<StockAnalysisExportFormat | null>(null)
  const currentTask = ref<StockAnalysisTask | null>(null)
  const analysisResult = ref<StockAnalysisResult | null>(null)
  const availableModels = ref<AIModelOption[]>([])
  const taskNotice = ref('')
  const activeReportTab = ref('technical')
  const signalHistory = ref<StockSignalRecord[]>([])
  const signalSummary = ref<StockSignalSummary | null>(null)
  const signalEvidenceLoading = ref(false)
  const polling = useStockAnalysisPolling(3000)
  let pageGeneration = 0
  let evidenceGeneration = 0
  let isUnmounted = false

  const modelOptions = computed(() =>
    availableModels.value.map((model) => ({
      id: `${model.provider}:${model.model}`,
      label: `${model.display_name || model.model} (${model.provider})`,
    })),
  )
  const selectedModuleLabels = computed(() =>
    moduleOptions.value
      .filter((module) => form.selectedModules.includes(module.value))
      .map((module) => module.label),
  )
  const selectedDepthOption = computed<ResearchDepthOption>(() => {
    const options = depthOptions.value
    return options.find((depth) => depth.value === form.researchDepth) ?? options[2] ?? options[0]!
  })
  const configHint = computed(() =>
    t('stockAnalysis.configHint', {
      depth: selectedDepthOption.value.label,
      count: selectedModuleLabels.value.length,
    }),
  )
  const moduleCoverageText = computed(() => {
    if (selectedModuleLabels.value.length === moduleOptions.value.length) return t('stockAnalysis.fullCoverage')
    if (selectedModuleLabels.value.length === 0) return t('stockAnalysis.noModules')
    return selectedModuleLabels.value.join(' / ')
  })
  const heroMetrics = computed(() => [
    { label: t('stockAnalysis.heroModules'), value: moduleCoverageText.value },
    { label: t('stockAnalysis.heroTime'), value: selectedDepthOption.value.time },
    {
      label: t('stockAnalysis.heroRounds'),
      value: `${selectedDepthOption.value.debateRounds}/${selectedDepthOption.value.riskRounds}`,
    },
    {
      label: t('stockAnalysis.heroExports'),
      value: exportFormats.map((format) => format.toUpperCase()).join(' / '),
    },
  ])
  const currentLocale = computed(() => String(locale.value || 'zh-CN'))
  const defaultModelLabel = computed(() => t('stockAnalysis.defaultModel'))
  const activeMarketLabel = computed(() => {
    return marketOptions.value.find((market) => market.value === form.marketType)?.label ?? form.marketType
  })
  const runProfileRows = computed(() => [
    { label: t('stockAnalysis.profileSymbol'), value: normalizeSymbol(form.symbol) || '--' },
    { label: t('stockAnalysis.profileMarket'), value: activeMarketLabel.value },
    { label: t('stockAnalysis.profileDate'), value: form.analysisDate || '--' },
    { label: t('stockAnalysis.profileDepth'), value: selectedDepthOption.value.label },
    {
      label: t('stockAnalysis.profileRounds'),
      value: t('stockAnalysis.roundsValue', {
        debate: selectedDepthOption.value.debateRounds,
        risk: selectedDepthOption.value.riskRounds,
      }),
    },
    {
      label: t('stockAnalysis.profileMemory'),
      value: selectedDepthOption.value.memoryEnabled
        ? t('stockAnalysis.enabled')
        : t('stockAnalysis.disabled'),
    },
    { label: t('stockAnalysis.profileModules'), value: moduleCoverageText.value },
    {
      label: t('stockAnalysis.profileModel'),
      value:
        modelOptions.value.find((model) => model.id === form.modelId)?.label
        ?? defaultModelLabel.value,
    },
  ])

  const report = computed(() => (analysisResult.value?.report ?? null) as StockAnalysisReport | null)
  const decision = computed<ReportDecision>(() => report.value?.decision ?? {})
  const reportMeta = computed(() => {
    const meta = report.value?.meta ?? {}
    return {
      symbolName: meta.symbol_name || currentTask.value?.symbol_name || meta.symbol,
      marketType: meta.market_type || currentTask.value?.market_type || '--',
      analysisDate: meta.analysis_date || currentTask.value?.analysis_date || '--',
      researchDepth: meta.research_depth || currentTask.value?.research_depth || '--',
    }
  })
  const reportSections = computed<ReportSection[]>(() => {
    const sections = report.value?.sections
    if (Array.isArray(sections) && sections.length > 0) {
      return sections.map((section) => ({
        id: section.id,
        title: section.title,
        summary: section.summary,
        findings: Array.isArray(section.findings) ? section.findings : [],
        score: section.score,
      }))
    }
    return []
  })
  const canCancel = computed(() => {
    return currentTask.value?.status === 'pending' || currentTask.value?.status === 'running'
  })

  function renderReportMarkdown(content: string | null | undefined): string {
    return renderMarkdown(content, { allowImages: false, allowLinks: false })
  }

  onMounted(() => {
    void loadAvailableModels()
    void loadLatestCompletedResult()
    void loadSignalEvidence(normalizeSymbol(form.symbol))
  })

  onUnmounted(() => {
    isUnmounted = true
    pageGeneration++
    evidenceGeneration++
    polling.dispose()
  })

  watch(
    () => form.researchDepth,
    (depth) => {
      const preset = depthOptions.value.find((item) => item.value === depth)
      if (!preset) return
      form.selectedModules = [...preset.modules]
    },
  )

  async function loadAvailableModels() {
    loadingModels.value = true
    try {
      const response = await aiObservabilityApi.getMyAvailableModels()
      availableModels.value = response.models ?? []
      const preferred =
        response.preferences?.provider && response.preferences?.model
          ? `${response.preferences.provider}:${response.preferences.model}`
          : ''
      form.modelId = preferred || modelOptions.value[0]?.id || ''
    } catch {
      availableModels.value = []
    } finally {
      loadingModels.value = false
    }
  }

  function normalizeSymbol(symbol: string): string {
    return symbol.trim().replace(/\s+/g, ' ').toUpperCase()
  }

  function buildPayload(): StockAnalysisCreateTaskParams {
    const selectedModules = moduleOptions.value
      .map((module) => module.value)
      .filter((module) => form.selectedModules.includes(module))

    return {
      symbol: normalizeSymbol(form.symbol),
      market_type: form.marketType,
      analysis_date: form.analysisDate || null,
      research_depth: form.researchDepth,
      selected_modules: selectedModules,
      include_sentiment: selectedModules.includes('social'),
      include_risk: selectedModules.includes('risk'),
      language: currentLocale.value,
      model_id: form.modelId || undefined,
    }
  }

  async function submitAnalysis() {
    const payload = buildPayload()
    if (!payload.symbol) {
      ElMessage.warning(t('stockAnalysis.symbolRequired'))
      return
    }
    if (payload.selected_modules.length === 0) {
      ElMessage.warning(t('stockAnalysis.moduleRequired'))
      return
    }

    if (submitting.value) return
    const generation = ++pageGeneration
    evidenceGeneration++
    polling.invalidatePolling()
    submitting.value = true
    taskNotice.value = ''
    analysisResult.value = null
    try {
      const task = await stockAnalysisApi.createTask(payload)
      if (isUnmounted || generation !== pageGeneration) return
      currentTask.value = task
      taskNotice.value = t('stockAnalysis.taskSubmitted')
      ElMessage.success(t('stockAnalysis.taskSubmitted'))
      if (task.status === 'completed') {
        await loadResult(task.task_id, generation)
      } else {
        startPolling(task.task_id)
      }
    } catch {
      if (!isUnmounted && generation === pageGeneration) {
        ElMessage.error(t('stockAnalysis.submitFailed'))
      }
    } finally {
      submitting.value = false
    }
  }

  function startPolling(taskId: string) {
    polling.startPolling(taskId, refreshTask)
  }

  function stopPolling() {
    polling.stopPolling()
  }

  async function refreshTask(taskId: string, gen = polling.currentGen()) {
    const generation = pageGeneration
    try {
      const task = await stockAnalysisApi.getTask(taskId)
      if (!polling.isCurrent(gen) || isUnmounted || generation !== pageGeneration || task.task_id !== taskId) return
      currentTask.value = task
      if (task.status === 'completed') {
        polling.invalidatePolling()
        await loadResult(task.task_id, generation)
        if (!isUnmounted && generation === pageGeneration) ElMessage.success(t('stockAnalysis.reportReady'))
      } else if (task.status === 'failed' || task.status === 'cancelled') {
        polling.invalidatePolling()
        if (task.status === 'failed') ElMessage.error(task.error_message || t('stockAnalysis.taskFailed'))
      }
    } catch {
      if (!isUnmounted && generation === pageGeneration && gen === polling.currentGen()) {
        polling.invalidatePolling()
        ElMessage.error(t('stockAnalysis.refreshFailed'))
      }
    }
  }

  async function loadResult(taskId: string, generation = pageGeneration) {
    const result = await stockAnalysisApi.getTaskResult(taskId)
    if (
      isUnmounted
      || generation !== pageGeneration
      || currentTask.value?.task_id !== taskId
      || result.task_id !== taskId
    ) return
    analysisResult.value = result
    await loadSignalEvidence(normalizeSymbol(currentTask.value.symbol || form.symbol), generation)
    if (isUnmounted || generation !== pageGeneration) return
    const firstSection = reportSections.value[0]
    if (firstSection) {
      activeReportTab.value = firstSection.id
    }
  }

  async function loadLatestCompletedResult() {
    const generation = pageGeneration
    try {
      const latest = await stockAnalysisApi.getLatestResult()
      if (!latest || isUnmounted || generation !== pageGeneration || currentTask.value) return
      restoreLatestResult(latest)
    } catch {
      // A missing historical report should not block a new analysis.
    }
  }

  function restoreLatestResult(latest: StockAnalysisLatestResult) {
    currentTask.value = latest.task
    analysisResult.value = {
      task_id: latest.task.task_id,
      report_id: latest.task.report_id,
      status: latest.task.status,
      report: latest.report,
    }
    const firstSection = reportSections.value[0]
    if (firstSection) {
      activeReportTab.value = firstSection.id
    }
    void loadSignalEvidence(normalizeSymbol(latest.task.symbol))
  }

  async function loadSignalEvidence(symbol: string, generation = pageGeneration) {
    if (!symbol) return
    const requestGeneration = ++evidenceGeneration
    signalEvidenceLoading.value = true
    try {
      const [history, summary] = await Promise.all([
        stockAnalysisApi.getSignalHistory(symbol),
        stockAnalysisApi.getSignalSummary(symbol),
      ])
      if (
        isUnmounted
        || generation !== pageGeneration
        || requestGeneration !== evidenceGeneration
        || normalizeSymbol(form.symbol) !== symbol
      ) return
      signalHistory.value = history.items ?? []
      signalSummary.value = summary
    } catch {
      if (
        !isUnmounted
        && generation === pageGeneration
        && requestGeneration === evidenceGeneration
        && normalizeSymbol(form.symbol) === symbol
      ) {
        signalHistory.value = []
        signalSummary.value = null
      }
    } finally {
      if (!isUnmounted && requestGeneration === evidenceGeneration) {
        signalEvidenceLoading.value = false
      }
    }
  }

  async function cancelTask() {
    const taskId = currentTask.value?.task_id
    if (!taskId) return
    const generation = pageGeneration
    cancelling.value = true
    try {
      const task = await stockAnalysisApi.cancelTask(taskId)
      if (isUnmounted || generation !== pageGeneration || currentTask.value?.task_id !== taskId) return
      currentTask.value = task
      stopPolling()
      ElMessage.success(t('stockAnalysis.cancelSuccess'))
    } catch {
      if (!isUnmounted && generation === pageGeneration && currentTask.value?.task_id === taskId) {
        ElMessage.error(t('stockAnalysis.cancelFailed'))
      }
    } finally {
      cancelling.value = false
    }
  }

  async function downloadReport(format: StockAnalysisExportFormat) {
    const reportId = currentTask.value?.report_id
    if (!reportId) return
    exporting.value = format
    try {
      const payload = await stockAnalysisApi.exportReport(reportId, format)
      const blob = payload instanceof Blob ? payload : new Blob([payload])
      const url = URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = url
      link.download = `${currentTask.value?.symbol ?? 'stock'}_analysis.${format === 'markdown' ? 'md' : format}`
      document.body.appendChild(link)
      link.click()
      link.remove()
      URL.revokeObjectURL(url)
    } catch {
      ElMessage.error(t('stockAnalysis.exportFailed'))
    } finally {
      exporting.value = null
    }
  }

  function statusLabel(status: TaskStatus): string {
    const labels: Record<TaskStatus, string> = {
      pending: t('stockAnalysis.statusPending'),
      running: t('stockAnalysis.statusRunning'),
      completed: t('stockAnalysis.statusCompleted'),
      failed: t('stockAnalysis.statusFailed'),
      cancelled: t('stockAnalysis.statusCancelled'),
    }
    return labels[status]
  }

  function statusTagType(status: TaskStatus): 'success' | 'warning' | 'danger' | 'info' | undefined {
    if (status === 'completed') return 'success'
    if (status === 'failed') return 'danger'
    if (status === 'cancelled') return 'info'
    if (status === 'running') return 'warning'
    return undefined
  }

  function formatPercent(value: unknown): string {
    return typeof value === 'number' ? `${Math.round(value * 100)}%` : '--'
  }

  function signalEligibilityLabel(status: string | undefined): string {
    if (status === 'eligible') return t('stockAnalysis.signalEligible')
    if (status === 'degraded') return t('stockAnalysis.signalDegraded')
    if (status === 'rejected') return t('stockAnalysis.signalRejected')
    return '--'
  }

  return {
    t,
    marketOptions,
    depthOptions,
    moduleOptions,
    exportFormats,
    form,
    loadingModels,
    submitting,
    cancelling,
    exporting,
    currentTask,
    analysisResult,
    taskNotice,
    activeReportTab,
    signalHistory,
    signalSummary,
    signalEvidenceLoading,
    modelOptions,
    selectedDepthOption,
    configHint,
    heroMetrics,
    moduleCoverageText,
    runProfileRows,
    report,
    decision,
    reportMeta,
    reportSections,
    canCancel,
    renderReportMarkdown,
    submitAnalysis,
    loadSignalEvidence,
    cancelTask,
    downloadReport,
    statusLabel,
    statusTagType,
    formatPercent,
    signalEligibilityLabel,
  }
}
