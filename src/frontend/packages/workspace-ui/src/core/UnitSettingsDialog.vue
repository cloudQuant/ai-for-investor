<template>
  <el-dialog
    :model-value="modelValue"
    :title="title"
    width="820px"
    @update:model-value="emit('update:modelValue', $event)"
    @open="initForm"
  >
    <div
      v-if="unit"
      class="space-y-4"
    >
      <el-form
        :model="form"
        label-width="130px"
      >
        <div class="rounded-xl border border-slate-200 bg-white px-4 py-4">
          <el-row :gutter="20">
            <el-col :span="12">
              <el-form-item label="Margin Method">
                <el-select
                  v-model="form.margin_rate_method"
                  style="width: 100%"
                >
                  <el-option
                    label="Percent"
                    value="percent"
                  />
                  <el-option
                    label="Fixed"
                    value="fixed"
                  />
                </el-select>
              </el-form-item>
            </el-col>
            <el-col :span="12">
              <el-form-item label="Initial Cash">
                <el-input-number
                  v-model="form.initial_cash"
                  :min="1000"
                  :step="10000"
                  style="width: 100%"
                />
              </el-form-item>
            </el-col>
          </el-row>

          <el-row :gutter="20">
            <el-col :span="8">
              <el-form-item label="Long Margin %">
                <el-input-number
                  v-model="form.long_margin_rate"
                  :min="0"
                  :max="100"
                  :precision="2"
                  style="width: 100%"
                />
              </el-form-item>
            </el-col>
            <el-col :span="8">
              <el-form-item label="Short Margin %">
                <el-input-number
                  v-model="form.short_margin_rate"
                  :min="0"
                  :max="100"
                  :precision="2"
                  style="width: 100%"
                />
              </el-form-item>
            </el-col>
            <el-col :span="8">
              <el-form-item label="Risk-Free %">
                <el-input-number
                  v-model="form.risk_free_rate"
                  :min="0"
                  :max="100"
                  :precision="2"
                  style="width: 100%"
                />
              </el-form-item>
            </el-col>
          </el-row>

          <el-row :gutter="20">
            <el-col :span="8">
              <el-form-item label="Commission">
                <el-select
                  v-model="form.commission_method"
                  style="width: 100%"
                >
                  <el-option
                    label="Per 10k"
                    value="percent_10k"
                  />
                  <el-option
                    label="Fixed / Lot"
                    value="fixed_per_lot"
                  />
                </el-select>
              </el-form-item>
            </el-col>
            <el-col :span="8">
              <el-form-item label="Open Rate">
                <el-input-number
                  v-model="form.open_commission_rate"
                  :min="0"
                  :precision="2"
                  style="width: 100%"
                />
              </el-form-item>
            </el-col>
            <el-col :span="8">
              <el-form-item label="Close Rate">
                <el-input-number
                  v-model="form.close_commission_rate"
                  :min="0"
                  :precision="2"
                  style="width: 100%"
                />
              </el-form-item>
            </el-col>
          </el-row>

          <el-row :gutter="20">
            <el-col :span="8">
              <el-form-item label="Close Today">
                <el-input-number
                  v-model="form.close_today_commission_rate"
                  :min="0"
                  :precision="2"
                  style="width: 100%"
                />
              </el-form-item>
            </el-col>
            <el-col :span="8">
              <el-form-item label="Slippage Unit">
                <el-select
                  v-model="form.slippage_unit"
                  style="width: 100%"
                >
                  <el-option
                    label="Tick"
                    value="tick"
                  />
                  <el-option
                    label="Fixed"
                    value="fixed"
                  />
                </el-select>
              </el-form-item>
            </el-col>
            <el-col :span="8">
              <el-form-item label="Slippage Value">
                <el-input-number
                  v-model="form.slippage_value"
                  :min="0"
                  :precision="2"
                  style="width: 100%"
                />
              </el-form-item>
            </el-col>
          </el-row>
        </div>
      </el-form>
    </div>

    <template #footer>
      <el-button @click="emit('update:modelValue', false)">
        {{ ui.t('cancel', 'Cancel') }}
      </el-button>
      <el-button
        type="primary"
        :loading="saving"
        @click="handleSave"
      >
        {{ ui.t('confirm', 'Confirm') }}
      </el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { ref, watch } from 'vue'
import { useWorkspaceI18n } from './i18n'
import type { UnitSettingsConfig, WorkspaceUnitRecord } from './types'

interface UnitSettingsFormState {
  margin_rate_method: string
  long_margin_rate: number
  short_margin_rate: number
  risk_free_rate: number
  initial_cash: number
  commission_method: string
  open_commission_rate: number
  close_commission_rate: number
  close_today_commission_rate: number
  slippage_unit: string
  slippage_value: number
}

const props = withDefaults(
  defineProps<{
    modelValue: boolean
    unit: WorkspaceUnitRecord | null
    title?: string
    schemaPreset?: string
    showRefNotice?: boolean
    onSave: (unitId: string, settings: UnitSettingsConfig) => Promise<void>
  }>(),
  {
    title: '',
    schemaPreset: 'backtest',
    showRefNotice: false,
  },
)

const emit = defineEmits<{
  'update:modelValue': [value: boolean]
  saved: []
}>()

const ui = useWorkspaceI18n()
const saving = ref(false)

function createDefaultSettings(): UnitSettingsFormState {
  return {
    margin_rate_method: 'percent',
    long_margin_rate: 8,
    short_margin_rate: 8,
    risk_free_rate: 0,
    initial_cash: 1000000,
    commission_method: 'percent_10k',
    open_commission_rate: 2,
    close_commission_rate: 2,
    close_today_commission_rate: 2,
    slippage_unit: 'tick',
    slippage_value: 0,
  }
}

const form = ref<UnitSettingsFormState>(createDefaultSettings())

function initForm(): void {
  if (!props.unit) return
  const us = props.unit.unit_settings || {}
  form.value = {
    margin_rate_method: typeof us.margin_rate_method === 'string' && us.margin_rate_method ? us.margin_rate_method : 'percent',
    long_margin_rate: typeof us.long_margin_rate === 'number' ? us.long_margin_rate : 8,
    short_margin_rate: typeof us.short_margin_rate === 'number' ? us.short_margin_rate : 8,
    risk_free_rate: typeof us.risk_free_rate === 'number' ? us.risk_free_rate : 0,
    initial_cash: typeof us.initial_cash === 'number' ? us.initial_cash : 1000000,
    commission_method: typeof us.commission_method === 'string' && us.commission_method ? us.commission_method : 'percent_10k',
    open_commission_rate: typeof us.open_commission_rate === 'number' ? us.open_commission_rate : 2,
    close_commission_rate: typeof us.close_commission_rate === 'number' ? us.close_commission_rate : 2,
    close_today_commission_rate: typeof us.close_today_commission_rate === 'number' ? us.close_today_commission_rate : 2,
    slippage_unit: typeof us.slippage_unit === 'string' && us.slippage_unit ? us.slippage_unit : 'tick',
    slippage_value: typeof us.slippage_value === 'number' ? us.slippage_value : 0,
  }
}

watch(
  () => [props.modelValue, props.unit] as const,
  ([open]) => {
    if (open) initForm()
  },
  { immediate: true },
)

async function handleSave(): Promise<void> {
  if (!props.unit) return
  saving.value = true
  try {
    await props.onSave(props.unit.unit, {
      ...(props.unit.unit_settings || {}),
      ...form.value,
    })
    emit('update:modelValue', false)
    emit('saved')
  } catch {
    // Error handled by caller
  } finally {
    saving.value = false
  }
}

defineExpose({ form, initForm, handleSave })
</script>
