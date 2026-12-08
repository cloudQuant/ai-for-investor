<template>
  <section class="panel command-panel">
    <div class="panel-heading">
      <div>
        <p class="panel-kicker">
          {{ t('assetResearch.page.targetConfirmKicker') }}
        </p>
        <h3>{{ t('assetResearch.page.targetConfirmTitle') }}</h3>
      </div>
      <el-tag effect="plain">
        {{ assetConfig.identityLevelLabel }}
      </el-tag>
    </div>

    <div class="command-form">
      <label class="field instrument-input">
        <span>{{ assetConfig.identityLabel }}</span>
        <el-input
          :model-value="form.query"
          size="large"
          :placeholder="assetConfig.placeholder"
          clearable
          @update:model-value="emit('updateQuery', String($event ?? ''))"
          @keyup.enter="emit('search')"
        />
      </label>
      <label class="field">
        <span>{{ t('assetResearch.page.positionContext') }}</span>
        <el-select
          :model-value="form.positionContext"
          size="large"
          class="full-width"
          @update:model-value="emit('updatePositionContext', $event)"
        >
          <el-option
            v-for="item in positionOptions"
            :key="item.value"
            :label="item.label"
            :value="item.value"
          />
        </el-select>
      </label>
      <label
        v-if="requiresPositionQuantity"
        class="field position-quantity-input"
      >
        <span>{{ t('assetResearch.page.positionQuantity') }}</span>
        <el-input
          :model-value="form.positionQuantity"
          size="large"
          type="number"
          min="0"
          step="any"
          :placeholder="t('assetResearch.page.positionQuantityPlaceholder')"
          @update:model-value="emit('updatePositionQuantity', String($event ?? ''))"
        />
      </label>
      <label class="field">
        <span>{{ t('assetResearch.page.horizon') }}</span>
        <el-select
          :model-value="form.horizonCode"
          size="large"
          class="full-width"
          @update:model-value="emit('updateHorizonCode', String($event ?? 'standard'))"
        >
          <el-option
            :label="t('assetResearch.page.standardHorizon')"
            value="standard"
          />
        </el-select>
      </label>
      <label
        v-if="depthOptions.length"
        class="field depth-tier-input"
      >
        <span>{{ t('assetResearch.agentTimeline.depthLabel') }}</span>
        <el-select
          :model-value="form.depthTier ?? 'FAST'"
          size="large"
          class="full-width"
          @update:model-value="emit('updateDepthTier', $event)"
        >
          <el-option
            v-for="item in depthOptions"
            :key="item.value"
            :label="item.label"
            :value="item.value"
          />
        </el-select>
      </label>
      <el-button
        class="candidate-search"
        size="large"
        :loading="candidateLoading"
        :disabled="!form.query.trim() || capabilityLoading || !researchEnabled"
        @click="emit('search')"
      >
        {{ t('assetResearch.page.searchCandidates') }}
      </el-button>
      <el-button
        class="analysis-submit"
        type="primary"
        size="large"
        :loading="submitting || taskLoading"
        :disabled="!resolvedInstrument || capabilityLoading || !researchEnabled"
        @click="emit('submit')"
      >
        {{ t('assetResearch.page.startResearch', { title: assetConfig.shortTitle }) }}
      </el-button>
    </div>

    <div
      v-if="instrumentCandidates.length"
      class="instrument-candidates"
    >
      <p>{{ t('assetResearch.page.chooseCandidate') }}</p>
      <el-button
        v-for="candidate in instrumentCandidates"
        :key="`${candidate.canonical_id || candidate.symbol}:${candidate.market || ''}`"
        plain
        :loading="candidateLoading"
        @click="emit('confirm', candidate)"
      >
        {{ t('assetResearch.page.confirmCandidate') }} {{ candidate.symbol }} · {{ candidate.name }}{{ candidate.market ? ` · ${candidate.market}` : '' }}
      </el-button>
    </div>

    <p
      v-if="capabilityLoading"
      class="notice"
    >
      {{ t('assetResearch.page.verifyingCapability') }}
    </p>
    <p
      v-else-if="!researchEnabled"
      class="notice warning"
    >
      {{ capabilityMessage }}
    </p>

    <p
      v-if="submissionNotice"
      class="notice success"
    >
      {{ submissionNotice }}
    </p>
    <p
      v-if="visibleError"
      class="notice error"
    >
      {{ visibleError }}
    </p>

    <div
      v-if="resolvedInstrument"
      class="resolved-instrument"
    >
      <div>
        <span>{{ t('assetResearch.page.confirmedTarget') }}</span>
        <strong>{{ resolvedInstrument.display_symbol }} · {{ resolvedInstrument.name }}</strong>
      </div>
      <small>{{ resolvedInstrument.canonical_id }}</small>
    </div>
  </section>
</template>

<script setup lang="ts">
import { useI18n } from 'vue-i18n'

import type {
  AssetResearchDepthTier,
  InstrumentIdentity,
  InstrumentSearchCandidate,
} from '@/api/assetResearch'
import type { AssetConfig, PositionContext } from '@/views/investment/assetAnalysisCopy'

const { t } = useI18n()

export interface AssetTaskFormState {
  query: string
  positionContext: PositionContext
  positionQuantity: string
  horizonCode: string
  depthTier?: AssetResearchDepthTier
}

withDefaults(
  defineProps<{
    assetConfig: AssetConfig
    form: AssetTaskFormState
    positionOptions: Array<{ label: string; value: PositionContext }>
    depthOptions?: Array<{ label: string; value: AssetResearchDepthTier }>
    requiresPositionQuantity: boolean
    candidateLoading: boolean
    capabilityLoading: boolean
    researchEnabled: boolean
    submitting: boolean
    taskLoading: boolean
    instrumentCandidates: InstrumentSearchCandidate[]
    resolvedInstrument: InstrumentIdentity | null
    capabilityMessage: string
    submissionNotice: string
    visibleError: string
  }>(),
  {
    depthOptions: () => [],
  },
)

const emit = defineEmits<{
  search: []
  submit: []
  confirm: [candidate: InstrumentSearchCandidate]
  updateQuery: [value: string]
  updatePositionContext: [value: PositionContext]
  updatePositionQuantity: [value: string]
  updateHorizonCode: [value: string]
  updateDepthTier: [value: AssetResearchDepthTier]
}>()
</script>

<style scoped>
.panel {
  padding: 22px;
  border: 1px solid var(--el-border-color-light);
  border-radius: 14px;
  background: var(--el-bg-color);
  box-shadow: 0 8px 22px rgba(15, 23, 42, 0.04);
}
.panel-kicker {
  margin: 0 0 6px;
  color: var(--el-color-primary);
  font-size: 12px;
  font-weight: 700;
  letter-spacing: 0.08em;
}
h3, p { margin-top: 0; }
h3 { margin-bottom: 6px; font-size: 18px; }
.panel-heading { display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; }
.command-form {
  display: grid;
  grid-template-columns: minmax(210px, 1.8fr) minmax(125px, 1fr) minmax(115px, 0.85fr) minmax(130px, 0.95fr) auto;
  align-items: end;
  gap: 12px;
  margin-top: 20px;
}
.field { display: grid; gap: 7px; color: var(--el-text-color-regular); font-size: 13px; }
.field > span { font-weight: 600; }
.full-width { width: 100%; }
.analysis-submit {
  min-height: 40px;
  --el-button-bg-color: #2858c5;
  --el-button-border-color: #2858c5;
  --el-button-hover-bg-color: #1f4aa7;
  --el-button-hover-border-color: #1f4aa7;
  --el-button-active-bg-color: #183b89;
  --el-button-active-border-color: #183b89;
  --el-button-text-color: #ffffff;
}
.instrument-candidates {
  display: grid;
  gap: 8px;
  margin-top: 16px;
  padding: 12px;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 9px;
  background: var(--el-fill-color-lighter);
}
.instrument-candidates p { margin: 0; color: var(--el-text-color-regular); font-size: 13px; }
.notice { margin: 14px 0 0; font-size: 13px; }
.notice.success { color: #087443; }
.notice.error { color: var(--el-color-danger); }
.notice.warning { color: var(--el-color-warning); }
.resolved-instrument {
  display: grid;
  gap: 4px;
  margin-top: 16px;
  padding: 12px;
  border-radius: 9px;
  background: var(--el-fill-color-light);
}
.resolved-instrument div { display: flex; justify-content: space-between; gap: 12px; }
.resolved-instrument span,
.resolved-instrument small {
  color: var(--el-text-color-secondary);
  font-size: 12px;
  overflow-wrap: anywhere;
}
@media (max-width: 760px) {
  .panel-heading { align-items: flex-start; flex-direction: column; }
  .command-form { grid-template-columns: 1fr; }
  .resolved-instrument div { display: grid; }
}
</style>
