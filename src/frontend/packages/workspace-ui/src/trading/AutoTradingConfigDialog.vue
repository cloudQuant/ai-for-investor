<template>
  <el-dialog
    :model-value="modelValue"
    :title="ui.t('tipAutoConfig', 'Auto Trading Config')"
    width="860px"
    @update:model-value="emit('update:modelValue', $event)"
  >
    <div class="space-y-4">
      <div class="grid grid-cols-1 gap-3 md:grid-cols-4">
        <div class="rounded-lg border border-slate-200 bg-slate-50 px-4 py-3">
          <div class="text-xs text-slate-500">
            Status
          </div>
          <div
            class="mt-1 text-lg font-semibold"
            :class="form.enabled ? 'text-emerald-600' : 'text-slate-700'"
          >
            {{ form.enabled ? ui.t('metaEnabled', 'Enabled') : ui.t('metaDisabled', 'Disabled') }}
          </div>
        </div>
        <div class="rounded-lg border border-slate-200 bg-slate-50 px-4 py-3">
          <div class="text-xs text-slate-500">
            Buffer
          </div>
          <div class="mt-1 text-lg font-semibold text-slate-700">
            {{ form.buffer_minutes }}m
          </div>
        </div>
        <div class="rounded-lg border border-slate-200 bg-slate-50 px-4 py-3">
          <div class="text-xs text-slate-500">
            Scope
          </div>
          <div class="mt-1 text-lg font-semibold text-slate-700">
            {{ scopeLabel }}
          </div>
        </div>
        <div class="rounded-lg border border-slate-200 bg-slate-50 px-4 py-3">
          <div class="text-xs text-slate-500">
            Sessions
          </div>
          <div class="mt-1 text-lg font-semibold text-slate-700">
            {{ form.sessions.length }}
          </div>
        </div>
      </div>

      <el-form label-width="110px">
        <el-form-item label="Enabled">
          <el-switch v-model="form.enabled" />
        </el-form-item>
        <el-form-item label="Buffer (min)">
          <el-input-number
            v-model="form.buffer_minutes"
            :min="0"
            :max="60"
            :step="5"
          />
        </el-form-item>
        <el-form-item label="Scope">
          <el-select
            v-model="form.scope"
            class="w-44"
          >
            <el-option
              v-for="opt in scopeOptions"
              :key="opt.value"
              :label="opt.label"
              :value="opt.value"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="Sessions">
          <div class="w-full space-y-2">
            <div
              v-for="(session, idx) in form.sessions"
              :key="idx"
              class="grid grid-cols-[140px_120px_24px_120px_80px] items-center gap-2"
            >
              <el-input
                v-model="session.name"
                size="small"
              />
              <el-time-picker
                v-model="session.open"
                format="HH:mm"
                value-format="HH:mm"
                size="small"
              />
              <span class="text-center text-gray-400">-</span>
              <el-time-picker
                v-model="session.close"
                format="HH:mm"
                value-format="HH:mm"
                size="small"
              />
              <el-button
                type="danger"
                size="small"
                plain
                :disabled="form.sessions.length <= minSessions"
                @click="removeSession(idx)"
              >
                -
              </el-button>
            </div>
            <el-button
              size="small"
              @click="addSession"
            >
              +
            </el-button>
          </div>
        </el-form-item>
      </el-form>

      <el-table
        :data="externalSchedule"
        size="small"
        border
      >
        <el-table-column
          prop="session"
          label="Session"
          min-width="140"
        />
        <el-table-column
          prop="start"
          label="Start"
          min-width="140"
        />
        <el-table-column
          prop="stop"
          label="Stop"
          min-width="140"
        />
      </el-table>
    </div>

    <template #footer>
      <el-button @click="emit('update:modelValue', false)">
        {{ ui.t('cancel', 'Cancel') }}
      </el-button>
      <el-button
        type="primary"
        :loading="loading"
        @click="handleSubmit"
      >
        {{ ui.t('save', 'Save') }}
      </el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, reactive, watch } from 'vue'
import { useWorkspaceI18n } from '../core/i18n'
import type { AutoTradingConfig, AutoTradingSession } from '../core/types'

const props = withDefaults(
  defineProps<{
    modelValue: boolean
    config: AutoTradingConfig
    scopeOptions: Array<{ value: string; label: string }>
    minSessions?: number
    externalSchedule?: Array<Record<string, unknown>>
    loading?: boolean
    showPlanNotice?: boolean
    defaultSessionNamePrefix?: string
    onRefresh?: () => Promise<void>
    onSave: (payload: AutoTradingConfig) => Promise<void>
  }>(),
  {
    minSessions: 1,
    externalSchedule: () => [],
    loading: false,
    showPlanNotice: false,
    defaultSessionNamePrefix: 'Session',
    onRefresh: undefined,
  },
)

const emit = defineEmits<{
  'update:modelValue': [value: boolean]
}>()

const ui = useWorkspaceI18n()

const form = reactive<AutoTradingConfig>({
  enabled: Boolean(props.config?.enabled),
  buffer_minutes: props.config?.buffer_minutes ?? 15,
  scope: props.config?.scope ?? 'all',
  sessions: (props.config?.sessions?.length
    ? props.config.sessions
    : [{ name: 'day', open: '09:00', close: '15:00' }]
  ).map(item => ({ ...item })),
})

function assignForm(nextConfig: AutoTradingConfig): void {
  form.enabled = Boolean(nextConfig.enabled)
  form.buffer_minutes = nextConfig.buffer_minutes
  form.scope = nextConfig.scope
  form.sessions = (nextConfig.sessions || []).map(item => ({ ...item }))
}

watch(
  () => props.config,
  (nextConfig) => {
    if (nextConfig) assignForm(nextConfig)
  },
)

const scopeLabel = computed(() => {
  const matched = props.scopeOptions.find(opt => opt.value === form.scope)
  return matched ? matched.label : form.scope
})

function addSession(): void {
  form.sessions.push({ name: '', open: '09:00', close: '15:00' })
}

function removeSession(index: number): void {
  if (form.sessions.length <= props.minSessions) return
  form.sessions.splice(index, 1)
}

function normalizeSessions(): AutoTradingSession[] {
  return form.sessions.map((session, idx) => ({
    name: (session.name || `${props.defaultSessionNamePrefix}${idx + 1}`).trim(),
    open: String(session.open || '').trim(),
    close: String(session.close || '').trim(),
  }))
}

async function handleSubmit(): Promise<void> {
  const sessions = normalizeSessions()
  if (!sessions.length || sessions.some(s => !s.name || !s.open || !s.close)) {
    return
  }
  try {
    await props.onSave({
      enabled: form.enabled,
      buffer_minutes: form.buffer_minutes,
      scope: form.scope,
      sessions,
    })
    emit('update:modelValue', false)
  } catch {
    // Error handled by caller
  }
}

defineExpose({
  form,
  scopeLabel,
  addSession,
  removeSession,
  normalizeSessions,
  assignForm,
})
</script>
