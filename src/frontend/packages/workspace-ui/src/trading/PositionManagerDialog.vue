<template>
  <el-dialog
    :model-value="modelValue"
    :title="title"
    width="1180px"
    @update:model-value="emit('update:modelValue', $event)"
  >
    <div class="space-y-4">
      <div class="grid grid-cols-1 gap-3 md:grid-cols-4">
        <div class="rounded-lg border border-slate-200 bg-slate-50 px-4 py-3">
          <div class="text-xs text-slate-500">
            Positions
          </div>
          <div class="mt-1 text-lg font-semibold text-slate-700">
            {{ positions.length }}
          </div>
        </div>
        <div class="rounded-lg border border-red-200 bg-red-50 px-4 py-3">
          <div class="text-xs text-red-500">
            Long
          </div>
          <div class="mt-1 text-lg font-semibold text-red-600">
            {{ formatCompactAmount(summary.total_long_value) }}
          </div>
        </div>
        <div class="rounded-lg border border-green-200 bg-green-50 px-4 py-3">
          <div class="text-xs text-green-500">
            Short
          </div>
          <div class="mt-1 text-lg font-semibold text-green-600">
            {{ formatCompactAmount(summary.total_short_value) }}
          </div>
        </div>
        <div class="rounded-lg border border-slate-200 bg-white px-4 py-3">
          <div class="text-xs text-slate-500">
            {{ labels.pnl || 'PnL' }}
          </div>
          <div
            class="mt-1 text-lg font-semibold"
            :class="signedTextClass(summary.total_pnl)"
          >
            {{ formatSignedValue(summary.total_pnl, 2) }}
          </div>
        </div>
      </div>

      <div class="flex items-center justify-between rounded-lg border border-slate-200 bg-white px-4 py-3">
        <div class="text-sm text-slate-500">
          {{ labels.aggSummaryPrefix || '' }} {{ positions.length }} {{ labels.aggSummarySuffix || '' }}
        </div>
        <el-button
          size="small"
          :loading="loading"
          @click="loadPositions"
        >
          Refresh
        </el-button>
      </div>

      <el-table
        :data="positions"
        stripe
        size="small"
        border
        class="bt-ws-dialog-table"
        :empty-text="labels.emptyText || 'No positions'"
      >
        <el-table-column
          prop="unit_name"
          label="Unit"
          min-width="150"
          show-overflow-tooltip
        />
        <el-table-column
          prop="symbol"
          :label="labels.instrument || 'Symbol'"
          width="110"
        />
        <el-table-column
          prop="symbol_name"
          :label="labels.symbolName || 'Name'"
          width="120"
          show-overflow-tooltip
        />
        <el-table-column
          :label="labels.mode || 'Mode'"
          width="90"
          align="center"
        >
          <template #default="{ row }">
            <el-tag
              :type="row.trading_mode === 'live' ? 'danger' : 'info'"
              size="small"
            >
              {{ row.trading_mode === 'live' ? (labels.modeLive || 'Live') : (labels.modeSim || 'Sim') }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column
          label="Long"
          width="90"
          align="right"
        >
          <template #default="{ row }">
            {{ formatPositionQuantity(row.long_position) }}
          </template>
        </el-table-column>
        <el-table-column
          label="Short"
          width="90"
          align="right"
        >
          <template #default="{ row }">
            {{ formatPositionQuantity(row.short_position) }}
          </template>
        </el-table-column>
        <el-table-column
          :label="labels.avgPrice || 'Avg Price'"
          width="100"
          align="right"
        >
          <template #default="{ row }">
            {{ formatFixedNumber(row.avg_price, 4) }}
          </template>
        </el-table-column>
        <el-table-column
          :label="labels.lastPrice || 'Last Price'"
          width="100"
          align="right"
        >
          <template #default="{ row }">
            {{ formatFixedNumber(row.latest_price, 4) }}
          </template>
        </el-table-column>
        <el-table-column
          :label="labels.pnl || 'PnL'"
          width="110"
          align="right"
        >
          <template #default="{ row }">
            <span :class="signedTextClass(row.position_pnl)">
              {{ formatSignedValue(row.position_pnl, 2) }}
            </span>
          </template>
        </el-table-column>
        <el-table-column
          :label="labels.marketValue || 'Market Value'"
          width="120"
          align="right"
        >
          <template #default="{ row }">
            {{ formatCompactAmount(row.market_value) }}
          </template>
        </el-table-column>
        <el-table-column
          :label="labels.marginValue || 'Margin'"
          width="110"
          align="right"
        >
          <template #default="{ row }">
            {{ formatCompactAmount(row.margin_value) }}
          </template>
        </el-table-column>
        <el-table-column
          :label="labels.leverage || 'Leverage'"
          width="80"
          align="right"
        >
          <template #default="{ row }">
            {{ formatFixedNumber(row.leverage, 2) }}
          </template>
        </el-table-column>
        <el-table-column
          :label="labels.commission || 'Commission'"
          width="95"
          align="right"
        >
          <template #default="{ row }">
            {{ formatFixedNumber(row.commission, 2) }}
          </template>
        </el-table-column>
        <el-table-column
          :label="labels.valuationStatus || 'Status'"
          width="125"
          align="center"
        >
          <template #default="{ row }">
            <el-tooltip
              :content="renderValuationTooltip(row)"
              placement="top"
            >
              <el-tag
                :type="valuationTag(row)"
                size="small"
              >
                {{ renderValuationLabel(row) }}
              </el-tag>
            </el-tooltip>
          </template>
        </el-table-column>
      </el-table>
    </div>
  </el-dialog>
</template>

<script setup lang="ts">
import { reactive, ref, watch } from 'vue'
import {
  formatFixedNumber,
  formatPositionQuantity,
  formatSignedValue,
  signedTextClass,
  type AggregatedPositionRow,
} from './utils'

const POSITION_EPSILON = 1e-12

const props = withDefaults(
  defineProps<{
    modelValue: boolean
    mode?: string
    title?: string
    labels?: Record<string, string>
    loadAggregated: () => Promise<AggregatedPositionRow[]>
    formatValuationLabel?: (row: AggregatedPositionRow) => string
    formatValuationTooltip?: (row: AggregatedPositionRow) => string
    onError?: (error: unknown) => void
  }>(),
  {
    mode: 'aggregated',
    title: '',
    labels: () => ({}),
    formatValuationLabel: undefined,
    formatValuationTooltip: undefined,
    onError: undefined,
  },
)

const emit = defineEmits<{
  'update:modelValue': [value: boolean]
}>()

const loading = ref(false)
const positions = ref<AggregatedPositionRow[]>([])
const summary = reactive({
  total_long_value: 0,
  total_short_value: 0,
  total_pnl: 0,
})

function roundAmount(value: number): number {
  return Math.round((Number(value) || 0) * 100) / 100
}

function rebuildSummary(rows: AggregatedPositionRow[]): void {
  const totals = rows.reduce(
    (acc, item) => {
      const longMv = Number(item.long_market_value)
      const shortMv = Number(item.short_market_value)
      if (Number.isFinite(longMv) || Number.isFinite(shortMv)) {
        acc.total_long_value += Number.isFinite(longMv) ? Math.max(longMv, 0) : 0
        acc.total_short_value += Number.isFinite(shortMv) ? Math.max(shortMv, 0) : 0
        acc.total_pnl += Number(item.position_pnl || 0)
        return acc
      }
      const longPos = Math.max(Number(item.long_position || 0), 0)
      const shortPos = Math.max(Number(item.short_position || 0), 0)
      const mv = Math.abs(Number(item.market_value || 0))
      const totalPos = longPos + shortPos
      if (totalPos > 0) {
        acc.total_long_value += mv * (longPos / totalPos)
        acc.total_short_value += mv * (shortPos / totalPos)
      }
      acc.total_pnl += Number(item.position_pnl || 0)
      return acc
    },
    { total_long_value: 0, total_short_value: 0, total_pnl: 0 },
  )
  summary.total_long_value = roundAmount(totals.total_long_value)
  summary.total_short_value = roundAmount(totals.total_short_value)
  summary.total_pnl = roundAmount(totals.total_pnl)
}

async function loadPositions(): Promise<void> {
  loading.value = true
  try {
    const raw = await props.loadAggregated()
    positions.value = raw.filter(
      row =>
        Math.abs(Number(row.long_position || 0)) > POSITION_EPSILON
        || Math.abs(Number(row.short_position || 0)) > POSITION_EPSILON,
    )
    rebuildSummary(positions.value)
  } catch (error: unknown) {
    positions.value = []
    rebuildSummary([])
    props.onError?.(error)
  } finally {
    loading.value = false
  }
}

watch(
  () => props.modelValue,
  (open) => {
    if (open) void loadPositions()
  },
)

function formatCompactAmount(value: number | null | undefined, digits = 2): string {
  if (value == null || Number.isNaN(value)) return '-'
  const num = Number(value)
  if (!Number.isFinite(num)) return '-'
  const abs = Math.abs(num)
  if (abs >= 100000000) {
    return `${(num / 100000000).toFixed(digits)}${props.labels.amountYi || 'B'}`
  }
  if (abs >= 10000) {
    return `${(num / 10000).toFixed(digits)}${props.labels.amountWan || 'W'}`
  }
  return num.toFixed(digits)
}

function valuationTag(rawRow: unknown): 'success' | 'danger' | 'warning' | 'info' {
  const row = rawRow as AggregatedPositionRow
  const status = String(row.valuation_status || '').toLowerCase()
  if (row.position_source === 'gateway' && status === 'confirmed') return 'success'
  if (status === 'stale_fallback') return 'danger'
  if (status === 'estimated' || (row.valuation_warnings?.length ?? 0) > 0) return 'warning'
  return 'info'
}

function renderValuationLabel(rawRow: unknown): string {
  const row = rawRow as AggregatedPositionRow
  return props.formatValuationLabel ? props.formatValuationLabel(row) : (row.valuation_status || '-')
}

function renderValuationTooltip(rawRow: unknown): string {
  const row = rawRow as AggregatedPositionRow
  return props.formatValuationTooltip ? props.formatValuationTooltip(row) : ''
}

defineExpose({
  positions,
  summary,
  loading,
  loadPositions,
})
</script>
