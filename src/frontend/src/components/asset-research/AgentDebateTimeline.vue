<template>
  <section
    v-if="hasVisibleContent"
    class="panel agent-debate-timeline"
    data-testid="agent-debate-timeline"
    :aria-label="t('assetResearch.agentTimeline.title')"
  >
    <div class="timeline-header">
      <div>
        <p class="panel-kicker">
          {{ t('assetResearch.agentTimeline.kicker') }}
        </p>
        <h3>{{ t('assetResearch.agentTimeline.title') }}</h3>
        <p class="timeline-subtitle">
          {{ t('assetResearch.agentTimeline.subtitle') }}
        </p>
      </div>
      <div class="header-badges">
        <el-tag
          v-if="pipeline"
          effect="plain"
          size="small"
          class="depth-badge"
        >
          {{ depthTierLabel(pipeline.depth_tier) }}
        </el-tag>
        <el-tag
          effect="plain"
          type="info"
          size="small"
        >
          {{ t('assetResearch.agentTimeline.researchOnlyBadge') }}
        </el-tag>
      </div>
    </div>

    <div
      v-if="pipeline"
      class="pipeline-metrics"
    >
      <div class="metric-pill">
        <span>{{ t('assetResearch.agentTimeline.verifiedChapters') }}</span>
        <strong>{{ pipeline.verified_agent_section_count }}</strong>
      </div>
      <div class="metric-pill">
        <span>{{ t('assetResearch.agentTimeline.degradedChapters') }}</span>
        <strong :class="{ 'has-degraded': pipeline.degraded_section_count > 0 }">
          {{ pipeline.degraded_section_count }}
        </strong>
      </div>
      <div class="metric-pill">
        <span>{{ t('assetResearch.agentTimeline.totalLatency') }}</span>
        <strong>{{ Math.round(pipeline.total_latency_ms) }} ms</strong>
      </div>
      <div
        v-if="pipeline.wall_clock_timed_out"
        class="metric-pill fuse-triggered"
        role="status"
      >
        <span>{{ t('assetResearch.agentTimeline.wallClockStatus') }}</span>
        <strong>{{ t('assetResearch.agentTimeline.wallClockTimedOut') }}</strong>
      </div>
    </div>

    <div
      v-if="groupedStages.length"
      class="stage-timeline-grid"
    >
      <article
        v-for="bucket in groupedStages"
        :key="bucket.stageId"
        class="stage-card"
      >
        <div class="stage-card-head">
          <span class="stage-step-index">{{ bucket.stageOrder }}</span>
          <h4>{{ stageTitle(bucket.stageId) }}</h4>
        </div>
        <ul class="stage-agent-list">
          <li
            v-for="agent in bucket.agents"
            :key="`${bucket.stageId}:${agent.agent_id}`"
            class="stage-agent-item"
          >
            <div class="agent-main">
              <strong>{{ agent.role_title || agent.agent_id }}</strong>
              <code>{{ agent.agent_id }}</code>
            </div>
            <div class="agent-meta">
              <span
                class="status-pill"
                :class="statusClass(agent.status)"
              >
                {{ agentStatusLabel(agent.status) }}
              </span>
              <small v-if="agent.latency_ms > 0">{{ Math.round(agent.latency_ms) }} ms</small>
              <code
                v-if="agent.error_code"
                class="agent-error-code"
              >{{ agent.error_code }}</code>
            </div>
          </li>
        </ul>
      </article>
    </div>

    <div
      v-if="debatePair"
      class="debate-comparison"
    >
      <h4 class="subsection-title">
        {{ t('assetResearch.agentTimeline.debateTitle') }}
      </h4>
      <div class="debate-grid">
        <article
          v-if="debatePair.bullText"
          class="debate-card bull"
        >
          <div class="debate-card-head">
            <strong>{{ t('assetResearch.agentTimeline.bullTitle') }}</strong>
            <code>{{ debatePair.bullAgentId }}</code>
          </div>
          <p>{{ debatePair.bullText }}</p>
        </article>
        <article
          v-if="debatePair.bearText"
          class="debate-card bear"
        >
          <div class="debate-card-head">
            <strong>{{ t('assetResearch.agentTimeline.bearTitle') }}</strong>
            <code>{{ debatePair.bearAgentId }}</code>
          </div>
          <p>{{ debatePair.bearText }}</p>
        </article>
      </div>
    </div>

    <div
      v-if="degradedItems.length"
      class="degraded-sections-banner"
      role="status"
    >
      <h4 class="subsection-title">
        {{ t('assetResearch.agentTimeline.degradedListTitle') }}
      </h4>
      <ul class="degraded-list">
        <li
          v-for="item in degradedItems"
          :key="`${item.section_id}:${item.fallback_reason_code}`"
          class="degraded-item"
        >
          <strong>{{ sectionTitleById(item.section_id) }}</strong>
          <span>{{ t('assetResearch.agentTimeline.degradedByAgent', { agent: item.agent_id, stage: stageTitle(item.stage_id) }) }}</span>
          <code class="fallback-code">{{ item.fallback_reason_code }}</code>
        </li>
      </ul>
    </div>

    <div
      v-if="verifiedClaims.length"
      class="claims-provenance-section"
      @keydown.esc="activeClaimId = null"
    >
      <div class="claims-head">
        <h4 class="subsection-title">
          {{ t('assetResearch.agentTimeline.claimsTitle') }}
        </h4>
        <span class="claims-hint">{{ t('assetResearch.agentTimeline.claimsHint') }}</span>
      </div>
      <div class="claims-chip-list">
        <button
          v-for="claim in verifiedClaims"
          :key="claim.claim_id"
          type="button"
          class="claim-chip"
          :class="{
            active: activeClaimId === claim.claim_id,
            auxiliary: claim.claim_role === 'auxiliary_forecast',
          }"
          :aria-expanded="activeClaimId === claim.claim_id"
          @click="toggleClaim(claim.claim_id)"
        >
          <span class="claim-chip-role">{{ claimRoleLabel(claim.claim_role) }}</span>
          <strong class="claim-chip-value">{{ formatClaimDisplayValue(claim) }}</strong>
          <code class="claim-chip-unit">{{ claim.unit }}</code>
          <span
            v-if="claim.horizon_code"
            class="claim-chip-horizon"
          >{{ claim.horizon_code }}</span>
        </button>
      </div>

      <div
        v-if="activeClaim"
        class="claim-provenance-popover"
        role="region"
        :aria-label="t('assetResearch.agentTimeline.popoverAria', { id: activeClaim.claim_id })"
      >
        <div class="popover-head">
          <div>
            <span class="popover-role">{{ claimRoleLabel(activeClaim.claim_role) }}</span>
            <h5>{{ activeClaim.metric_code }}</h5>
          </div>
          <button
            type="button"
            class="popover-close"
            @click="activeClaimId = null"
          >
            {{ t('assetResearch.agentTimeline.closePopover') }}
          </button>
        </div>
        <dl class="popover-grid">
          <div>
            <dt>{{ t('assetResearch.agentTimeline.fieldChapter') }}</dt>
            <dd>{{ activeClaim.sectionTitle }}</dd>
          </div>
          <div>
            <dt>{{ t('assetResearch.agentTimeline.fieldValueAndUnit') }}</dt>
            <dd>
              <strong>{{ formatClaimDisplayValue(activeClaim) }}</strong>
              <code>{{ activeClaim.unit }}</code>
            </dd>
          </div>
          <div>
            <dt>{{ t('assetResearch.agentTimeline.fieldHorizon') }}</dt>
            <dd>{{ activeClaim.horizon_code || t('assetResearch.agentTimeline.notApplicable') }}</dd>
          </div>
          <div>
            <dt>{{ t('assetResearch.agentTimeline.fieldTolerance') }}</dt>
            <dd><code>{{ activeClaim.tolerance ?? 0.0001 }}</code></dd>
          </div>
          <div>
            <dt>{{ t('assetResearch.agentTimeline.fieldAgentLineage') }}</dt>
            <dd>
              <code>{{ activeClaim.stage_id || '--' }}</code> ·
              <code>{{ activeClaim.agent_id || '--' }}</code>
            </dd>
          </div>
          <div>
            <dt>{{ t('assetResearch.agentTimeline.fieldEvidenceId') }}</dt>
            <dd class="evidence-hash">
              <code>{{ activeClaim.evidence_id }}</code>
            </dd>
          </div>
        </dl>
      </div>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'

import type {
  AgentPipelineMetadata,
  AssetResearchDepthTier,
  AssetResearchReportSection,
  NumericClaimRole,
} from '@/api/assetResearch'
import {
  collectVerifiedClaims,
  extractBullBearDebate,
  formatClaimDisplayValue,
  groupStagesForTimeline,
} from '@/components/asset-research/agentDebateHelpers'

const props = withDefaults(
  defineProps<{
    pipeline?: AgentPipelineMetadata | null
    sections?: AssetResearchReportSection[]
  }>(),
  {
    pipeline: null,
    sections: () => [],
  },
)

const { t } = useI18n()
const activeClaimId = ref<string | null>(null)

const groupedStages = computed(() => groupStagesForTimeline(props.pipeline?.stages ?? []))
const debatePair = computed(() => extractBullBearDebate(props.pipeline))
const degradedItems = computed(() => props.pipeline?.degraded_sections ?? [])
const verifiedClaims = computed(() => collectVerifiedClaims(props.sections))
const activeClaim = computed(
  () => verifiedClaims.value.find((item) => item.claim_id === activeClaimId.value) ?? null,
)
const hasVisibleContent = computed(
  () =>
    Boolean(props.pipeline)
    || groupedStages.value.length > 0
    || Boolean(debatePair.value)
    || degradedItems.value.length > 0
    || verifiedClaims.value.length > 0,
)

watch(
  () => [props.pipeline, props.sections],
  () => {
    if (activeClaimId.value && !activeClaim.value) {
      activeClaimId.value = null
    }
  },
)

function toggleClaim(claimId: string) {
  activeClaimId.value = activeClaimId.value === claimId ? null : claimId
}

function sectionTitleById(sectionId: string): string {
  const matched = props.sections.find((sec) => sec.section_id === sectionId)
  return matched ? matched.title : sectionId
}

function depthTierLabel(tier: AssetResearchDepthTier): string {
  if (tier === 'DEEP') return t('assetResearch.agentTimeline.depthDeep')
  if (tier === 'STANDARD') return t('assetResearch.agentTimeline.depthStandard')
  return t('assetResearch.agentTimeline.depthFast')
}

function stageTitle(stageId: string): string {
  if (stageId === 'stage_1_domain_analysts') return t('assetResearch.agentTimeline.stage1Title')
  if (stageId === 'stage_2_debate') return t('assetResearch.agentTimeline.stage2Title')
  if (stageId === 'stage_3_risk_compliance') return t('assetResearch.agentTimeline.stage3Title')
  if (stageId === 'stage_4_synthesis') return t('assetResearch.agentTimeline.stage4Title')
  return stageId
}

function agentStatusLabel(status: string): string {
  const norm = status.toUpperCase()
  if (norm === 'SUCCEEDED' || norm === 'COMPLETED') {
    return t('assetResearch.agentTimeline.statusSucceeded')
  }
  if (norm === 'DEGRADED' || norm === 'FALLBACK') {
    return t('assetResearch.agentTimeline.statusDegraded')
  }
  if (norm.includes('TIMEOUT')) {
    return t('assetResearch.agentTimeline.statusTimeout')
  }
  if (norm === 'SKIPPED') {
    return t('assetResearch.agentTimeline.statusSkipped')
  }
  return status
}

function statusClass(status: string): string {
  const norm = status.toUpperCase()
  if (norm === 'SUCCEEDED' || norm === 'COMPLETED') return 'ok'
  if (norm === 'SKIPPED') return 'muted'
  return 'warn'
}

function claimRoleLabel(role?: NumericClaimRole): string {
  if (role === 'auxiliary_forecast') return t('assetResearch.agentTimeline.roleAuxiliary')
  if (role === 'snapshot_fact') return t('assetResearch.agentTimeline.roleSnapshot')
  return t('assetResearch.agentTimeline.rolePrimary')
}
</script>

<style scoped>
.agent-debate-timeline { display: grid; gap: 18px; padding: 22px; border: 1px solid var(--el-border-color-light, #e2e8f0); border-radius: 14px; background: var(--el-bg-color, #ffffff); box-shadow: 0 8px 22px rgba(15, 23, 42, 0.04); }
.timeline-header { display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; }
.panel-kicker { margin: 0 0 6px; color: var(--el-color-primary, #2858c5); font-size: 12px; font-weight: 700; letter-spacing: 0.08em; }
h3, h4, h5, p { margin: 0; }
h3 { font-size: 18px; margin-bottom: 4px; }
.timeline-subtitle { color: var(--el-text-color-secondary, #64748b); font-size: 13px; }
.header-badges { display: flex; flex-wrap: wrap; gap: 8px; }
.pipeline-metrics { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 10px; }
.metric-pill { display: grid; gap: 4px; padding: 10px 12px; border-radius: 9px; background: var(--el-fill-color-light, #f8fafc); }
.metric-pill span { color: var(--el-text-color-secondary, #64748b); font-size: 12px; }
.metric-pill strong { font-size: 15px; }
.metric-pill strong.has-degraded, .metric-pill.fuse-triggered strong { color: #b45309; }
.stage-timeline-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; }
.stage-card { display: grid; align-content: start; gap: 10px; padding: 12px; border: 1px solid var(--el-border-color-lighter, #e2e8f0); border-radius: 10px; background: var(--el-fill-color-lighter, #f8fafc); }
.stage-card-head { display: flex; align-items: center; gap: 8px; }
.stage-step-index { display: inline-flex; align-items: center; justify-content: center; width: 22px; height: 22px; border-radius: 999px; background: var(--el-color-primary, #2858c5); color: #ffffff; font-size: 12px; font-weight: 700; }
.stage-card h4, .subsection-title { font-size: 14px; font-weight: 700; }
.stage-agent-list, .degraded-list { display: grid; gap: 8px; padding: 0; margin: 0; list-style: none; }
.stage-agent-item { display: grid; gap: 4px; padding: 8px; border-radius: 8px; background: var(--el-bg-color, #ffffff); border: 1px solid var(--el-border-color-lighter, #e2e8f0); font-size: 12px; }
.agent-main { display: grid; gap: 2px; }
.agent-main code, .agent-error-code, .fallback-code, .claim-chip-unit { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 11px; }
.agent-meta { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
.status-pill { padding: 2px 7px; border-radius: 999px; font-size: 11px; font-weight: 600; }
.status-pill.ok { background: rgba(16, 185, 129, 0.14); color: #065f46; }
.status-pill.warn { background: rgba(245, 158, 11, 0.18); color: #92400e; }
.status-pill.muted { background: rgba(148, 163, 184, 0.2); color: #475569; }
.debate-comparison, .degraded-sections-banner, .claims-provenance-section { display: grid; gap: 10px; }
.debate-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; }
.debate-card { display: grid; gap: 8px; padding: 14px; border-radius: 10px; border: 1px solid var(--el-border-color-lighter, #e2e8f0); font-size: 13px; line-height: 1.6; }
.debate-card.bull { border-left: 4px solid #0d9488; background: rgba(13, 148, 136, 0.05); }
.debate-card.bear { border-left: 4px solid #d97706; background: rgba(217, 119, 6, 0.05); }
.debate-card-head { display: flex; justify-content: space-between; align-items: center; gap: 8px; }
.debate-card-head code { font-size: 11px; color: var(--el-text-color-secondary, #64748b); }
.degraded-sections-banner { padding: 12px 14px; border-radius: 10px; border: 1px solid rgba(245, 158, 11, 0.4); background: rgba(254, 243, 199, 0.35); }
.degraded-item { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; font-size: 12px; }
.claims-head { display: flex; flex-wrap: wrap; justify-content: space-between; gap: 8px; align-items: baseline; }
.claims-hint { font-size: 12px; color: var(--el-text-color-secondary, #64748b); }
.claims-chip-list { display: flex; flex-wrap: wrap; gap: 8px; }
.claim-chip { display: inline-flex; align-items: center; gap: 6px; padding: 6px 10px; border-radius: 999px; border: 1px solid var(--el-border-color, #cbd5e1); background: var(--el-fill-color-lighter, #f8fafc); color: var(--el-text-color-primary, #0f172a); font-size: 12px; cursor: pointer; }
.claim-chip.auxiliary { border-style: dashed; }
.claim-chip.active { border-color: var(--el-color-primary, #2858c5); background: rgba(40, 88, 197, 0.08); }
.claim-chip-role, .claim-chip-horizon { color: var(--el-text-color-secondary, #64748b); font-size: 11px; }
.claim-provenance-popover { padding: 14px; border-radius: 10px; border: 1px solid var(--el-color-primary, #2858c5); background: var(--el-fill-color-light, #f8fafc); }
.popover-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; margin-bottom: 10px; }
.popover-role { display: block; font-size: 11px; color: var(--el-color-primary, #2858c5); font-weight: 700; }
.popover-close { padding: 4px 8px; border: 1px solid var(--el-border-color, #cbd5e1); border-radius: 6px; background: var(--el-bg-color, #ffffff); font-size: 12px; cursor: pointer; }
.popover-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px; margin: 0; }
.popover-grid div { display: grid; gap: 3px; }
.popover-grid dt { font-size: 11px; color: var(--el-text-color-secondary, #64748b); }
.popover-grid dd { margin: 0; font-size: 12px; overflow-wrap: anywhere; }
@media (max-width: 1100px) {
  .stage-timeline-grid, .popover-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@media (max-width: 760px) {
  .timeline-header { flex-direction: column; }
  .stage-timeline-grid, .debate-grid, .popover-grid { grid-template-columns: 1fr; }
}
</style>
