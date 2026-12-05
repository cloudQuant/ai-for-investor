<template>
  <el-dialog
    :model-value="modelValue"
    :title="title"
    width="980px"
    @update:model-value="emit('update:modelValue', $event)"
  >
    <div
      v-if="snapshot"
      class="space-y-4 text-sm"
    >
      <div class="flex flex-wrap items-center justify-end gap-2">
        <el-button
          size="small"
          @click="emit('open-logs')"
        >
          {{ snapshotLabels.viewRunFile || 'Logs' }}
        </el-button>
        <el-button
          v-if="allowOpenDirectory"
          type="primary"
          size="small"
          @click="emit('open-runtime-dir')"
        >
          {{ snapshotLabels.openUnit || 'Open Folder' }}
        </el-button>
      </div>

      <div class="grid grid-cols-1 gap-3 md:grid-cols-4">
        <div class="rounded-lg border border-slate-200 bg-slate-50 px-4 py-3">
          <div class="text-xs text-slate-500">
            {{ snapshotLabels.unit || 'Unit' }}
          </div>
          <div class="mt-1 font-semibold text-slate-700">
            {{ snapshot.name }}
          </div>
          <div class="text-xs text-slate-400">
            {{ snapshot.symbol || '-' }} / {{ snapshot.timeframe || '-' }}
          </div>
        </div>
        <div class="rounded-lg border border-slate-200 bg-slate-50 px-4 py-3">
          <div class="text-xs text-slate-500">
            {{ snapshotLabels.tradingMode || 'Mode' }}
          </div>
          <div class="mt-1 font-semibold text-slate-700">
            {{ snapshot.trading_mode || '-' }}
          </div>
          <div class="text-xs text-slate-400">
            {{ snapshot.status_label || '-' }}
          </div>
        </div>
        <div class="rounded-lg border border-slate-200 bg-slate-50 px-4 py-3">
          <div class="text-xs text-slate-500">
            {{ snapshotLabels.gateway || 'Gateway' }}
          </div>
          <div class="mt-1 font-semibold text-slate-700">
            {{ snapshot.gateway_summary || '-' }}
          </div>
          <div class="text-xs text-slate-400">
            {{ snapshotLabels.instance || 'Instance' }} {{ snapshot.instance_id || '-' }}
          </div>
        </div>
        <div class="rounded-lg border border-slate-200 bg-slate-50 px-4 py-3">
          <div class="text-xs text-slate-500">
            {{ snapshotLabels.lastUpdate || 'Updated' }}
          </div>
          <div class="mt-1 font-semibold text-slate-700">
            {{ snapshot.updated_at || '-' }}
          </div>
          <div class="text-xs text-slate-400">
            {{ snapshotLabels.tradingDay || 'Day' }} {{ snapshot.trading_day || '-' }}
          </div>
        </div>
      </div>

      <div class="grid grid-cols-1 gap-3 md:grid-cols-4">
        <div class="rounded-lg border border-slate-200 bg-white px-4 py-3">
          <div class="text-xs text-slate-500">
            {{ snapshotLabels.longShort || 'Long / Short' }}
          </div>
          <div class="mt-1 text-lg font-semibold text-slate-700">
            {{ formatPositionQuantity(snapshot.long_position) }} / {{ formatPositionQuantity(snapshot.short_position) }}
          </div>
        </div>
        <div class="rounded-lg border border-slate-200 bg-white px-4 py-3">
          <div class="text-xs text-slate-500">
            {{ snapshotLabels.todayPnl || 'Today PnL' }}
          </div>
          <div
            class="mt-1 text-lg font-semibold"
            :class="signedTextClass(snapshot.today_pnl)"
          >
            {{ formatSignedValue(snapshot.today_pnl, 2) }}
          </div>
        </div>
        <div class="rounded-lg border border-slate-200 bg-white px-4 py-3">
          <div class="text-xs text-slate-500">
            {{ snapshotLabels.cumPnl || 'Cumulative PnL' }}
          </div>
          <div
            class="mt-1 text-lg font-semibold"
            :class="signedTextClass(snapshot.cumulative_pnl)"
          >
            {{ formatSignedValue(snapshot.cumulative_pnl, 2) }}
          </div>
        </div>
        <div class="rounded-lg border border-slate-200 bg-white px-4 py-3">
          <div class="text-xs text-slate-500">
            {{ snapshotLabels.leveragePrice || 'Leverage / Price' }}
          </div>
          <div class="mt-1 text-lg font-semibold text-slate-700">
            {{ formatFixedNumber(snapshot.leverage, 2) }} / {{ formatFixedNumber(snapshot.latest_price, 4) }}
          </div>
        </div>
      </div>

      <div class="rounded-xl border border-slate-200 bg-white px-4 py-4">
        <div class="mb-3 text-sm font-medium text-slate-700">
          {{ snapshotLabels.tradeDetail || 'Trades' }}
        </div>
        <el-table
          :data="snapshot.trades"
          size="small"
          border
          :empty-text="snapshotLabels.noTradeDetail || 'No trades'"
        >
          <el-table-column
            prop="id"
            :label="snapshotLabels.colTradeId || 'ID'"
            width="90"
          />
          <el-table-column
            prop="data_name"
            :label="snapshotLabels.colContract || 'Contract'"
            min-width="130"
          />
          <el-table-column
            :label="snapshotLabels.colDirection || 'Direction'"
            width="90"
          >
            <template #default="{ row }">
              {{ formatDirection ? formatDirection(row.direction) : String(row.direction ?? '-') }}
            </template>
          </el-table-column>
          <el-table-column
            prop="size"
            :label="snapshotLabels.colQty || 'Qty'"
            width="90"
            align="right"
          />
          <el-table-column
            :label="snapshotLabels.colPrice || 'Price'"
            width="110"
            align="right"
          >
            <template #default="{ row }">
              {{ formatFixedNumber(Number(row.price), 4) }}
            </template>
          </el-table-column>
          <el-table-column
            :label="snapshotLabels.colOpenTime || 'Open Time'"
            min-width="150"
          >
            <template #default="{ row }">
              {{ formatTradeTime ? formatTradeTime(row.dtopen) : String(row.dtopen ?? '-') }}
            </template>
          </el-table-column>
          <el-table-column
            :label="snapshotLabels.colCloseTime || 'Close Time'"
            min-width="150"
          >
            <template #default="{ row }">
              {{ formatTradeTime ? formatTradeTime(row.dtclose) : String(row.dtclose ?? '-') }}
            </template>
          </el-table-column>
        </el-table>
      </div>
    </div>
  </el-dialog>
</template>

<script setup lang="ts">
import type { SnapshotUnitDetailData } from '../core/types'
import {
  formatFixedNumber,
  formatPositionQuantity,
  formatSignedValue,
  signedTextClass,
} from './utils'

withDefaults(
  defineProps<{
    modelValue: boolean
    mode?: string
    title?: string
    snapshot: SnapshotUnitDetailData | null
    allowOpenDirectory?: boolean
    snapshotLabels?: Record<string, string>
    formatDirection?: (value: unknown) => string
    formatTradeTime?: (value: unknown) => string
  }>(),
  {
    mode: 'snapshot',
    title: '',
    allowOpenDirectory: true,
    snapshotLabels: () => ({}),
    formatDirection: undefined,
    formatTradeTime: undefined,
  },
)

const emit = defineEmits<{
  'update:modelValue': [value: boolean]
  'open-logs': []
  'open-runtime-dir': []
}>()
</script>
