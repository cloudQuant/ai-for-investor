<template>
  <div
    class="calibration-reliability-badge"
    :class="[`tier-${tierTone}`, { 'is-compact': compact }]"
  >
    <span
      class="tier-pill"
      :data-tier="tier"
    >
      <span
        class="tier-glyph"
        aria-hidden="true"
      >{{ tierGlyph }}</span>
      <span class="tier-text">{{ tierLabel }}</span>
    </span>
    <span
      v-if="formattedNeff"
      class="meta-chip"
    >{{ t('assetResearch.multiHorizon.nEffLabel', { value: formattedNeff }) }}</span>
    <span
      v-if="isExpiryCapped"
      class="meta-chip warning-chip"
    >{{ t('assetResearch.multiHorizon.expiryCappedTag', { effective: effectiveHorizonCode || '' }) }}</span>
    <span
      v-else-if="isCalendarUncovered"
      class="meta-chip warning-chip"
    >{{ t('assetResearch.multiHorizon.calendarUncoveredTag') }}</span>
    <span
      v-if="!compact && calibrationVersion"
      class="meta-chip subtle-chip"
    >{{ t('assetResearch.multiHorizon.calVersionLabel', { version: calibrationVersion }) }}</span>
    <span
      v-if="!compact && shortHash"
      class="meta-chip mono-chip"
    >{{ t('assetResearch.multiHorizon.headHashLabel', { hash: shortHash }) }}</span>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'

import type { AssetMaturityReason, AssetPublicDisclosureTier } from '@/api/assetResearch'

const props = withDefaults(
  defineProps<{
    tier: AssetPublicDisclosureTier
    nEff?: number | null
    maturityReason?: AssetMaturityReason | null
    effectiveHorizonCode?: string | null
    maturityAt?: string | null
    calibrationVersion?: string | null
    headSpecHash?: string | null
    compact?: boolean
  }>(),
  {
    nEff: null,
    maturityReason: null,
    effectiveHorizonCode: null,
    maturityAt: null,
    calibrationVersion: null,
    headSpecHash: null,
    compact: false,
  },
)

const { t } = useI18n()

const tierLabel = computed(() => t(`assetResearch.multiHorizon.tiers.${props.tier}`))

const tierTone = computed(() => {
  switch (props.tier) {
    case 'PROMOTED_SKILLFUL':
      return 'promoted'
    case 'OOF_SKILLFUL_PENDING_SHADOW':
      return 'skillful'
    case 'OOF_CALIBRATED':
      return 'calibrated'
    case 'LOW_POWER_RESEARCH':
    case 'BASELINE_UNCALIBRATED':
      return 'caution'
    case 'SCENARIO_CONE_ONLY':
      return 'cone'
    case 'REGION_RESTRICTED':
    case 'INSUFFICIENT_DATA':
    default:
      return 'muted'
  }
})

const tierGlyph = computed(() => {
  switch (props.tier) {
    case 'PROMOTED_SKILLFUL':
      return '●'
    case 'OOF_SKILLFUL_PENDING_SHADOW':
      return '◐'
    case 'OOF_CALIBRATED':
      return '◈'
    case 'LOW_POWER_RESEARCH':
    case 'BASELINE_UNCALIBRATED':
      return '△'
    case 'SCENARIO_CONE_ONLY':
      return '◇'
    default:
      return '○'
  }
})

const formattedNeff = computed(() => {
  if (typeof props.nEff !== 'number' || !Number.isFinite(props.nEff)) return ''
  if (props.tier === 'REGION_RESTRICTED' || props.tier === 'INSUFFICIENT_DATA') return ''
  return props.nEff.toFixed(1)
})

const isExpiryCapped = computed(() => props.maturityReason === 'EXPIRY_CAPPED')

const isCalendarUncovered = computed(
  () =>
    !props.maturityAt &&
    Boolean(props.effectiveHorizonCode?.startsWith('UNCOVERED_')) &&
    props.tier === 'SCENARIO_CONE_ONLY',
)

const shortHash = computed(() => (props.headSpecHash ? props.headSpecHash.slice(0, 8) : ''))
</script>

<style scoped>
.calibration-reliability-badge {
  display: inline-flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
}

.tier-pill {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 3px 9px;
  border-radius: 999px;
  border: 1px solid transparent;
  font-size: 12px;
  font-weight: 600;
  line-height: 1.4;
}

.is-compact .tier-pill {
  padding: 2px 7px;
  font-size: 11px;
}

.tier-glyph {
  font-size: 10px;
}

.tier-promoted .tier-pill {
  color: #065f46;
  background: rgba(16, 185, 129, 0.14);
  border-color: rgba(16, 185, 129, 0.35);
}

.tier-skillful .tier-pill {
  color: #0f766e;
  background: rgba(20, 184, 166, 0.14);
  border-color: rgba(20, 184, 166, 0.35);
}

.tier-calibrated .tier-pill {
  color: #1d4ed8;
  background: rgba(59, 130, 246, 0.12);
  border-color: rgba(59, 130, 246, 0.32);
}

.tier-caution .tier-pill {
  color: #92400e;
  background: rgba(245, 158, 11, 0.15);
  border-color: rgba(245, 158, 11, 0.38);
}

.tier-cone .tier-pill {
  color: #3730a3;
  background: rgba(99, 102, 241, 0.12);
  border-color: rgba(99, 102, 241, 0.32);
}

.tier-muted .tier-pill {
  color: #475569;
  background: #f1f5f9;
  border-color: #cbd5e1;
}

.meta-chip {
  padding: 2px 7px;
  border-radius: 999px;
  background: var(--el-fill-color-light);
  color: var(--el-text-color-secondary);
  font-size: 11px;
  line-height: 1.4;
}

.warning-chip {
  color: #92400e;
  background: rgba(254, 243, 199, 0.65);
  border: 1px solid rgba(245, 158, 11, 0.35);
}

.mono-chip {
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
}
</style>
