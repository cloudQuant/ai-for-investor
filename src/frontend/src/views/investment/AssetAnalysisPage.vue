<template>
  <div class="asset-analysis-page">
    <section class="hero-panel">
      <div>
        <p class="eyebrow">
          {{ t('assetResearch.page.eyebrow') }}
        </p>
        <h2>{{ assetConfig.title }}</h2>
        <p class="subtitle">
          {{ assetConfig.description }}
        </p>
      </div>
      <div class="safety-notice">
        <strong>{{ t('assetResearch.page.researchOnly') }}</strong>
        <span>{{ t('assetResearch.page.publishedConclusionNote') }}</span>
      </div>
    </section>

    <section class="analysis-grid">
      <div class="main-column">
        <AssetTaskFormPanel
          :asset-config="assetConfig"
          :form="form"
          :position-options="positionOptions"
          :depth-options="depthOptions"
          :requires-position-quantity="requiresPositionQuantity"
          :candidate-loading="candidateLoading"
          :capability-loading="capabilityLoading"
          :research-enabled="researchEnabled"
          :submitting="submitting"
          :task-loading="taskLoading"
          :instrument-candidates="instrumentCandidates"
          :resolved-instrument="resolvedInstrument"
          :capability-message="capabilityMessage"
          :submission-notice="submissionNotice"
          :visible-error="visibleError"
          @search="searchCandidates"
          @submit="submitAnalysis"
          @confirm="confirmCandidate"
          @update-query="form.query = $event"
          @update-position-context="form.positionContext = $event"
          @update-position-quantity="form.positionQuantity = $event"
          @update-horizon-code="form.horizonCode = $event"
          @update-depth-tier="form.depthTier = $event"
        />

        <section class="panel asset-policy-panel">
          <div class="panel-heading">
            <div>
              <p class="panel-kicker">
                {{ t('assetResearch.page.assetGateKicker') }}
              </p>
              <h3>{{ assetConfig.requirement }}</h3>
            </div>
          </div>
          <div class="policy-grid">
            <div>
              <span>{{ t('assetResearch.page.researchFocus') }}</span>
              <strong>{{ assetConfig.focus }}</strong>
            </div>
            <div>
              <span>{{ t('assetResearch.page.identityMustContain') }}</span>
              <strong>{{ assetConfig.identityRequirement }}</strong>
            </div>
            <div>
              <span>{{ t('assetResearch.page.nonSubstitutable') }}</span>
              <strong>{{ assetConfig.nonSubstitutable }}</strong>
            </div>
          </div>
        </section>

        <section
          v-if="task"
          class="panel task-panel"
        >
          <div class="panel-heading">
            <div>
              <p class="panel-kicker">
                {{ t('assetResearch.page.taskStatus') }}
              </p>
              <h3>{{ statusLabel(task.status) }}</h3>
              <p>{{ task.message || task.error_code || t('assetResearch.page.waitingForLatestStatus') }}</p>
            </div>
            <el-button
              v-if="canCancel"
              :loading="taskLoading"
              @click="cancelTask"
            >
              {{ t('assetResearch.page.cancelTask') }}
            </el-button>
            <el-button
              v-else-if="task.status === 'FAILED'"
              :loading="taskLoading"
              @click="retryTask"
            >
              {{ t('assetResearch.page.retryTask') }}
            </el-button>
          </div>
          <el-progress
            :percentage="task.progress"
            :stroke-width="10"
            :aria-label="t('assetResearch.page.taskProgress')"
          />
          <p class="task-id">
            {{ t('assetResearch.page.taskId', { id: task.task_id }) }}
          </p>
        </section>

        <section
          v-if="publishedDecision"
          class="panel decision-panel"
        >
          <div class="panel-heading">
            <div>
              <p class="panel-kicker">
                {{ t('assetResearch.page.publishedDecision') }}
              </p>
              <h3>{{ recommendationLabel(publishedDecision.recommendation) }}</h3>
            </div>
            <el-tag
              :type="decisionTagType(publishedDecision.recommendation)"
              effect="plain"
            >
              {{ actionabilityLabel(publishedDecision.actionability) }}
            </el-tag>
          </div>

          <p
            v-if="positionContextDowngraded"
            class="notice warning position-downgraded-notice"
          >
            {{ t('assetResearch.page.positionContextDowngraded') }}
          </p>

          <div class="decision-grid">
            <div>
              <span>{{ t('assetResearch.page.marketView') }}</span>
              <strong>{{ marketViewLabel(publishedDecision.market_view) }}</strong>
            </div>
            <div>
              <span>{{ t('assetResearch.page.normalizedDirection') }}</span>
              <strong>{{ normalizedDirectionLabel(publishedDecision.normalized_direction) }}</strong>
            </div>
            <div>
              <span>{{ t('assetResearch.page.positionContext') }}</span>
              <strong>{{ positionContextLabel(publishedDecision.position_context) }}</strong>
            </div>
            <div>
              <span>{{ t('assetResearch.page.dataQuality') }}</span>
              <strong>{{ qualityLabel(publishedDecision.quality_status) }}</strong>
            </div>
            <div>
              <span>{{ t('assetResearch.page.positionIntent') }}</span>
              <strong>{{ tradeIntentLabel(publishedDecision.trade_intent) }}</strong>
            </div>
            <div>
              <span>{{ t('assetResearch.page.horizon') }}</span>
              <strong>{{ publishedDecision.horizon_code }}</strong>
            </div>
            <div>
              <span>{{ t('assetResearch.page.executionStatus') }}</span>
              <strong>{{ publishedDecision.execution_disabled ? t('assetResearch.page.disabled') : t('assetResearch.page.notApplicable') }}</strong>
            </div>
          </div>

          <p class="decision-safety">
            {{ decisionSafetyText(publishedDecision.actionability) }}
          </p>
          <div class="decision-invalidation">
            <span>{{ t('assetResearch.page.invalidationConditions') }}</span>
            <ul v-if="publishedDecision.invalidation_conditions?.length">
              <li
                v-for="condition in publishedDecision.invalidation_conditions"
                :key="condition"
              >
                {{ condition }}
              </li>
            </ul>
            <p v-else>
              {{ t('assetResearch.page.noPublicInvalidation') }}
            </p>
          </div>
          <div
            v-if="publishedDecision.reason_codes.length"
            class="reason-codes"
          >
            <span
              v-for="code in publishedDecision.reason_codes"
              :key="code"
            >{{ code }}</span>
          </div>
        </section>

        <FuturesPanel
          v-if="currentAssetType === 'futures' && publishedDecision"
          :identity="resolvedInstrument"
          :details="publishedDecision.asset_details"
        />
        <BondPanel
          v-else-if="currentAssetType === 'bond' && publishedDecision"
          :details="publishedDecision.asset_details"
        />
        <ModelCardPanel
          v-if="publishedDecision"
          class="panel model-card-panel-wrap"
          :model-card="primaryModelCard"
        />

        <MultiHorizonProbMatrix
          v-if="showMultiHorizonWorkspace"
          :forecasts="orderedTermForecasts"
          :loading="termForecastsLoading"
          :error="termForecastsError"
        />
        <PriceFanChart
          v-if="showMultiHorizonWorkspace && orderedTermForecasts.length"
          v-model:active-axis="activeAxisMode"
          :forecasts="orderedTermForecasts"
          :reference-series="referenceSeries"
          :auxiliary-options="availableAuxiliaryMetrics"
          :has-price-quantiles="hasPriceQuantiles"
        />
        <AgentDebateTimeline
          v-if="showAgentDebateTimeline"
          :pipeline="result?.report?.agent_pipeline ?? null"
          :sections="reportSections"
        />

        <section
          v-if="result?.prediction_id"
          class="panel report-panel"
        >
          <div class="panel-heading">
            <div>
              <p class="panel-kicker">
                {{ t('assetResearch.page.reportKicker') }}
              </p>
              <h3>{{ resolvedInstrument?.name || assetConfig.shortTitle }}</h3>
            </div>
            <div
              v-if="result?.report_id"
              class="export-actions"
            >
              <el-button
                :loading="exporting === 'MARKDOWN'"
                @click="exportReport('MARKDOWN')"
              >
                Markdown
              </el-button>
              <el-button
                :loading="exporting === 'PDF'"
                @click="exportReport('PDF')"
              >
                PDF
              </el-button>
              <el-button
                v-if="publishedDecision"
                @click="openKnowledgeBasePublication"
              >
                {{ t('assetResearch.page.saveToKb') }}
              </el-button>
            </div>
          </div>
          <template v-if="reportSections.length">
            <article
              v-for="section in reportSections"
              :key="section.section_id"
              class="report-section"
            >
              <div class="section-title-row">
                <h4>{{ section.title }}</h4>
                <el-tag
                  v-if="degradedReasonForSection(section.section_id)"
                  type="warning"
                  size="small"
                  effect="plain"
                >
                  {{ t('assetResearch.agentTimeline.chapterDegradedTag', { code: degradedReasonForSection(section.section_id) }) }}
                </el-tag>
              </div>
              <!-- eslint-disable vue/no-v-html -- renderReportMarkdown calls renderMarkdown, which returns DOMPurify-sanitized HTML. -->
              <div
                class="report-markdown"
                v-html="renderReportMarkdown(section.markdown)"
              />
              <!-- eslint-enable vue/no-v-html -->
              <div
                v-if="section.evidence_ids?.length"
                class="report-evidence-ids"
              >
                <span>{{ t('assetResearch.page.evidenceIds') }}</span>
                <code
                  v-for="evidenceId in section.evidence_ids"
                  :key="evidenceId"
                >{{ evidenceId }}</code>
              </div>
            </article>
            <p
              v-if="result?.report?.disclaimer"
              class="disclaimer"
            >
              {{ result.report.disclaimer }}
            </p>
          </template>
          <p
            v-else-if="reportRenderFailed"
            class="notice error"
          >
            {{ t('assetResearch.page.reportRenderFailed') }}
          </p>
          <p
            v-else
            class="empty-copy"
          >
            {{ t('assetResearch.page.noReportBody') }}
          </p>
        </section>

        <section
          v-if="result?.prediction_id || evidenceLoading || evidenceError"
          class="panel evidence-panel"
        >
          <div class="panel-heading compact">
            <div>
              <p class="panel-kicker">
                {{ t('assetResearch.page.publicEvidenceKicker') }}
              </p>
              <h3>{{ t('assetResearch.page.evidenceTitle') }}</h3>
            </div>
          </div>
          <p
            v-if="evidenceLoading"
            class="empty-copy"
          >
            {{ t('assetResearch.page.loadingEvidence') }}
          </p>
          <p
            v-else-if="evidenceError"
            class="notice error"
          >
            {{ evidenceError }}
          </p>
          <template v-else-if="signalEvidence">
            <dl class="evidence-list">
              <div v-if="signalEvidence.source_snapshot_hash">
                <dt>{{ t('assetResearch.page.snapshotHash') }}</dt>
                <dd class="evidence-hash">
                  {{ signalEvidence.source_snapshot_hash }}
                </dd>
              </div>
              <div
                v-for="entry in evidenceSourceEntries"
                :key="`source:${entry.key}`"
              >
                <dt>{{ t('assetResearch.page.sourceLabel', { key: entry.key }) }}</dt>
                <dd>{{ entry.value }}</dd>
              </div>
              <div
                v-for="entry in evidenceVersionEntries"
                :key="`version:${entry.key}`"
              >
                <dt>{{ t('assetResearch.page.versionLabel', { key: entry.key }) }}</dt>
                <dd>{{ entry.value }}</dd>
              </div>
            </dl>
            <div
              v-if="signalEvidence.license_tags.length || signalEvidence.reason_codes.length"
              class="evidence-tags"
            >
              <span
                v-for="tag in signalEvidence.license_tags"
                :key="`license:${tag}`"
              >{{ t('assetResearch.page.licenseLabel', { tag }) }}</span>
              <span
                v-for="reasonCode in signalEvidence.reason_codes"
                :key="`reason:${reasonCode}`"
              >{{ reasonCode }}</span>
            </div>
            <p class="evidence-note">
              {{ t('assetResearch.page.evidenceNote') }}
            </p>
          </template>
        </section>
      </div>

      <aside class="side-column">
        <section class="panel scorecard-panel">
          <div class="panel-heading compact">
            <div>
              <p class="panel-kicker">
                {{ t('assetResearch.page.scorecardKicker') }}
              </p>
              <h3>{{ t('assetResearch.page.scorecardTitle') }}</h3>
            </div>
          </div>
          <el-select
            v-if="availableHeadSpecHashes.length > 1"
            v-model="selectedHeadSpecHash"
            class="scorecard-cohort-select"
            :aria-label="t('assetResearch.page.cohortAria')"
            @change="selectScorecardCohort"
          >
            <el-option
              v-for="headSpecHash in availableHeadSpecHashes"
              :key="headSpecHash"
              :label="t('assetResearch.page.cohortLabel', { hash: shortHeadSpecHash(headSpecHash) })"
              :value="headSpecHash"
            />
          </el-select>
          <p
            v-if="summaryLoading"
            class="empty-copy"
          >
            {{ t('assetResearch.page.loadingScorecard') }}
          </p>
          <p
            v-else-if="summaryError"
            class="notice error"
          >
            {{ summaryError }}
          </p>
          <dl
            v-else-if="signalSummary"
            class="scorecard-list"
          >
            <div><dt>{{ t('assetResearch.page.generatedThisCohort') }}</dt><dd>{{ signalSummary.generated_count }}</dd></div>
            <div><dt>{{ t('assetResearch.page.historicalTotal') }}</dt><dd>{{ signalSummary.total_generated_count }}</dd></div>
            <div><dt>{{ t('assetResearch.page.scorable') }}</dt><dd>{{ signalSummary.scorable_count }}</dd></div>
            <div><dt>{{ t('assetResearch.page.coverageRate') }}</dt><dd>{{ formatPercent(signalSummary.coverage_rate) }}</dd></div>
            <div><dt>{{ t('assetResearch.page.maturityRate') }}</dt><dd>{{ formatPercent(signalSummary.maturity_rate) }}</dd></div>
            <div><dt>{{ t('assetResearch.page.actionedSuccessRate') }}</dt><dd>{{ formatPercent(signalSummary.actioned_success_rate) }}</dd></div>
            <div><dt>{{ t('assetResearch.page.brierScore') }}</dt><dd>{{ formatScore(signalSummary.brier_score) }}</dd></div>
            <div><dt>{{ t('assetResearch.page.brierSkillScore') }}</dt><dd>{{ formatPercent(signalSummary.brier_skill_score) }}</dd></div>
            <div><dt>{{ t('assetResearch.page.averageNetReturn') }}</dt><dd>{{ formatPercent(signalSummary.average_net_return) }}</dd></div>
            <div><dt>{{ t('assetResearch.page.maxDrawdown') }}</dt><dd>{{ formatPercent(signalSummary.max_drawdown) }}</dd></div>
          </dl>
          <p
            v-if="!summaryLoading && !summaryError && signalSummary?.calibration_bins?.length"
            class="calibration-copy"
          >
            {{ t('assetResearch.page.calibration', { bins: calibrationSummary(signalSummary.calibration_bins) }) }}
          </p>
          <p
            v-else-if="!summaryLoading && !summaryError"
            class="empty-copy"
          >
            {{ t('assetResearch.page.scorecardHint') }}
          </p>
          <p class="scorecard-note">
            {{ t('assetResearch.page.scorecardNote') }}
          </p>
        </section>

        <section class="panel history-panel">
          <div class="panel-heading compact">
            <div>
              <p class="panel-kicker">
                {{ t('assetResearch.page.historyKicker') }}
              </p>
              <h3>{{ t('assetResearch.page.historyTitle') }}</h3>
            </div>
          </div>
          <p
            v-if="historyLoading"
            class="empty-copy"
          >
            {{ t('assetResearch.page.loadingHistory') }}
          </p>
          <p
            v-else-if="historyError"
            class="notice error"
          >
            {{ historyError }}
          </p>
          <ul
            v-else-if="signalHistory.length"
            class="history-list"
          >
            <li
              v-for="item in signalHistory"
              :key="item.prediction_id"
            >
              <strong>{{ recommendationLabel(item.published_decision.recommendation) }}</strong>
              <span>
                {{ formatDate(item.as_of_at) }} · {{ actionabilityLabel(item.actionability) }} ·
                {{ item.owner_scope === 'PUBLIC_SHADOW' ? t('assetResearch.page.publicShadow') : t('assetResearch.page.myResearch') }}
              </span>
            </li>
          </ul>
          <p
            v-else
            class="empty-copy"
          >
            {{ t('assetResearch.page.noHistory') }}
          </p>
        </section>
      </aside>
    </section>

    <section
      v-if="publicationDialogVisible"
      class="publication-dialog-shell"
    >
      <el-dialog
        v-model="publicationDialogVisible"
        :title="t('assetResearch.page.dialogTitle')"
        width="520px"
        :close-on-click-modal="false"
      >
        <p class="publication-dialog-copy">
          {{ t('assetResearch.page.dialogCopy') }}
        </p>
        <label class="publication-field">
          <span>{{ t('assetResearch.page.targetKb') }}</span>
          <p
            v-if="knowledgeBaseLoading"
            class="empty-copy"
          >
            {{ t('assetResearch.page.loadingKb') }}
          </p>
          <select
            v-else
            v-model="publicationForm.targetRef"
            class="knowledge-base-select"
            :aria-label="t('assetResearch.page.targetKb')"
            :disabled="publicationLoading || !knowledgeBases.length"
          >
            <option
              disabled
              value=""
            >
              {{ t('assetResearch.page.selectKb') }}
            </option>
            <option
              v-for="knowledgeBase in knowledgeBases"
              :key="knowledgeBase.id"
              :value="knowledgeBase.id"
            >
              {{ knowledgeBase.name }}
            </option>
          </select>
          <p
            v-if="!knowledgeBaseLoading && !knowledgeBases.length"
            class="empty-copy"
          >
            {{ t('assetResearch.page.noWritableKb') }}
          </p>
        </label>
        <label class="publication-field publication-title">
          <span>{{ t('assetResearch.page.titleOptional') }}</span>
          <el-input
            v-model="publicationForm.title"
            :disabled="publicationLoading"
            maxlength="500"
            :placeholder="t('assetResearch.page.titlePlaceholder')"
          />
        </label>
        <p
          v-if="publicationError"
          class="publication-error"
        >
          {{ publicationError }}
        </p>
        <template #footer>
          <el-button
            :disabled="publicationLoading"
            @click="publicationDialogVisible = false"
          >
            {{ t('assetResearch.page.cancel') }}
          </el-button>
          <el-button
            type="primary"
            :loading="publicationLoading"
            :disabled="knowledgeBaseLoading || !publicationForm.targetRef"
            @click="publishToKnowledgeBase"
          >
            {{ t('assetResearch.page.confirmSave') }}
          </el-button>
        </template>
      </el-dialog>
    </section>
  </div>
</template>

<script setup lang="ts">
import { computed, defineAsyncComponent } from 'vue'
import { useI18n } from 'vue-i18n'

import AssetTaskFormPanel from '@/components/asset-research/AssetTaskFormPanel.vue'
import BondPanel from '@/components/asset-research/BondPanel.vue'
import FuturesPanel from '@/components/asset-research/FuturesPanel.vue'
import ModelCardPanel from '@/components/asset-research/ModelCardPanel.vue'
import { useAssetAnalysisWorkspace } from '@/composables/useAssetAnalysisWorkspace'
import { useAssetTermForecasts } from '@/composables/useAssetTermForecasts'

const MultiHorizonProbMatrix = defineAsyncComponent(
  () => import('@/components/asset-research/MultiHorizonProbMatrix.vue'),
)
const PriceFanChart = defineAsyncComponent(
  () => import('@/components/asset-research/PriceFanChart.vue'),
)
const AgentDebateTimeline = defineAsyncComponent(
  () => import('@/components/asset-research/AgentDebateTimeline.vue'),
)
import {
  actionabilityLabel,
  calibrationSummary,
  decisionSafetyText,
  decisionTagType,
  formatDate,
  formatPercent,
  formatScore,
  marketViewLabel,
  normalizedDirectionLabel,
  positionContextLabel,
  qualityLabel,
  recommendationLabel,
  renderReportMarkdown,
  shortHeadSpecHash,
  statusLabel,
  tradeIntentLabel,
} from '@/views/investment/assetAnalysisCopy'

const { t, locale } = useI18n()
const props = withDefaults(defineProps<{ assetType?: string }>(), { assetType: 'bond' })

const {
  currentAssetType,
  assetConfig,
  form,
  positionOptions,
  depthOptions,
  requiresPositionQuantity,
  positionContextDowngraded,
  primaryModelCard,
  task,
  result,
  taskLoading,
  resolvedInstrument,
  instrumentCandidates,
  submissionNotice,
  submitting,
  exporting,
  publicationDialogVisible,
  publicationLoading,
  knowledgeBaseLoading,
  knowledgeBases,
  publicationError,
  publicationForm,
  signalHistory,
  signalSummary,
  signalEvidence,
  evidenceLoading,
  evidenceError,
  selectedHeadSpecHash,
  historyLoading,
  historyError,
  summaryLoading,
  summaryError,
  capabilityLoading,
  researchEnabled,
  candidateLoading,
  visibleError,
  publishedDecision,
  reportSections,
  reportRenderFailed,
  canCancel,
  availableHeadSpecHashes,
  evidenceSourceEntries,
  evidenceVersionEntries,
  capabilityMessage,
  submitAnalysis,
  searchCandidates,
  confirmCandidate,
  cancelTask,
  retryTask,
  selectScorecardCohort,
  exportReport,
  openKnowledgeBasePublication,
  publishToKnowledgeBase,
} = useAssetAnalysisWorkspace(
  () => props.assetType,
  (key, params) => (params ? t(key, params) : t(key)),
  () => String(locale.value || 'zh-CN'),
)

const {
  orderedTermForecasts,
  referenceSeries,
  termForecastsLoading,
  termForecastsError,
  activeAxisMode,
  availableAuxiliaryMetrics,
  hasPriceQuantiles,
  showMultiHorizonWorkspace,
} = useAssetTermForecasts(
  () => result.value,
  (key, params) => (params ? t(key, params) : t(key)),
)

const showAgentDebateTimeline = computed(
  () =>
    Boolean(result.value?.report?.agent_pipeline)
    || reportSections.value.some((sec) => Boolean(sec.claims?.length)),
)

function degradedReasonForSection(sectionId: string): string | null {
  const match = result.value?.report?.agent_pipeline?.degraded_sections?.find(
    (item) => item.section_id === sectionId,
  )
  return match?.fallback_reason_code ?? null
}

defineExpose({ form })
</script>

<style scoped>
.asset-analysis-page {
  display: grid;
  gap: 20px;
  padding: 4px;
  color: var(--el-text-color-primary);
  --el-color-primary: #2858c5;
}

.hero-panel,
.panel {
  border: 1px solid var(--el-border-color-light);
  border-radius: 14px;
  background: var(--el-bg-color);
  box-shadow: 0 8px 22px rgba(15, 23, 42, 0.04);
}

.hero-panel {
  display: flex;
  justify-content: space-between;
  gap: 24px;
  align-items: center;
  padding: 26px;
  background: linear-gradient(130deg, rgba(59, 130, 246, 0.08), rgba(15, 118, 110, 0.06));
}

.eyebrow,
.panel-kicker {
  margin: 0 0 6px;
  color: var(--el-color-primary);
  font-size: 12px;
  font-weight: 700;
  letter-spacing: 0.08em;
}

h2,
h3,
h4,
p { margin-top: 0; }
h2 { margin-bottom: 8px; }
h3 { margin-bottom: 6px; font-size: 18px; }
.subtitle { margin-bottom: 0; color: var(--el-text-color-regular); }

.safety-notice {
  display: grid;
  gap: 4px;
  max-width: 360px;
  padding: 14px 16px;
  border: 1px solid rgba(245, 158, 11, 0.35);
  border-radius: 10px;
  background: rgba(254, 243, 199, 0.45);
  color: #92400e;
  font-size: 13px;
}

.analysis-grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 290px;
  gap: 20px;
}
.main-column,
.side-column { display: grid; align-content: start; gap: 20px; min-width: 0; }
.panel { padding: 22px; }
.panel-heading { display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; }
.panel-heading.compact { align-items: center; }
.panel-heading > div > p:last-child { margin-bottom: 0; color: var(--el-text-color-regular); font-size: 13px; }

.notice { margin: 14px 0 0; font-size: 13px; }
.notice.success { color: #087443; }
.notice.error { color: var(--el-color-danger); }
.notice.warning { color: var(--el-color-warning); }

.policy-grid, .decision-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px; }
.policy-grid { margin-top: 18px; }
.policy-grid > div, .decision-grid > div { display: grid; gap: 6px; padding: 12px; border-radius: 9px; background: var(--el-fill-color-light); }
.policy-grid span, .decision-grid span { color: var(--el-text-color-secondary); font-size: 12px; }
.policy-grid strong { font-size: 13px; line-height: 1.5; }
.decision-grid { grid-template-columns: repeat(4, minmax(0, 1fr)); margin-top: 18px; }
.decision-grid strong { font-size: 15px; }
.decision-panel :deep(.el-tag--info) {
  --el-tag-text-color: #3a4352;
  --el-tag-bg-color: #eef2f6;
  --el-tag-border-color: #aeb7c5;
  color: #3a4352;
  background-color: #eef2f6;
  border-color: #aeb7c5;
}
.decision-panel :deep(.el-tag--info .el-tag__content) {
  color: #3a4352;
}

.task-panel :deep(.el-progress) { margin-top: 16px; }
.task-id { margin: 12px 0 0; color: var(--el-text-color-secondary); font-size: 12px; overflow-wrap: anywhere; }
.decision-safety { margin: 16px 0 0; color: var(--el-text-color-regular); font-size: 13px; line-height: 1.65; }
.decision-invalidation { display: grid; gap: 8px; margin-top: 14px; padding: 12px; border-radius: 9px; background: var(--el-fill-color-light); }
.decision-invalidation > span { color: var(--el-text-color-secondary); font-size: 12px; font-weight: 600; }
.decision-invalidation p, .decision-invalidation ul { margin: 0; color: var(--el-text-color-regular); font-size: 13px; line-height: 1.6; }
.decision-invalidation ul { padding-left: 18px; }
.reason-codes { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 12px; }
.reason-codes span { padding: 4px 8px; border-radius: 999px; background: var(--el-fill-color-light); color: var(--el-text-color-secondary); font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 11px; }

.export-actions { display: flex; gap: 8px; }
.report-evidence-ids { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; margin-top: 12px; color: var(--el-text-color-secondary); font-size: 12px; }
.report-evidence-ids code, .evidence-tags span { padding: 3px 7px; border-radius: 999px; background: var(--el-fill-color-light); color: var(--el-text-color-secondary); font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 11px; }
.evidence-list { display: grid; gap: 10px; margin: 18px 0 0; }
.evidence-list div { display: grid; gap: 4px; }
.evidence-list dt { color: var(--el-text-color-secondary); font-size: 12px; }
.evidence-list dd { margin: 0; overflow-wrap: anywhere; font-size: 13px; }
.evidence-hash { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 11px !important; }
.evidence-tags { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 14px; }
.evidence-note { margin: 14px 0 0; color: var(--el-text-color-secondary); font-size: 12px; line-height: 1.6; }
.publication-dialog-copy { margin: 0 0 16px; color: var(--el-text-color-regular); font-size: 13px; line-height: 1.65; }
.publication-field { display: grid; gap: 8px; margin-top: 16px; color: var(--el-text-color-regular); font-size: 13px; }
.publication-field > span { font-weight: 600; }
.knowledge-base-select { width: 100%; min-height: 40px; padding: 0 10px; border: 1px solid var(--el-border-color); border-radius: 4px; background: var(--el-bg-color); color: var(--el-text-color-primary); }
.publication-error { margin: 16px 0 0; color: var(--el-color-danger); font-size: 13px; }
.report-section + .report-section { margin-top: 20px; padding-top: 20px; border-top: 1px solid var(--el-border-color-lighter); }
.section-title-row { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px; margin-bottom: 10px; }
.section-title-row h4 { margin-bottom: 0; }
.report-markdown { color: var(--el-text-color-regular); line-height: 1.7; overflow-wrap: anywhere; }
.report-markdown :deep(p:last-child) { margin-bottom: 0; }
.disclaimer { margin: 18px 0 0; color: var(--el-text-color-secondary); font-size: 12px; }

.scorecard-list { display: grid; gap: 10px; margin: 18px 0 0; }
.scorecard-list div { display: flex; justify-content: space-between; gap: 12px; }
.scorecard-list dt { color: var(--el-text-color-secondary); font-size: 13px; }
.scorecard-list dd { margin: 0; font-weight: 700; }
.scorecard-cohort-select { width: 100%; margin: 14px 0 2px; }
.scorecard-note, .empty-copy, .calibration-copy { margin: 16px 0 0; color: var(--el-text-color-secondary); font-size: 12px; line-height: 1.6; }
.history-list { display: grid; gap: 10px; padding: 0; margin: 18px 0 0; list-style: none; }
.history-list li { display: grid; gap: 3px; padding-bottom: 10px; border-bottom: 1px solid var(--el-border-color-lighter); }
.history-list span { color: var(--el-text-color-secondary); font-size: 12px; }

@media (max-width: 1100px) {
  .analysis-grid { grid-template-columns: 1fr; }
  .side-column { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@media (max-width: 760px) {
  .hero-panel, .panel-heading { align-items: flex-start; flex-direction: column; }
  .policy-grid, .decision-grid, .side-column { grid-template-columns: 1fr; }
  .safety-notice { max-width: none; }
}
</style>
