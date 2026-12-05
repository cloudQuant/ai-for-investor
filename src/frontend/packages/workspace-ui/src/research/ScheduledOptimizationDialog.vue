<template>
  <el-dialog
    :model-value="modelValue"
    :title="ui.t('resScheduledOptTitle', 'Scheduled Optimization')"
    width="760px"
    @update:model-value="emit('update:modelValue', $event)"
  >
    <div class="space-y-4">
      <div class="rounded-xl border border-slate-200 bg-white px-4 py-4">
        <el-form
          label-width="130px"
          class="space-y-2"
        >
          <el-form-item :label="ui.t('resEnableScheduledOpt', 'Enabled')">
            <el-switch v-model="form.enabled" />
          </el-form-item>
          <el-form-item :label="ui.t('resRunFreq', 'Frequency')">
            <el-radio-group v-model="form.frequency">
              <el-radio value="daily">
                {{ ui.t('resFreqDaily', 'Daily') }}
              </el-radio>
              <el-radio value="weekly">
                {{ ui.t('resFreqWeekly', 'Weekly') }}
              </el-radio>
            </el-radio-group>
          </el-form-item>
          <el-form-item :label="ui.t('resRunTime', 'Execution Time')">
            <el-time-picker
              v-model="form.execution_time"
              value-format="HH:mm"
              format="HH:mm"
              class="w-40"
            />
          </el-form-item>
          <el-form-item :label="ui.t('resSessionScope', 'Scope')">
            <el-select
              v-model="form.unit_scope"
              class="w-48"
            >
              <el-option
                :label="ui.t('resAllUnits', 'All units')"
                value="all"
              />
              <el-option
                :label="ui.t('resSelectedUnits', 'Selected units')"
                value="selected"
              />
            </el-select>
            <span class="ml-2 text-xs text-slate-400">({{ selectedCount }})</span>
          </el-form-item>
          <el-form-item :label="ui.t('resRunWhenIdle', 'Only when idle')">
            <el-switch v-model="form.only_when_idle" />
          </el-form-item>
        </el-form>
      </div>
    </div>
    <template #footer>
      <el-button @click="emit('update:modelValue', false)">
        {{ ui.t('cancel', 'Cancel') }}
      </el-button>
      <el-button
        type="primary"
        :loading="saving"
        @click="handleSubmit"
      >
        {{ ui.t('save', 'Save') }}
      </el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { reactive, ref, watch } from 'vue'
import { useWorkspaceI18n } from '../core/i18n'
import type { ScheduledOptimizationConfig } from '../core/types'

const props = withDefaults(
  defineProps<{
    modelValue: boolean
    config: Partial<ScheduledOptimizationConfig>
    selectedCount?: number
    onSave: (config: ScheduledOptimizationConfig) => Promise<void>
  }>(),
  {
    selectedCount: 0,
  },
)

const emit = defineEmits<{
  'update:modelValue': [value: boolean]
}>()

const ui = useWorkspaceI18n()
const saving = ref(false)
const form = reactive<ScheduledOptimizationConfig>({
  enabled: Boolean(props.config?.enabled),
  frequency: props.config?.frequency === 'weekly' ? 'weekly' : 'daily',
  execution_time: String(props.config?.execution_time || '20:30'),
  unit_scope: props.config?.unit_scope === 'selected' ? 'selected' : 'all',
  only_when_idle: props.config?.only_when_idle !== false,
})

watch(
  () => [props.modelValue, props.config] as const,
  ([open, cfg]) => {
    if (open && cfg) {
      form.enabled = Boolean(cfg.enabled)
      form.frequency = cfg.frequency === 'weekly' ? 'weekly' : 'daily'
      form.execution_time = String(cfg.execution_time || '20:30')
      form.unit_scope = cfg.unit_scope === 'selected' ? 'selected' : 'all'
      form.only_when_idle = cfg.only_when_idle !== false
    }
  },
  { immediate: true },
)

async function handleSubmit(): Promise<void> {
  saving.value = true
  try {
    await props.onSave({ ...form })
    emit('update:modelValue', false)
  } catch {
    // Handled by caller
  } finally {
    saving.value = false
  }
}
</script>
