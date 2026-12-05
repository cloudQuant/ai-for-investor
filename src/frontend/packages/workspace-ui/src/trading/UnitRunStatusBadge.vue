<template>
  <div class="status-cell">
    <div class="status-cell__main">
      <span
        class="status-dot"
        :class="resolvedDotClass"
      />
      <span class="status-text">{{ statusText }}</span>
    </div>
    <div class="status-cell__meta">
      <el-tag
        size="small"
        effect="plain"
        :type="modeTone"
      >
        {{ modeText }}
      </el-tag>
      <span
        v-if="unit.lock_trading"
        class="status-flag"
      >{{ ui.t('badgeLockTrade', 'Locked Trade') }}</span>
      <span
        v-if="unit.lock_running"
        class="status-flag"
      >{{ ui.t('badgeLockRun', 'Locked Run') }}</span>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { useWorkspaceI18n } from '../core/i18n'
import type { UnitRunBadgeTarget } from './utils'

const props = withDefaults(
  defineProps<{
    unit: UnitRunBadgeTarget
    statusText?: string
    dotClassOverride?: string
    modeText?: string
    modeTone?: 'danger' | 'info' | 'success' | 'warning' | 'primary'
  }>(),
  {
    statusText: '-',
    dotClassOverride: '',
    modeText: '-',
    modeTone: 'info',
  },
)

const ui = useWorkspaceI18n()

const resolvedDotClass = computed(() => {
  if (props.dotClassOverride) return props.dotClassOverride
  const state = String(props.unit.state || '').toLowerCase()
  if (state === 'running') return 'is-running'
  if (state === 'queued' || state === 'pending') return 'is-queued'
  if (state === 'failed' || state === 'error') return 'is-error'
  return 'is-idle'
})
</script>

<style scoped>
.status-cell {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.status-cell__main {
  display: flex;
  align-items: center;
  gap: 8px;
}

.status-text {
  font-weight: 500;
  color: var(--text-color-regular);
}

.status-dot {
  width: 8px;
  height: 8px;
  border-radius: 999px;
  flex: 0 0 auto;
  background: var(--text-color-placeholder);
}

.status-dot.is-running {
  background: var(--success-color);
}

.status-dot.is-queued {
  background: var(--warning-color);
}

.status-dot.is-error {
  background: var(--danger-color);
}

.status-dot.is-idle {
  background: var(--text-color-placeholder);
}

.status-cell__meta {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.status-flag {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 32px;
  padding: 0 6px;
  height: 20px;
  border-radius: 999px;
  font-size: 11px;
  color: var(--warning-text-color);
  background: var(--warning-surface);
}
</style>
