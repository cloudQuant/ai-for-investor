<template>
  <el-dialog
    :model-value="modelValue"
    :title="ui.t('resThreadOptTitle', 'Optimization Threads')"
    width="420px"
    destroy-on-close
    @update:model-value="emit('update:modelValue', $event)"
  >
    <el-form
      label-width="120px"
      size="small"
    >
      <el-form-item :label="ui.t('resParallelThreads', 'Workers')">
        <el-input-number
          v-model="form.n_workers"
          :min="1"
          :max="32"
        />
      </el-form-item>
      <el-form-item :label="ui.t('resRunMode', 'Mode')">
        <el-radio-group v-model="form.mode">
          <el-radio value="grid">
            {{ ui.t('resModeGrid', 'Grid') }}
          </el-radio>
          <el-radio value="random">
            {{ ui.t('resModeRandom', 'Random') }}
          </el-radio>
        </el-radio-group>
      </el-form-item>
      <el-form-item :label="ui.t('resTimeoutSec', 'Timeout (s)')">
        <el-input-number
          v-model="form.timeout"
          :min="0"
          :max="86400"
          :step="60"
        />
        <div class="mt-1 text-xs text-gray-400">
          {{ ui.t('resTimeoutZeroHint', '0 means no timeout') }}
        </div>
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="emit('update:modelValue', false)">
        {{ ui.t('cancel', 'Cancel') }}
      </el-button>
      <el-button
        type="primary"
        :loading="saving"
        @click="handleSubmit"
      >
        {{ ui.t('confirm', 'Confirm') }}
      </el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { reactive, ref, watch } from 'vue'
import { useWorkspaceI18n } from '../core/i18n'
import type { OptimizationThreadConfig } from '../core/types'

const props = defineProps<{
  modelValue: boolean
  config: Partial<OptimizationThreadConfig>
  onSave: (config: OptimizationThreadConfig) => Promise<void>
}>()

const emit = defineEmits<{
  'update:modelValue': [value: boolean]
  saved: []
}>()

const ui = useWorkspaceI18n()
const saving = ref(false)
const form = reactive<OptimizationThreadConfig>({
  n_workers: props.config?.n_workers ?? 4,
  mode: props.config?.mode === 'random' ? 'random' : 'grid',
  timeout: props.config?.timeout ?? 0,
})

watch(
  () => [props.modelValue, props.config] as const,
  ([open, cfg]) => {
    if (open && cfg) {
      form.n_workers = typeof cfg.n_workers === 'number' ? cfg.n_workers : 4
      form.mode = cfg.mode === 'random' ? 'random' : 'grid'
      form.timeout = typeof cfg.timeout === 'number' ? cfg.timeout : 0
    }
  },
  { immediate: true },
)

async function handleSubmit(): Promise<void> {
  saving.value = true
  try {
    await props.onSave({ ...form })
    emit('saved')
    emit('update:modelValue', false)
  } catch {
    // Handled by caller
  } finally {
    saving.value = false
  }
}
</script>
