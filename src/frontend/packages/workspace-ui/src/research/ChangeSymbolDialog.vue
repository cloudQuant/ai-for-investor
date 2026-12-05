<template>
  <el-dialog
    :model-value="modelValue"
    :title="ui.t('resChangeSymbolTitle', 'Switch Symbol')"
    width="420px"
    destroy-on-close
    @update:model-value="emit('update:modelValue', $event)"
  >
    <el-form
      label-width="90px"
      size="small"
    >
      <el-form-item :label="ui.t('resSymbolCode', 'Symbol')">
        <el-input
          v-model="form.symbol"
          :placeholder="ui.t('resSymbolCodePlaceholder', 'Symbol code')"
        />
      </el-form-item>
      <el-form-item :label="ui.t('resSymbolName', 'Name')">
        <el-input
          v-model="form.symbol_name"
          :placeholder="ui.t('resSymbolNamePlaceholder', 'Symbol name')"
        />
      </el-form-item>
      <el-form-item :label="ui.t('resTimeframe', 'Timeframe')">
        <el-select
          v-model="form.timeframe"
          style="width: 100%"
        >
          <el-option
            v-for="tf in ['M1', 'M5', 'M15', 'M30', 'H1', 'H4', 'D1', 'W1']"
            :key="tf"
            :label="tf"
            :value="tf"
          />
        </el-select>
      </el-form-item>
      <el-form-item :label="ui.t('resApplyScope', 'Scope')">
        <el-radio-group v-model="form.apply_scope">
          <el-radio value="single">
            {{ ui.t('resScopeSingle', 'Current unit') }}
          </el-radio>
          <el-radio value="selected">
            {{ ui.t('resScopeSelected', 'Selected units') }}
          </el-radio>
        </el-radio-group>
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
import type { ChangeSymbolPayload } from '../core/types'

const props = withDefaults(
  defineProps<{
    modelValue: boolean
    initialSymbol?: string
    initialSymbolName?: string
    initialTimeframe?: string
    onSave: (payload: ChangeSymbolPayload) => Promise<void>
  }>(),
  {
    initialSymbol: '',
    initialSymbolName: '',
    initialTimeframe: 'D1',
  },
)

const emit = defineEmits<{
  'update:modelValue': [value: boolean]
  saved: []
}>()

const ui = useWorkspaceI18n()
const saving = ref(false)
const form = reactive<ChangeSymbolPayload>({
  symbol: props.initialSymbol,
  symbol_name: props.initialSymbolName,
  timeframe: props.initialTimeframe || 'D1',
  apply_scope: 'single',
})

watch(
  () => [props.modelValue, props.initialSymbol, props.initialSymbolName, props.initialTimeframe] as const,
  ([open, sym, symName, tf]) => {
    if (open) {
      form.symbol = sym || ''
      form.symbol_name = symName || ''
      form.timeframe = tf || 'D1'
      form.apply_scope = 'single'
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
    // Error handled by caller
  } finally {
    saving.value = false
  }
}
</script>
