<template>
  <el-dialog
    :model-value="modelValue"
    :title="title"
    width="760px"
    @update:model-value="emit('update:modelValue', $event)"
    @open="initForm"
  >
    <div
      v-if="unit"
      class="space-y-4"
    >
      <div class="grid grid-cols-1 gap-3 md:grid-cols-3">
        <div class="rounded-lg border border-slate-200 bg-slate-50 px-4 py-3">
          <div class="text-xs text-slate-500">
            {{ ui.t('dsStrategyUnit', 'Strategy Unit') }}
          </div>
          <div class="mt-1 text-sm font-semibold text-slate-700">
            {{ unit.display_name }}
          </div>
        </div>
        <div class="rounded-lg border border-slate-200 bg-slate-50 px-4 py-3">
          <div class="text-xs text-slate-500">
            {{ ui.t('dsSymbol', 'Symbol') }}
          </div>
          <div class="mt-1 text-sm font-semibold text-slate-700">
            {{ unit.symbols.join(', ') || '-' }}
          </div>
        </div>
        <div class="rounded-lg border border-slate-200 bg-slate-50 px-4 py-3">
          <div class="text-xs text-slate-500">
            {{ ui.t('dsTimeframe', 'Timeframe') }}
          </div>
          <div class="mt-1 text-sm font-semibold text-slate-700">
            {{ unit.timeframe || '1d' }} / N={{ unit.compression ?? 1 }}
          </div>
        </div>
      </div>

      <el-form
        :model="form"
        label-width="110px"
      >
        <div class="rounded-xl border border-slate-200 bg-white px-4 py-4">
          <el-row
            v-if="editableTimeframe"
            :gutter="20"
          >
            <el-col :span="12">
              <el-form-item :label="ui.t('dsTimeframe', 'Timeframe')">
                <el-select
                  v-model="form.timeframe"
                  style="width: 100%"
                >
                  <el-option
                    v-for="tf in ['1m', '5m', '15m', '30m', '1h', '4h', '1d']"
                    :key="tf"
                    :label="tf"
                    :value="tf"
                  />
                </el-select>
              </el-form-item>
            </el-col>
            <el-col :span="12">
              <el-form-item label="N">
                <el-input-number
                  v-model="form.timeframe_n"
                  :min="1"
                  :max="100"
                  style="width: 100%"
                />
              </el-form-item>
            </el-col>
          </el-row>

          <el-form-item :label="ui.t('dsRangeType', 'Range')">
            <el-radio-group v-model="form.range_type">
              <el-radio value="date">
                {{ ui.t('dsRangeDate', 'Date') }}
              </el-radio>
              <el-radio value="sample">
                {{ ui.t('dsRangeSample', 'Samples') }}
              </el-radio>
            </el-radio-group>
          </el-form-item>

          <el-form-item
            v-if="form.range_type === 'sample'"
            :label="ui.t('dsSampleCount', 'Samples')"
          >
            <el-input-number
              v-model="form.sample_count"
              :min="100"
              :max="100000"
              style="width: 200px"
            />
          </el-form-item>

          <el-row
            v-else
            :gutter="20"
          >
            <el-col :span="12">
              <el-form-item :label="ui.t('dsStartDate', 'Start')">
                <el-date-picker
                  v-model="form.start_date"
                  type="datetime"
                  style="width: 100%"
                />
              </el-form-item>
            </el-col>
            <el-col :span="12">
              <el-form-item :label="ui.t('dsEndDate', 'End')">
                <div class="flex w-full items-center gap-3">
                  <el-checkbox v-model="form.use_end_date" />
                  <el-date-picker
                    v-model="form.end_date"
                    type="datetime"
                    :disabled="!form.use_end_date"
                    style="width: 100%"
                  />
                </div>
              </el-form-item>
            </el-col>
          </el-row>

          <el-row :gutter="20">
            <el-col :span="8">
              <el-form-item :label="ui.t('dsAdjust', 'Adjust')">
                <el-radio-group v-model="form.adjust_type">
                  <el-radio value="none">
                    None
                  </el-radio>
                  <el-radio value="forward">
                    Forward
                  </el-radio>
                </el-radio-group>
              </el-form-item>
            </el-col>
            <el-col :span="8">
              <el-form-item :label="ui.t('dsSplit', 'Split')">
                <el-radio-group v-model="form.split_type">
                  <el-radio value="natural">
                    Natural
                  </el-radio>
                  <el-radio value="trading">
                    Trading
                  </el-radio>
                </el-radio-group>
              </el-form-item>
            </el-col>
            <el-col :span="8">
              <el-form-item :label="ui.t('dsSessionRange', 'Session')">
                <el-select
                  v-model="form.data_range"
                  style="width: 100%"
                >
                  <el-option
                    label="All"
                    value="all"
                  />
                  <el-option
                    label="Main"
                    value="main"
                  />
                  <el-option
                    label="Night"
                    value="night"
                  />
                </el-select>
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
import { toPickerDate, useWorkspaceI18n } from './i18n'
import type { UnitDataConfig, WorkspaceUnitRecord } from './types'

interface DataSourceFormState {
  timeframe: string
  timeframe_n: number
  range_type: 'date' | 'sample'
  sample_count: number
  start_date: Date
  end_date: Date
  use_end_date: boolean
  adjust_type: string
  split_type: string
  data_range: string
}

const props = withDefaults(
  defineProps<{
    modelValue: boolean
    unit: WorkspaceUnitRecord | null
    title?: string
    editableTimeframe?: boolean
    defaultRangeType?: 'date' | 'sample'
    defaultSplitType?: string
    showLiveFeedSection?: boolean
    showNote?: boolean
    onSave: (
      unitId: string,
      dataConfig: UnitDataConfig,
      meta?: { timeframe: string; timeframe_n: number },
    ) => Promise<void>
  }>(),
  {
    title: '',
    editableTimeframe: true,
    defaultRangeType: 'date',
    defaultSplitType: 'natural',
    showLiveFeedSection: false,
    showNote: false,
  },
)

const emit = defineEmits<{
  'update:modelValue': [value: boolean]
  saved: []
}>()

const ui = useWorkspaceI18n()
const saving = ref(false)

function defaultStartDate(): Date {
  return new Date('2020-01-01T00:00:00.000Z')
}

function defaultEndDate(): Date {
  return new Date()
}

const form = ref<DataSourceFormState>({
  timeframe: '1d',
  timeframe_n: 1,
  range_type: props.defaultRangeType,
  sample_count: 1000,
  start_date: defaultStartDate(),
  end_date: defaultEndDate(),
  use_end_date: true,
  adjust_type: 'none',
  split_type: props.defaultSplitType,
  data_range: 'all',
})

function initForm(): void {
  if (!props.unit) return
  const dc = props.unit.data_config || {}
  const rangeType: 'date' | 'sample' = dc.range_type === 'sample' ? 'sample' : props.defaultRangeType
  form.value = {
    timeframe: props.unit.timeframe || '1d',
    timeframe_n: props.unit.compression || 1,
    range_type: rangeType,
    sample_count: typeof dc.sample_count === 'number' && dc.sample_count > 0 ? dc.sample_count : 1000,
    start_date: toPickerDate(dc.start_date, defaultStartDate()),
    end_date: toPickerDate(dc.end_date, defaultEndDate()),
    use_end_date: dc.use_end_date !== false,
    adjust_type: typeof dc.adjust_type === 'string' && dc.adjust_type ? dc.adjust_type : 'none',
    split_type: typeof dc.split_type === 'string' && dc.split_type ? dc.split_type : props.defaultSplitType,
    data_range: typeof dc.data_range === 'string' && dc.data_range ? dc.data_range : 'all',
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
    const payload: UnitDataConfig = {
      range_type: form.value.range_type,
      sample_count: form.value.sample_count,
      start_date: form.value.start_date ? new Date(form.value.start_date).toISOString() : '',
      end_date: form.value.end_date ? new Date(form.value.end_date).toISOString() : '',
      use_end_date: form.value.use_end_date,
      adjust_type: form.value.adjust_type,
      split_type: form.value.split_type,
      data_range: form.value.data_range,
    }
    await props.onSave(props.unit.unit, payload, {
      timeframe: form.value.timeframe,
      timeframe_n: form.value.timeframe_n,
    })
    emit('update:modelValue', false)
    emit('saved')
  } catch {
    // Error handled by caller callback
  } finally {
    saving.value = false
  }
}

defineExpose({ form, initForm, handleSave })
</script>
