<template>
  <el-dialog
    :model-value="modelValue"
    :title="title"
    width="980px"
    @update:model-value="emit('update:modelValue', $event)"
  >
    <div class="space-y-4">
      <div class="grid grid-cols-1 gap-3 md:grid-cols-4">
        <div class="rounded-lg border border-slate-200 bg-slate-50 px-4 py-3">
          <div class="text-xs text-slate-500">
            Days
          </div>
          <div class="mt-1 text-lg font-semibold text-slate-700">
            {{ summaries.length }}
          </div>
        </div>
        <div class="rounded-lg border border-slate-200 bg-slate-50 px-4 py-3">
          <div class="text-xs text-slate-500">
            {{ labels.cumPnl || 'Cumulative PnL' }}
          </div>
          <div
            class="mt-1 text-lg font-semibold"
            :class="signedTextClass(totalCumulativePnl)"
          >
            {{ formatSignedValue(totalCumulativePnl, 2) }}
          </div>
        </div>
        <div class="rounded-lg border border-slate-200 bg-slate-50 px-4 py-3">
          <div class="text-xs text-slate-500">
            {{ labels.tradeCount || 'Trades' }}
          </div>
          <div class="mt-1 text-lg font-semibold text-slate-700">
            {{ totalTradeCount }}
          </div>
        </div>
        <div class="rounded-lg border border-slate-200 bg-slate-50 px-4 py-3">
          <div class="text-xs text-slate-500">
            Best PnL
          </div>
          <div
            class="mt-1 text-lg font-semibold"
            :class="signedTextClass(bestDailyPnl)"
          >
            {{ formatSignedValue(bestDailyPnl, 2) }}
          </div>
        </div>
      </div>

      <div class="rounded-xl border border-slate-200 bg-white px-4 py-4">
        <div class="grid grid-cols-1 gap-3 md:grid-cols-4">
          <el-select
            v-model="selectedUnitId"
            clearable
            size="small"
          >
            <el-option
              label="All"
              value=""
            />
            <el-option
              v-for="opt in unitOptions"
              :key="opt.id"
              :label="opt.label"
              :value="opt.id"
            />
          </el-select>
          <el-date-picker
            v-model="startDate"
            type="date"
            value-format="YYYY-MM-DD"
            :placeholder="labels.startDatePlaceholder || 'Start date'"
            size="small"
          />
          <el-date-picker
            v-model="endDate"
            type="date"
            value-format="YYYY-MM-DD"
            :placeholder="labels.endDatePlaceholder || 'End date'"
            size="small"
          />
          <div class="flex gap-2">
            <el-button
              size="small"
              :loading="loading"
              type="primary"
              @click="loadSummary"
            >
              {{ labels.queryBtn || 'Query' }}
            </el-button>
            <el-button
              size="small"
              @click="resetFilters"
            >
              {{ labels.resetBtn || 'Reset' }}
            </el-button>
          </div>
        </div>
      </div>

      <el-table
        :data="summaries"
        stripe
        border
        size="small"
        class="bt-ws-dialog-table"
        :empty-text="labels.emptyText || 'No daily stats'"
      >
        <el-table-column
          prop="trading_date"
          :label="labels.day || 'Date'"
          width="120"
        />
        <el-table-column
          :label="labels.dailyPnl || 'Daily PnL'"
          width="120"
          align="right"
        >
          <template #default="{ row }">
            <span :class="signedTextClass(row.daily_pnl)">
              {{ formatSignedValue(row.daily_pnl, 2) }}
            </span>
          </template>
        </el-table-column>
        <el-table-column
          prop="trade_count"
          :label="labels.tradeCount || 'Trades'"
          width="100"
          align="right"
        />
        <el-table-column
          :label="labels.cumPnl || 'Cumulative PnL'"
          width="120"
          align="right"
        >
          <template #default="{ row }">
            <span :class="signedTextClass(row.cumulative_pnl)">
              {{ formatSignedValue(row.cumulative_pnl, 2) }}
            </span>
          </template>
        </el-table-column>
        <el-table-column
          :label="labels.maxDrawdown || 'Max Drawdown'"
          width="110"
          align="right"
        >
          <template #default="{ row }">
            {{ formatSignedValue(row.max_drawdown, 2, '%') }}
          </template>
        </el-table-column>
      </el-table>
    </div>
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { SummaryDailyStatsRow } from '../core/types'
import { formatSignedValue, signedTextClass } from './utils'

const props = withDefaults(
  defineProps<{
    modelValue: boolean
    schemaMode?: string
    title?: string
    unitOptions?: Array<{ id: string; label: string }>
    labels?: Record<string, string>
    loadSummaryStats: (query: {
      unit_id?: string
      start_date?: string
      end_date?: string
    }) => Promise<SummaryDailyStatsRow[]>
    onError?: (error: unknown) => void
  }>(),
  {
    schemaMode: 'summary',
    title: '',
    unitOptions: () => [],
    labels: () => ({}),
    onError: undefined,
  },
)

const emit = defineEmits<{
  'update:modelValue': [value: boolean]
}>()

const loading = ref(false)
const selectedUnitId = ref('')
const startDate = ref('')
const endDate = ref('')
const summaries = ref<SummaryDailyStatsRow[]>([])

const totalTradeCount = computed(() =>
  summaries.value.reduce((sum, item) => sum + Number(item.trade_count || 0), 0),
)

const totalCumulativePnl = computed(() => {
  if (!summaries.value.length) return 0
  const raw = Number(summaries.value[summaries.value.length - 1]?.cumulative_pnl)
  return Number.isFinite(raw) ? raw : 0
})

const bestDailyPnl = computed(() => {
  if (!summaries.value.length) return 0
  const finite = summaries.value
    .map(item => Number(item.daily_pnl))
    .filter(val => Number.isFinite(val))
  return finite.length ? Math.max(...finite) : 0
})

async function loadSummary(): Promise<void> {
  loading.value = true
  try {
    summaries.value = await props.loadSummaryStats({
      unit_id: selectedUnitId.value || undefined,
      start_date: startDate.value || undefined,
      end_date: endDate.value || undefined,
    })
  } catch (error: unknown) {
    props.onError?.(error)
  } finally {
    loading.value = false
  }
}

function resetFilters(): void {
  selectedUnitId.value = ''
  startDate.value = ''
  endDate.value = ''
  void loadSummary()
}

watch(
  () => props.modelValue,
  (open) => {
    if (open) void loadSummary()
  },
)
</script>
