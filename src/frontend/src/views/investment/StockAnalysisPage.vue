<template>
  <div class="stock-analysis-page">
    <section class="command-surface">
      <div class="command-header">
        <div class="title-block">
          <span class="eyebrow">{{ t('stockAnalysis.eyebrow') }}</span>
          <h2>{{ t('stockAnalysis.title') }}</h2>
          <p>{{ t('stockAnalysis.subtitle') }}</p>
        </div>
        <div class="status-stack">
          <span class="status-caption">{{ t('stockAnalysis.taskStatus') }}</span>
          <el-tag
            :type="currentTask ? statusTagType(currentTask.status) : 'info'"
            effect="plain"
            round
          >
            {{ currentTask ? statusLabel(currentTask.status) : t('stockAnalysis.notSubmitted') }}
          </el-tag>
        </div>
      </div>

      <div class="hero-metrics">
        <div
          v-for="item in heroMetrics"
          :key="item.label"
          class="hero-metric"
        >
          <span>{{ item.label }}</span>
          <strong>{{ item.value }}</strong>
        </div>
      </div>

      <div class="command-bar">
        <label class="symbol-field">
          <span>{{ t('stockAnalysis.symbol') }}</span>
          <el-input
            v-model="form.symbol"
            size="large"
            :placeholder="t('stockAnalysis.symbolPlaceholder')"
            clearable
          />
        </label>

        <label class="compact-field">
          <span>{{ t('stockAnalysis.market') }}</span>
          <el-select
            v-model="form.marketType"
            size="large"
            class="full-width"
          >
            <el-option
              v-for="market in marketOptions"
              :key="market.value"
              :label="market.label"
              :value="market.value"
            />
          </el-select>
        </label>

        <label class="compact-field">
          <span>{{ t('stockAnalysis.analysisDate') }}</span>
          <el-date-picker
            v-model="form.analysisDate"
            size="large"
            type="date"
            value-format="YYYY-MM-DD"
            :placeholder="t('stockAnalysis.datePlaceholder')"
            class="full-width"
          />
        </label>

        <el-button
          type="primary"
          size="large"
          class="start-analysis-button"
          :loading="submitting"
          :disabled="!form.symbol.trim() || form.selectedModules.length === 0"
          @click="submitAnalysis"
        >
          <el-icon
            class="button-icon"
            aria-hidden="true"
          >
            <DataAnalysis />
          </el-icon>
          {{ t('stockAnalysis.startAnalysis') }}
        </el-button>
      </div>
    </section>

    <section class="analysis-workbench">
      <div class="workbench-main">
        <div class="analysis-panel">
          <div class="panel-head">
            <div>
              <span class="panel-kicker">{{ t('stockAnalysis.parametersKicker') }}</span>
              <h3>{{ t('stockAnalysis.configTitle') }}</h3>
            </div>
            <span class="panel-hint">{{ configHint }}</span>
          </div>

          <el-form
            class="analysis-form"
            label-position="top"
          >
            <div class="form-grid">
              <el-form-item>
                <span class="field-label">{{ t('stockAnalysis.researchDepth') }}</span>
                <el-select
                  v-model="form.researchDepth"
                  class="full-width"
                  :placeholder="t('stockAnalysis.depthPlaceholder')"
                >
                  <el-option
                    v-for="depth in depthOptions"
                    :key="depth.value"
                    :label="depth.label"
                    :value="depth.value"
                  />
                </el-select>
                <div class="depth-policy">
                  <span>{{ selectedDepthOption.description }}</span>
                  <strong>{{ selectedDepthOption.time }}</strong>
                </div>
              </el-form-item>

              <el-form-item>
                <span class="field-label">{{ t('stockAnalysis.model') }}</span>
                <el-select
                  v-model="form.modelId"
                  class="full-width"
                  :placeholder="t('stockAnalysis.defaultModel')"
                  clearable
                  :loading="loadingModels"
                >
                  <el-option
                    :label="t('stockAnalysis.defaultModel')"
                    value=""
                  />
                  <el-option
                    v-for="model in modelOptions"
                    :key="model.id"
                    :label="model.label"
                    :value="model.id"
                  />
                </el-select>
              </el-form-item>
            </div>

            <el-form-item>
              <div class="section-label-row">
                <span class="field-label">{{ t('stockAnalysis.modules') }}</span>
                <span>{{ moduleCoverageText }}</span>
              </div>
              <el-checkbox-group
                v-model="form.selectedModules"
                class="module-grid"
              >
                <el-checkbox
                  v-for="module in moduleOptions"
                  :key="module.value"
                  :value="module.value"
                  class="module-tile"
                >
                  <span class="module-name">{{ module.label }}</span>
                  <small>{{ module.description }}</small>
                </el-checkbox>
              </el-checkbox-group>
            </el-form-item>
          </el-form>
        </div>

        <section
          v-if="currentTask"
          class="runtime-panel"
        >
          <div class="runtime-head">
            <div>
              <span class="panel-kicker">{{ t('stockAnalysis.executionKicker') }}</span>
              <h3>{{ t('stockAnalysis.progressTitle', { symbol: currentTask.symbol }) }}</h3>
              <p>{{ currentTask.message || currentTask.current_step || t('stockAnalysis.runtimeFallback') }}</p>
            </div>
            <el-button
              v-if="canCancel"
              :loading="cancelling"
              @click="cancelTask"
            >
              {{ t('stockAnalysis.cancelTask') }}
            </el-button>
          </div>
          <el-progress
            :percentage="currentTask.progress"
            :stroke-width="10"
          />
          <div class="runtime-meta">
            <span>{{ t('stockAnalysis.runtimeMarket', { value: currentTask.market_type }) }}</span>
            <span>{{ t('stockAnalysis.runtimeDate', { value: currentTask.analysis_date }) }}</span>
            <span>{{ t('stockAnalysis.runtimeDepth', { value: currentTask.research_depth }) }}</span>
          </div>
        </section>

        <section
          v-if="!report"
          class="empty-panel"
        >
          <div class="empty-content">
            <span class="panel-kicker">{{ t('stockAnalysis.previewKicker') }}</span>
            <h3>{{ t('stockAnalysis.waitingTitle') }}</h3>
            <p>{{ t('stockAnalysis.waitingDesc') }}</p>
          </div>
          <div class="preview-steps">
            <span>{{ t('stockAnalysis.previewTechnical') }}</span>
            <span>{{ t('stockAnalysis.previewFundamentals') }}</span>
            <span>{{ t('stockAnalysis.previewNews') }}</span>
            <span>{{ t('stockAnalysis.previewRisk') }}</span>
          </div>
        </section>
      </div>

      <aside class="analysis-sidebar">
        <div class="side-panel">
          <div class="panel-head compact">
            <div>
              <span class="panel-kicker">{{ t('stockAnalysis.profileKicker') }}</span>
              <h3>{{ t('stockAnalysis.profileTitle') }}</h3>
            </div>
          </div>

          <dl class="profile-list">
            <div
              v-for="row in runProfileRows"
              :key="row.label"
            >
              <dt>{{ row.label }}</dt>
              <dd>{{ row.value }}</dd>
            </div>
          </dl>

          <p
            v-if="taskNotice"
            class="task-notice"
          >
            {{ taskNotice }}
          </p>
        </div>

        <div class="side-panel output-panel">
          <div>
            <span class="panel-kicker">{{ t('stockAnalysis.outputKicker') }}</span>
            <h3>{{ t('stockAnalysis.outputTitle') }}</h3>
          </div>
          <div class="output-grid">
            <span
              v-for="format in exportFormats"
              :key="format"
            >
              {{ format.toUpperCase() }}
            </span>
          </div>
        </div>
      </aside>
    </section>

    <section
      v-if="report"
      class="report-panel"
    >
      <div class="report-toolbar">
        <div>
          <h3>{{ t('stockAnalysis.reportTitle', { symbol: reportMeta.symbolName || currentTask?.symbol || '--' }) }}</h3>
          <p>{{ reportMeta.marketType }} · {{ reportMeta.analysisDate }} · {{ reportMeta.researchDepth }}</p>
        </div>
        <div
          v-if="currentTask?.report_id"
          class="export-actions"
        >
          <el-button
            v-for="format in exportFormats"
            :key="format"
            :loading="exporting === format"
            @click="downloadReport(format)"
          >
            {{ format.toUpperCase() }}
          </el-button>
        </div>
      </div>

      <div class="decision-grid">
        <div class="decision-card">
          <span>{{ t('stockAnalysis.investmentBias') }}</span>
          <strong>{{ decision.label || t('stockAnalysis.hold') }}</strong>
        </div>
        <div class="decision-card">
          <span>{{ t('stockAnalysis.confidence') }}</span>
          <strong>{{ formatPercent(decision.confidence_score) }}</strong>
        </div>
        <div class="decision-card">
          <span>{{ t('stockAnalysis.riskLevel') }}</span>
          <strong>{{ decision.risk_level || t('stockAnalysis.mediumRisk') }}</strong>
        </div>
        <div class="decision-card">
          <span>{{ t('stockAnalysis.targetPrice') }}</span>
          <strong>{{ decision.target_price ?? '--' }}</strong>
        </div>
      </div>

      <div
        v-if="decision.signal_action || decision.eligibility_status || decision.decision_policy_version"
        class="signal-decision-context"
      >
        <span>{{ t('stockAnalysis.signalEligibility') }}: {{ signalEligibilityLabel(decision.eligibility_status) }}</span>
        <span>{{ t('stockAnalysis.signalPolicyVersion') }}: {{ decision.decision_policy_version || '--' }}</span>
        <span>
          {{ t('stockAnalysis.signalQualityReasons') }}:
          {{ decision.quality_reasons?.length ? decision.quality_reasons.join('、') : t('stockAnalysis.signalNoQualityReason') }}
        </span>
      </div>

      <div class="executive-summary">
        <h4>{{ t('stockAnalysis.executiveSummary') }}</h4>
        <!-- eslint-disable vue/no-v-html -- renderReportMarkdown calls renderMarkdown, which returns DOMPurify-sanitized HTML. -->
        <div
          class="report-markdown-content"
          v-html="renderReportMarkdown(report.executive_summary || decision.reasoning || t('stockAnalysis.noSummary'))"
        />
        <!-- eslint-enable vue/no-v-html -->
      </div>

      <AgentDebateTimeline
        v-if="stockAgentPipeline"
        class="stock-agent-timeline"
        :pipeline="stockAgentPipeline"
      />

      <el-tabs
        v-model="activeReportTab"
        class="report-tabs"
      >
        <el-tab-pane
          v-for="section in reportSections"
          :key="section.id"
          :label="section.title"
          :name="section.id"
        >
          <article class="report-section">
            <div class="section-head">
              <h4>{{ section.title }}</h4>
              <el-tag
                v-if="typeof section.score === 'number'"
                size="small"
                effect="plain"
              >
                {{ t('stockAnalysis.score', { score: Math.round(section.score * 100) }) }}
              </el-tag>
            </div>
            <!-- eslint-disable vue/no-v-html -- renderReportMarkdown calls renderMarkdown, which returns DOMPurify-sanitized HTML. -->
            <div
              class="report-markdown-content"
              v-html="renderReportMarkdown(section.summary || t('stockAnalysis.noContent'))"
            />
            <!-- eslint-enable vue/no-v-html -->
            <ul v-if="section.findings.length > 1">
              <li
                v-for="finding in section.findings"
                :key="finding"
              >
                {{ finding }}
              </li>
            </ul>
          </article>
        </el-tab-pane>
      </el-tabs>
    </section>

    <section
      class="signal-evidence-grid"
      :aria-label="t('stockAnalysis.signalQualityTitle')"
    >
      <SignalQualityPanel
        :summary="signalSummary"
        :loading="signalEvidenceLoading"
      />
      <SignalHistoryPanel
        :items="signalHistory"
        :loading="signalEvidenceLoading"
      />
    </section>
  </div>
</template>

<script setup lang="ts">
import { computed, defineAsyncComponent } from 'vue'
import { DataAnalysis } from '@element-plus/icons-vue'

import { buildStockAgentPipelineMetadata } from '@/components/asset-research/agentDebateHelpers'
import SignalHistoryPanel from '@/components/stock-analysis/SignalHistoryPanel.vue'
import SignalQualityPanel from '@/components/stock-analysis/SignalQualityPanel.vue'
import { useStockAnalysisWorkspace } from '@/composables/useStockAnalysisWorkspace'

const AgentDebateTimeline = defineAsyncComponent(
  () => import('@/components/asset-research/AgentDebateTimeline.vue'),
)

const {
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
} = useStockAnalysisWorkspace()

const stockAgentPipeline = computed(() => buildStockAgentPipelineMetadata(report.value))

defineExpose({
  form,
  submitting,
  currentTask,
  analysisResult,
  signalHistory,
  signalSummary,
  loadSignalEvidence,
})
</script>

<style scoped>
.stock-analysis-page {
  display: grid;
  gap: 18px;
  max-width: 1480px;
  margin: 0 auto;
  color: var(--text-color-primary);
}

.command-surface,
.analysis-panel,
.side-panel,
.runtime-panel,
.report-panel,
.empty-panel {
  border: 1px solid var(--border-color);
  border-radius: 8px;
  background: var(--bg-color);
  box-shadow: 0 10px 28px var(--shadow-color);
}

.command-surface {
  padding: 20px;
}

.command-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 28px;
  padding-bottom: 18px;
  border-bottom: 1px solid var(--border-color-light);
}

.title-block {
  min-width: 0;
}

.eyebrow {
  display: inline-flex;
  margin-bottom: 8px;
  font-size: 13px;
  font-weight: 600;
  letter-spacing: 0;
  color: var(--primary-color);
}

.command-header h2,
.panel-head h3,
.runtime-head h3,
.report-toolbar h3,
.empty-panel h3 {
  margin: 0;
}

.command-header h2 {
  font-size: 24px;
  line-height: 1.25;
  color: var(--text-color-primary);
}

.command-header p,
.panel-head p,
.runtime-head p,
.report-toolbar p,
.empty-panel p {
  margin: 8px 0 0;
  color: var(--text-color-secondary);
  line-height: 1.6;
}

.status-stack {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 8px;
  min-width: 92px;
}

.status-caption {
  font-size: 12px;
  color: var(--text-color-secondary);
}

.hero-metrics {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 10px;
  margin-top: 16px;
}

.hero-metric {
  min-width: 0;
  padding: 12px;
  border: 1px solid var(--border-color-light);
  border-radius: 8px;
  background: var(--fill-color-lighter);
}

.hero-metric span {
  display: block;
  margin-bottom: 6px;
  color: var(--text-color-secondary);
  font-size: 12px;
  line-height: 1.3;
  overflow-wrap: anywhere;
}

.hero-metric strong {
  display: block;
  color: var(--text-color-primary);
  font-size: 16px;
  line-height: 1.25;
  overflow-wrap: anywhere;
}

.command-bar {
  display: grid;
  grid-template-columns: minmax(260px, 1fr) minmax(150px, 180px) minmax(180px, 220px) 180px;
  gap: 14px;
  align-items: end;
  padding-top: 18px;
}

.symbol-field,
.compact-field {
  display: block;
  min-width: 0;
}

.symbol-field > span,
.compact-field > span {
  display: block;
  margin-bottom: 7px;
  font-size: 12px;
  font-weight: 600;
  color: var(--text-color-secondary);
}

.button-icon {
  margin-right: 6px;
}

.analysis-workbench {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 340px;
  gap: 18px;
  align-items: start;
}

.signal-evidence-grid {
  display: grid;
  grid-template-columns: minmax(0, 0.9fr) minmax(0, 1.1fr);
  gap: 18px;
}

.workbench-main,
.analysis-sidebar {
  display: flex;
  flex-direction: column;
  gap: 18px;
}

.analysis-panel {
  padding: 20px;
}

.panel-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 18px;
}

.panel-head.compact {
  margin-bottom: 14px;
}

.panel-kicker {
  display: block;
  margin-bottom: 5px;
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0;
  color: var(--text-color-secondary);
}

.panel-head h3,
.output-panel h3 {
  font-size: 17px;
  color: var(--text-color-primary);
}

.panel-hint {
  padding: 5px 9px;
  border: 1px solid var(--border-color-light);
  border-radius: 999px;
  background: var(--fill-color-lighter);
  color: var(--text-color-regular);
  font-size: 12px;
  white-space: nowrap;
}

.analysis-form {
  display: flex;
  flex-direction: column;
  gap: 18px;
}

.field-label,
.section-label-row > span:first-child {
  display: block;
  margin-bottom: 8px;
  font-size: 13px;
  font-weight: 600;
  color: var(--text-color-primary);
}

.section-label-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  width: 100%;
  margin-bottom: 8px;
}

.section-label-row > span:last-child {
  color: var(--text-color-secondary);
  font-size: 12px;
  text-align: right;
  overflow-wrap: anywhere;
}

.form-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
}

.full-width {
  width: 100%;
}

.depth-policy {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-top: 8px;
  padding: 8px 10px;
  border: 1px solid var(--border-color-light);
  border-radius: 8px;
  background: var(--fill-color-lighter);
  color: var(--text-color-secondary);
  font-size: 12px;
  line-height: 1.5;
}

.depth-policy strong {
  flex: 0 0 auto;
  color: var(--primary-color);
  font-size: 12px;
}

.module-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
  gap: 10px;
  width: 100%;
}

.module-grid :deep(.el-checkbox.module-tile) {
  align-items: flex-start;
  min-height: 86px;
  height: auto;
  margin-right: 0;
  padding: 12px 10px;
  border: 1px solid var(--border-color-light);
  border-radius: 8px;
  background: var(--fill-color-lighter);
  white-space: normal;
  transition: border-color 0.18s ease, background-color 0.18s ease, box-shadow 0.18s ease;
}

.module-grid :deep(.el-checkbox.module-tile:hover) {
  border-color: var(--primary-color);
  background: var(--fill-color-light);
}

.module-grid :deep(.el-checkbox.is-checked.module-tile) {
  border-color: var(--primary-color);
  background: var(--fill-color-light);
  box-shadow: inset 0 0 0 1px var(--primary-color);
}

.module-grid :deep(.el-checkbox.is-checked.module-tile .el-checkbox__label),
.module-grid :deep(.el-checkbox.is-checked.module-tile .module-name),
.module-grid :deep(.el-checkbox.is-checked.module-tile small) {
  color: var(--text-color-primary);
}

.module-grid :deep(.el-checkbox__label) {
  min-width: 0;
  padding-left: 8px;
}

.module-name {
  display: block;
  margin-bottom: 5px;
  font-weight: 600;
  color: var(--text-color-primary);
}

.module-grid small {
  display: block;
  line-height: 1.5;
  color: var(--text-color-secondary);
}

.analysis-sidebar {
  position: sticky;
  top: 18px;
}

.side-panel {
  padding: 18px;
}

.profile-list {
  display: grid;
  gap: 0;
  margin: 0;
  border-top: 1px solid var(--border-color-light);
}

.profile-list div {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 14px;
  padding: 11px 0;
  border-bottom: 1px solid var(--border-color-light);
}

.profile-list dt {
  color: var(--text-color-secondary);
  font-size: 12px;
}

.profile-list dd {
  margin: 0;
  text-align: right;
  color: var(--text-color-primary);
  font-size: 13px;
  font-weight: 600;
  line-height: 1.45;
  overflow-wrap: anywhere;
}

.start-analysis-button {
  width: 100%;
  min-height: 40px;
}

.task-notice {
  margin: 14px 0 0;
  padding: 10px 12px;
  border-radius: 8px;
  border: 1px solid var(--success-border-color);
  background: var(--success-surface);
  color: var(--success-text-strong);
  font-size: 13px;
  font-weight: 600;
}

.output-panel {
  display: grid;
  gap: 14px;
}

.output-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
}

.output-grid span {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-height: 34px;
  border: 1px solid var(--border-color-light);
  border-radius: 8px;
  background: var(--fill-color-lighter);
  color: var(--text-color-regular);
  font-size: 12px;
  font-weight: 700;
}

.runtime-panel,
.report-panel,
.empty-panel {
  padding: 20px;
}

.runtime-head,
.report-toolbar {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 18px;
}

.runtime-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  margin-top: 14px;
  color: var(--text-color-secondary);
  font-size: 13px;
}

.runtime-meta span {
  padding: 5px 9px;
  border-radius: 999px;
  background: var(--fill-color-lighter);
}

.export-actions {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: 8px;
}

.decision-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 10px;
  margin-bottom: 16px;
}

.signal-decision-context {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 14px;
  margin: -6px 0 16px;
  color: var(--text-color-secondary);
  font-size: 12px;
  line-height: 1.5;
}

.signal-decision-context span {
  overflow-wrap: anywhere;
}

.decision-card {
  padding: 14px 16px;
  border: 1px solid var(--border-color-light);
  border-radius: 8px;
  background: var(--fill-color-lighter);
}

.decision-card span {
  display: block;
  margin-bottom: 6px;
  color: var(--text-color-secondary);
  font-size: 12px;
}

.decision-card strong {
  font-size: 18px;
  color: var(--text-color-primary);
  overflow-wrap: anywhere;
}

.executive-summary {
  margin-bottom: 18px;
  padding: 16px 18px;
  border: 1px solid var(--info-border-color);
  border-left: 4px solid var(--primary-color);
  border-radius: 8px;
  background: var(--info-surface);
}

.stock-agent-timeline {
  margin-bottom: 18px;
}

.executive-summary h4,
.report-section h4 {
  margin: 0 0 8px;
}

.report-markdown-content {
  line-height: 1.75;
  color: var(--text-color-regular);
  overflow-wrap: anywhere;
}

.report-markdown-content :deep(p),
.report-markdown-content :deep(ul),
.report-markdown-content :deep(ol),
.report-markdown-content :deep(blockquote) {
  margin: 0 0 12px;
}

.report-markdown-content :deep(p:last-child),
.report-markdown-content :deep(ul:last-child),
.report-markdown-content :deep(ol:last-child),
.report-markdown-content :deep(blockquote:last-child) {
  margin-bottom: 0;
}

.report-markdown-content :deep(h1),
.report-markdown-content :deep(h2),
.report-markdown-content :deep(h3),
.report-markdown-content :deep(h4) {
  margin: 18px 0 10px;
  color: var(--text-color-primary);
  line-height: 1.4;
}

.report-markdown-content :deep(h1:first-child),
.report-markdown-content :deep(h2:first-child),
.report-markdown-content :deep(h3:first-child),
.report-markdown-content :deep(h4:first-child) {
  margin-top: 0;
}

.report-markdown-content :deep(h1) { font-size: 18px; }
.report-markdown-content :deep(h2) { font-size: 17px; }
.report-markdown-content :deep(h3) { font-size: 16px; }
.report-markdown-content :deep(h4) { font-size: 15px; }

.report-markdown-content :deep(ul),
.report-markdown-content :deep(ol) {
  padding-left: 20px;
}

.report-markdown-content :deep(li + li) {
  margin-top: 6px;
}

.report-markdown-content :deep(hr) {
  margin: 16px 0;
  border: 0;
  border-top: 1px solid var(--border-color-light);
}

.report-markdown-content :deep(blockquote) {
  padding-left: 12px;
  border-left: 3px solid var(--primary-color);
  color: var(--text-color-secondary);
}

.report-tabs {
  margin-top: 8px;
}

.report-tabs :deep(.el-tabs__header) {
  margin-bottom: 0;
}

.report-tabs :deep(.el-tabs__nav-wrap::after) {
  height: 1px;
  background: var(--border-color-light);
}

.report-section {
  padding: 18px 2px 4px;
}

.section-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 8px;
}

.report-section ul {
  margin: 14px 0 0;
  padding-left: 18px;
  color: var(--text-color-regular);
  line-height: 1.7;
}

.empty-panel {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 24px;
  min-height: 150px;
}

.empty-content {
  max-width: 560px;
}

.preview-steps {
  display: grid;
  grid-template-columns: repeat(4, minmax(82px, 1fr));
  gap: 8px;
}

.preview-steps span {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-height: 38px;
  padding: 0 12px;
  border: 1px dashed var(--border-color);
  border-radius: 8px;
  background: var(--fill-color-lighter);
  color: var(--text-color-secondary);
  font-size: 13px;
  font-weight: 600;
  line-height: 1.35;
  text-align: center;
  overflow-wrap: normal;
}

.stock-analysis-page :deep(.el-form-item) {
  margin-bottom: 0;
}

.stock-analysis-page :deep(.el-input__wrapper),
.stock-analysis-page :deep(.el-select__wrapper) {
  background: var(--bg-color);
  box-shadow: 0 0 0 1px var(--border-color-light) inset;
}

.stock-analysis-page :deep(.el-input__wrapper:hover),
.stock-analysis-page :deep(.el-select__wrapper:hover) {
  box-shadow: 0 0 0 1px var(--primary-color) inset;
}

@media (max-width: 1180px) {
  .command-bar,
  .analysis-workbench,
  .signal-evidence-grid {
    grid-template-columns: 1fr;
  }

  .analysis-sidebar {
    position: static;
  }

  .module-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .hero-metrics,
  .decision-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .empty-panel {
    align-items: stretch;
    flex-direction: column;
  }

  .preview-steps {
    width: 100%;
  }
}

@media (max-width: 720px) {
  .command-header,
  .runtime-head,
  .report-toolbar,
  .empty-panel {
    flex-direction: column;
  }

  .form-grid,
  .module-grid,
  .hero-metrics,
  .decision-grid,
  .preview-steps {
    grid-template-columns: 1fr;
  }

  .command-surface,
  .analysis-panel,
  .side-panel,
  .runtime-panel,
  .report-panel,
  .empty-panel {
    padding: 18px;
  }

  .status-stack {
    align-items: flex-start;
  }

  .command-bar {
    gap: 12px;
  }

  .start-analysis-button,
  .export-actions :deep(.el-button) {
    width: 100%;
  }

  .depth-policy,
  .section-label-row,
  .profile-list div {
    align-items: flex-start;
    flex-direction: column;
  }

  .section-label-row > span:last-child,
  .profile-list dd {
    text-align: left;
  }
}
</style>
