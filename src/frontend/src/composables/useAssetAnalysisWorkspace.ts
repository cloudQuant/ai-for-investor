import { computed, onMounted, reactive, ref, watch } from 'vue'

import {
  assetResearchApi,
  type AssetResearchAssetType,
  type AssetResearchDecision,
  type AssetResearchDepthTier,
  type AssetResearchExportFormat,
  type AssetResearchSignalEvidence,
  type AssetResearchSignalHistoryItem,
  type AssetResearchSignalSummary,
  type InstrumentIdentity,
  type InstrumentSearchCandidate,
} from '@/api/assetResearch'
import { knowledgeBaseApi, type KnowledgeBaseItem } from '@/api/knowledgeBase'
import { useAssetAnalysisTask } from '@/composables/useAssetAnalysisTask'
import { useAssetModelCard } from '@/composables/useAssetModelCard'
import { useAssetPositionContext } from '@/composables/useAssetPositionContext'
import {
  createIdempotencyKey,
  errorToText,
  evidenceEntries,
  isSupportedAssetType,
  resolveAssetConfig,
  type AssetConfig,
  type PositionContext,
} from '@/views/investment/assetAnalysisCopy'

export function useAssetAnalysisWorkspace(
  getAssetTypeProp: () => string,
  t: (key: string, params?: Record<string, unknown>) => string,
  getLocale?: () => string,
) {
  const currentAssetType = computed<AssetResearchAssetType>(() => {
    const value = getAssetTypeProp()
    return isSupportedAssetType(value) ? value : 'bond'
  })

  const assetConfig = computed<AssetConfig>(() =>
    resolveAssetConfig(currentAssetType.value, (key) => t(key)),
  )

  const form = reactive({
    query: '',
    positionContext: 'UNKNOWN' as PositionContext,
    positionQuantity: '',
    horizonCode: 'standard',
    depthTier: 'FAST' as AssetResearchDepthTier,
  })

  const positionOptions = computed<Array<{ label: string; value: PositionContext }>>(() => [
    { label: t('assetResearch.positionContext.unknown'), value: 'UNKNOWN' },
    { label: t('assetResearch.positionContext.flat'), value: 'FLAT' },
    { label: t('assetResearch.positionContext.long'), value: 'LONG' },
    { label: t('assetResearch.positionContext.short'), value: 'SHORT' },
  ])

  const depthOptions = computed<Array<{ label: string; value: AssetResearchDepthTier }>>(() => [
    { label: t('assetResearch.agentTimeline.depthFast'), value: 'FAST' },
    { label: t('assetResearch.agentTimeline.depthStandard'), value: 'STANDARD' },
    { label: t('assetResearch.agentTimeline.depthDeep'), value: 'DEEP' },
  ])

  const taskRuntime = useAssetAnalysisTask()
  const { task, result, loading: taskLoading, error: taskError } = taskRuntime
  const { requiresPositionQuantity, validatePositionQuantity, preparePositionContextSnapshot, isPositionContextDowngraded, resetPositionContextState } =
    useAssetPositionContext(form, t)
  const { primaryModelCard, modelCardLoading, modelCardError, loadPredictionModelCards, resetModelCards } =
    useAssetModelCard(() => result.value?.prediction_id, t)

  const resolvedInstrument = ref<InstrumentIdentity | null>(null)
  const instrumentCandidates = ref<InstrumentSearchCandidate[]>([])
  const submissionNotice = ref('')
  const submissionError = ref('')
  const submitting = ref(false)
  const exporting = ref<AssetResearchExportFormat | null>(null)
  const publicationDialogVisible = ref(false)
  const publicationLoading = ref(false)
  const knowledgeBaseLoading = ref(false)
  const knowledgeBases = ref<KnowledgeBaseItem[]>([])
  const publicationError = ref('')
  const publicationForm = reactive({
    targetRef: '',
    title: '',
  })
  const signalHistory = ref<AssetResearchSignalHistoryItem[]>([])
  const signalSummary = ref<AssetResearchSignalSummary | null>(null)
  const signalEvidence = ref<AssetResearchSignalEvidence | null>(null)
  const evidenceLoading = ref(false)
  const evidenceError = ref('')
  const selectedHeadSpecHash = ref<string | undefined>(undefined)
  const historyLoading = ref(false)
  const historyError = ref('')
  const summaryLoading = ref(false)
  const summaryError = ref('')
  const capabilityLoading = ref(true)
  const researchEnabled = ref(false)
  const capabilityReason = ref<string | null>(null)
  const candidateLoading = ref(false)
  let insightsGeneration = 0
  let capabilityGeneration = 0
  let publicationGeneration = 0
  let evidenceGeneration = 0
  let submissionGeneration = 0

  const visibleError = computed(() => submissionError.value || errorToText(taskError.value))
  const publishedDecision = computed<AssetResearchDecision | null>(
    () => result.value?.published_decision ?? null,
  )
  const positionContextDowngraded = computed(() =>
    isPositionContextDowngraded(publishedDecision.value),
  )
  const reportSections = computed(() => result.value?.report?.sections ?? [])
  const reportRenderFailed = computed(() => task.value?.error_code === 'REPORT_RENDER_FAILED')
  const canCancel = computed(
    () => task.value?.status === 'QUEUED' || task.value?.status === 'RUNNING',
  )
  const availableHeadSpecHashes = computed(
    () => signalSummary.value?.available_head_spec_hashes ?? [],
  )
  const evidenceSourceEntries = computed(() => evidenceEntries(signalEvidence.value?.source))
  const evidenceVersionEntries = computed(() => evidenceEntries(signalEvidence.value?.versions))
  const capabilityMessage = computed(() => {
    if (capabilityReason.value === 'INSTRUMENT_CATALOG_UNAVAILABLE') {
      return '数据源许可已配置，但尚无可解析的获批标的主数据，研究任务保持关闭。'
    }
    if (capabilityReason.value === 'SOURCE_CAPABILITY_UNAVAILABLE') {
      return '当前尚无获批的数据源或有效能力清单，研究任务保持关闭。'
    }
    return '当前无法确认数据源许可与标的主数据，研究任务保持关闭。'
  })

  watch(currentAssetType, () => {
    submissionGeneration += 1
    submitting.value = false
    taskRuntime.reset()
    publicationGeneration += 1
    form.query = ''
    form.positionContext = 'UNKNOWN'
    form.positionQuantity = ''
    form.depthTier = 'FAST'
    resetPositionContextState()
    resetModelCards()
    resolvedInstrument.value = null
    instrumentCandidates.value = []
    submissionNotice.value = ''
    submissionError.value = ''
    publicationDialogVisible.value = false
    publicationLoading.value = false
    knowledgeBaseLoading.value = false
    knowledgeBases.value = []
    publicationError.value = ''
    publicationForm.targetRef = ''
    publicationForm.title = ''
    resetSignalInsights()
    evidenceGeneration += 1
    signalEvidence.value = null
    evidenceLoading.value = false
    evidenceError.value = ''
    void loadCapabilities()
  })

  watch(
    () => form.query,
    () => {
      resolvedInstrument.value = null
      instrumentCandidates.value = []
      resetSignalInsights()
    },
  )

  watch(
    () => form.positionContext,
    (ctx) => {
      if (ctx === 'UNKNOWN' || ctx === 'FLAT') {
        form.positionQuantity = ''
      }
    },
  )

  onMounted(() => {
    void loadCapabilities()
  })

  watch(
    () => result.value?.prediction_id,
    (predictionId) => {
      if (resolvedInstrument.value) {
        void loadSignalInsights(resolvedInstrument.value)
      }
      if (predictionId) {
        void loadSignalEvidence(predictionId)
        void loadPredictionModelCards(predictionId)
      } else {
        evidenceGeneration += 1
        signalEvidence.value = null
        evidenceLoading.value = false
        evidenceError.value = ''
        resetModelCards()
      }
    },
  )

  async function submitAnalysis() {
    if (!resolvedInstrument.value) {
      submissionError.value = '请先搜索并确认一个唯一标的。'
      return
    }
    if (!researchEnabled.value) {
      submissionError.value = `${capabilityMessage.value} 无法提交研究任务。`
      return
    }
    const quantityError = validatePositionQuantity()
    if (quantityError) {
      submissionError.value = quantityError
      return
    }

    const requestGeneration = ++submissionGeneration
    submitting.value = true
    submissionError.value = ''
    submissionNotice.value = ''
    evidenceGeneration += 1
    signalEvidence.value = null
    evidenceLoading.value = false
    evidenceError.value = ''
    resetModelCards()
    taskRuntime.reset()
    try {
      const prepared = await preparePositionContextSnapshot(
        resolvedInstrument.value.canonical_id,
      )
      if (requestGeneration !== submissionGeneration) return
      if (prepared.validationError) {
        submissionError.value = prepared.validationError
        return
      }
      const activeLocale = getLocale ? getLocale() : 'zh-CN'
      const includeRequestOptions =
        form.depthTier !== 'FAST' || (Boolean(activeLocale) && activeLocale !== 'zh-CN')
      const created = await assetResearchApi.createTask(
        {
          asset_type: currentAssetType.value,
          canonical_id: resolvedInstrument.value.canonical_id,
          horizon_code: form.horizonCode,
          position_context: prepared.positionContext,
          ...(prepared.snapshotId
            ? { position_context_snapshot_id: prepared.snapshotId }
            : {}),
          ...(includeRequestOptions
            ? {
                request_options: {
                  depth_tier: form.depthTier,
                  locale: activeLocale || 'zh-CN',
                },
              }
            : {}),
        },
        createIdempotencyKey('asset-task'),
      )
      if (requestGeneration !== submissionGeneration) return
      submissionNotice.value = '研究任务已提交；页面只会在任务完成后展示已发布结论。'
      await taskRuntime.start(created.task_id)
    } catch (error) {
      if (requestGeneration === submissionGeneration) {
        submissionError.value = errorToText(error)
      }
    } finally {
      if (requestGeneration === submissionGeneration) {
        submitting.value = false
      }
    }
  }

  async function searchCandidates() {
    const query = form.query.trim()
    if (!query) {
      submissionError.value = `请输入${assetConfig.value.identityLabel}。`
      return
    }
    if (!researchEnabled.value) {
      submissionError.value = `${capabilityMessage.value} 无法搜索标的。`
      return
    }

    candidateLoading.value = true
    submissionError.value = ''
    submissionNotice.value = ''
    resolvedInstrument.value = null
    instrumentCandidates.value = []
    try {
      const response = await assetResearchApi.searchInstruments(
        currentAssetType.value,
        query,
        20,
      )
      instrumentCandidates.value = response.items
      if (!response.items.length) {
        submissionError.value = '未找到可确认的获批标的；请检查代码、交易场所和主数据状态。'
      }
    } catch (error) {
      submissionError.value = errorToText(error)
    } finally {
      candidateLoading.value = false
    }
  }

  async function confirmCandidate(candidate: InstrumentSearchCandidate) {
    candidateLoading.value = true
    submissionError.value = ''
    try {
      const identityLevel =
        candidate.identity_level ?? candidate.asset_research_identity?.identity_level
      const identity = await assetResearchApi.resolveInstrument({
        asset_type: currentAssetType.value,
        query: candidate.symbol,
        venue: candidate.market || undefined,
        canonical_id: candidate.canonical_id,
        ...(identityLevel ? { identity_level: identityLevel } : {}),
      })
      resolvedInstrument.value = identity
      instrumentCandidates.value = []
      submissionNotice.value = '标的已确认。请检查持仓上下文后再提交研究任务。'
      await loadSignalInsights(identity)
    } catch (error) {
      submissionError.value = errorToText(error)
    } finally {
      candidateLoading.value = false
    }
  }

  async function loadCapabilities() {
    const requestGeneration = ++capabilityGeneration
    capabilityLoading.value = true
    researchEnabled.value = false
    capabilityReason.value = null
    try {
      const capabilities = await assetResearchApi.getCapabilities()
      if (requestGeneration !== capabilityGeneration) return
      const currentCapability = capabilities.asset_types.find(
        (capability) => capability.asset_type === currentAssetType.value,
      )
      researchEnabled.value = currentCapability?.research_enabled === true
      capabilityReason.value = researchEnabled.value
        ? null
        : currentCapability?.availability_reason ?? 'SOURCE_CAPABILITY_UNAVAILABLE'
    } catch {
      if (requestGeneration === capabilityGeneration) {
        researchEnabled.value = false
        capabilityReason.value = 'CAPABILITY_LOOKUP_FAILED'
      }
    } finally {
      if (requestGeneration === capabilityGeneration) {
        capabilityLoading.value = false
      }
    }
  }

  async function cancelTask() {
    await taskRuntime.cancel()
  }

  async function retryTask() {
    await taskRuntime.retry()
  }

  async function loadSignalInsights(identity: InstrumentIdentity, headSpecHash?: string) {
    const requestGeneration = ++insightsGeneration
    historyLoading.value = true
    historyError.value = ''
    summaryLoading.value = true
    summaryError.value = ''
    signalHistory.value = []
    signalSummary.value = null
    selectedHeadSpecHash.value = undefined

    const isCurrentRequest = () =>
      requestGeneration === insightsGeneration
      && identity.canonical_id === resolvedInstrument.value?.canonical_id

    const historyRequest = assetResearchApi
      .getSignalHistory(currentAssetType.value, identity.canonical_id)
      .then((history) => {
        if (isCurrentRequest()) signalHistory.value = history.items ?? []
      })
      .catch((error) => {
        if (isCurrentRequest()) historyError.value = `无法读取历史预测：${errorToText(error)}`
      })
      .finally(() => {
        if (isCurrentRequest()) historyLoading.value = false
      })
    const summaryRequest = (async () => {
      const initialSummary = await assetResearchApi.getSignalSummary(
        currentAssetType.value,
        identity.canonical_id,
        headSpecHash,
      )
      const summary =
        !headSpecHash
        && initialSummary.cohort_selection_required
        && initialSummary.available_head_spec_hashes.length
          ? await assetResearchApi.getSignalSummary(
              currentAssetType.value,
              identity.canonical_id,
              initialSummary.available_head_spec_hashes[0],
            )
          : initialSummary
      if (!isCurrentRequest()) return
      signalSummary.value = summary
      selectedHeadSpecHash.value = summary.head_spec_hash ?? undefined
    })()
      .catch((error) => {
        if (isCurrentRequest()) summaryError.value = `无法读取预测成绩单：${errorToText(error)}`
      })
      .finally(() => {
        if (isCurrentRequest()) summaryLoading.value = false
      })

    await Promise.all([historyRequest, summaryRequest])
  }

  function resetSignalInsights() {
    insightsGeneration += 1
    signalHistory.value = []
    signalSummary.value = null
    historyLoading.value = false
    historyError.value = ''
    summaryLoading.value = false
    summaryError.value = ''
    selectedHeadSpecHash.value = undefined
  }

  async function selectScorecardCohort(headSpecHash: string) {
    if (resolvedInstrument.value) {
      await loadSignalInsights(resolvedInstrument.value, headSpecHash)
    }
  }

  async function loadSignalEvidence(predictionId: string) {
    const requestGeneration = ++evidenceGeneration
    evidenceLoading.value = true
    evidenceError.value = ''
    signalEvidence.value = null
    try {
      const evidence = await assetResearchApi.getSignalEvidence(predictionId)
      if (requestGeneration !== evidenceGeneration || result.value?.prediction_id !== predictionId) {
        return
      }
      signalEvidence.value = evidence
    } catch (error) {
      if (requestGeneration === evidenceGeneration && result.value?.prediction_id === predictionId) {
        evidenceError.value = `无法读取公开证据清单：${errorToText(error)}`
      }
    } finally {
      if (requestGeneration === evidenceGeneration) {
        evidenceLoading.value = false
      }
    }
  }

  async function exportReport(format: AssetResearchExportFormat) {
    const reportId = result.value?.report_id
    if (!reportId) return
    exporting.value = format
    submissionError.value = ''
    try {
      const exportResult = await assetResearchApi.createReportExport(
        reportId,
        format,
        createIdempotencyKey('asset-export'),
      )
      if (exportResult.status !== 'SUCCEEDED' || !exportResult.download_url) {
        submissionError.value = exportResult.error_code || '报告导出尚未完成，请稍后重试。'
        return
      }
      const content = await assetResearchApi.downloadReportExport(exportResult.download_url)
      const objectUrl = URL.createObjectURL(content)
      const link = document.createElement('a')
      link.href = objectUrl
      link.download = `${resolvedInstrument.value?.display_symbol || currentAssetType.value}-research.${format === 'PDF' ? 'pdf' : 'md'}`
      link.click()
      URL.revokeObjectURL(objectUrl)
    } catch (error) {
      submissionError.value = errorToText(error)
    } finally {
      exporting.value = null
    }
  }

  async function openKnowledgeBasePublication() {
    if (!result.value?.report_id || !publishedDecision.value) return

    const requestGeneration = ++publicationGeneration
    publicationDialogVisible.value = true
    publicationError.value = ''
    publicationForm.targetRef = ''
    publicationForm.title = `${resolvedInstrument.value?.name || assetConfig.value.shortTitle}研究报告`
    knowledgeBases.value = []
    knowledgeBaseLoading.value = true
    try {
      const response = await knowledgeBaseApi.list({ limit: 100 })
      if (requestGeneration !== publicationGeneration || !publicationDialogVisible.value) return
      knowledgeBases.value = response.items
      if (response.items.length === 1) {
        publicationForm.targetRef = response.items[0].id
      }
    } catch (error) {
      if (requestGeneration === publicationGeneration && publicationDialogVisible.value) {
        publicationError.value = `无法读取知识库：${errorToText(error)}`
      }
    } finally {
      if (requestGeneration === publicationGeneration) {
        knowledgeBaseLoading.value = false
      }
    }
  }

  async function publishToKnowledgeBase() {
    const reportId = result.value?.report_id
    const targetRef = publicationForm.targetRef.trim()
    if (!reportId || !publishedDecision.value) {
      publicationError.value = '只有已发布的研究结论可以保存到知识库。'
      return
    }
    if (!targetRef) {
      publicationError.value = '请选择一个目标知识库。'
      return
    }

    const requestGeneration = ++publicationGeneration
    publicationLoading.value = true
    publicationError.value = ''
    try {
      const title = publicationForm.title.trim()
      const publication = await assetResearchApi.createReportPublication(
        reportId,
        {
          target_type: 'KNOWLEDGE_BASE',
          target_ref: targetRef,
          ...(title ? { title } : {}),
        },
        createIdempotencyKey('asset-publication'),
      )
      if (requestGeneration !== publicationGeneration) return
      if (publication.status === 'FAILED') {
        publicationError.value = publication.error_code || '保存到知识库失败，请稍后重试。'
        return
      }
      publicationDialogVisible.value = false
      submissionNotice.value =
        publication.status === 'SUCCEEDED'
          ? '已保存到知识库；保存的是已发布研究结论。'
          : '保存任务已提交；保存的是已发布研究结论。'
    } catch (error) {
      if (requestGeneration === publicationGeneration) {
        publicationError.value = errorToText(error)
      }
    } finally {
      if (requestGeneration === publicationGeneration) {
        publicationLoading.value = false
      }
    }
  }

  return {
    currentAssetType, assetConfig, form, positionOptions, depthOptions, requiresPositionQuantity,
    positionContextDowngraded, primaryModelCard, modelCardLoading, modelCardError,
    task, result, taskLoading, resolvedInstrument, instrumentCandidates,
    submissionNotice, submitting, exporting, publicationDialogVisible, publicationLoading,
    knowledgeBaseLoading, knowledgeBases, publicationError, publicationForm,
    signalHistory, signalSummary, signalEvidence, evidenceLoading, evidenceError,
    selectedHeadSpecHash, historyLoading, historyError, summaryLoading, summaryError,
    capabilityLoading, researchEnabled, candidateLoading, visibleError, publishedDecision,
    reportSections, reportRenderFailed, canCancel, availableHeadSpecHashes,
    evidenceSourceEntries, evidenceVersionEntries, capabilityMessage,
    submitAnalysis, searchCandidates, confirmCandidate, cancelTask, retryTask,
    selectScorecardCohort, exportReport, openKnowledgeBasePublication, publishToKnowledgeBase,
  }
}
