<template>
  <section
    class="panel price-fan-chart-panel"
    aria-labelledby="price-fan-chart-title"
  >
    <div class="panel-heading">
      <div>
        <p class="panel-kicker">
          {{ t('assetResearch.multiHorizon.fanKicker') }}
        </p>
        <h3 id="price-fan-chart-title">
          {{ t('assetResearch.multiHorizon.fanTitle') }}
        </h3>
      </div>
      <div class="fan-controls">
        <div
          class="axis-switcher"
          role="group"
          :aria-label="t('assetResearch.multiHorizon.axisGroupAria')"
        >
          <button
            v-for="opt in axisOptions"
            :key="opt.key"
            type="button"
            class="axis-btn"
            :class="{ 'is-active': activeAxis === opt.key }"
            :aria-pressed="activeAxis === opt.key"
            @click="emit('update:activeAxis', opt.key)"
          >
            {{ opt.label }}
          </button>
        </div>
        <button
          type="button"
          class="table-toggle-btn"
          :aria-pressed="showTable"
          @click="showTable = !showTable"
        >
          {{ showTable ? t('assetResearch.multiHorizon.toggleTableHide') : t('assetResearch.multiHorizon.toggleTableShow') }}
        </button>
      </div>
    </div>

    <div
      v-if="coneNodes.length"
      class="fan-svg-wrap"
    >
      <svg
        class="fan-svg"
        viewBox="0 0 760 280"
        role="img"
        :aria-label="t('assetResearch.multiHorizon.fanAria', { metric: currentAxisLabel })"
      >
        <line
          v-for="tick in yTicks"
          :key="`grid:${tick.y}`"
          x1="64"
          :y1="tick.y"
          x2="732"
          :y2="tick.y"
          class="grid-line"
        />
        <text
          v-for="tick in yTicks"
          :key="`lbl:${tick.y}`"
          x="58"
          :y="tick.y + 4"
          text-anchor="end"
          class="axis-tick-text"
        >{{ tick.label }}</text>

        <polyline
          v-if="historyPolyline"
          :points="historyPolyline"
          fill="none"
          class="history-line"
        />

        <line
          :x1="FAN_CUTOFF_X"
          y1="22"
          :x2="FAN_CUTOFF_X"
          y2="238"
          class="cutoff-line"
        />
        <text
          :x="FAN_CUTOFF_X"
          y="15"
          text-anchor="middle"
          class="cutoff-text"
        >{{ cutoffBanner }}</text>

        <polygon
          v-if="outerFanPolygon"
          :points="outerFanPolygon"
          class="outer-fan-area"
        />
        <polygon
          v-if="innerFanPolygon"
          :points="innerFanPolygon"
          class="inner-fan-area"
        />
        <polyline
          v-if="medianPolyline"
          :points="medianPolyline"
          fill="none"
          class="median-line"
        />

        <g
          v-for="node in coneNodes"
          :key="`pt:${node.horizonCode}`"
        >
          <circle
            :cx="node.x"
            :cy="toY(node.p50)"
            r="4.5"
            :class="node.coneOnly ? 'marker-cone-only' : 'marker-calibrated'"
          />
          <text
            :x="node.x"
            y="260"
            text-anchor="middle"
            class="axis-tick-text"
          >{{ node.horizonCode }}</text>
        </g>
      </svg>

      <div class="fan-legend">
        <span class="legend-item"><i class="swatch swatch-history" />{{ t('assetResearch.multiHorizon.legendHistory') }}</span>
        <span class="legend-item"><i class="swatch swatch-outer" />{{ t('assetResearch.multiHorizon.legendOuterBand') }}</span>
        <span class="legend-item"><i class="swatch swatch-inner" />{{ t('assetResearch.multiHorizon.legendInnerBand') }}</span>
        <span class="legend-item"><i class="swatch swatch-median" />{{ t('assetResearch.multiHorizon.legendMedian') }}</span>
        <span
          v-if="hasConeOnlyHorizons"
          class="legend-item cone-note"
        >{{ t('assetResearch.multiHorizon.legendConeOnly') }}</span>
      </div>
    </div>
    <p
      v-else
      class="empty-copy"
    >
      {{ t('assetResearch.multiHorizon.noChartData') }}
    </p>

    <div
      v-if="showTable && coneNodes.length"
      class="fan-data-table-wrap"
    >
      <table class="fan-data-table">
        <caption class="sr-only">
          {{ t('assetResearch.multiHorizon.dataTableCaption') }}
        </caption>
        <thead>
          <tr>
            <th scope="col">
              {{ t('assetResearch.multiHorizon.colStage') }}
            </th>
            <th scope="col">
              {{ t('assetResearch.multiHorizon.colP10') }}
            </th>
            <th scope="col">
              {{ t('assetResearch.multiHorizon.colP25') }}
            </th>
            <th scope="col">
              {{ t('assetResearch.multiHorizon.colP50') }}
            </th>
            <th scope="col">
              {{ t('assetResearch.multiHorizon.colP75') }}
            </th>
            <th scope="col">
              {{ t('assetResearch.multiHorizon.colP90') }}
            </th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="anchorValue !== null">
            <td>{{ t('assetResearch.multiHorizon.pitAnchorRow', { count: historyPoints.length }) }}</td>
            <td>-</td>
            <td>-</td>
            <td><strong>{{ formatAxisValue(anchorValue) }}</strong></td>
            <td>-</td>
            <td>-</td>
          </tr>
          <tr
            v-for="node in coneNodes"
            :key="`tbl:${node.horizonCode}`"
          >
            <td>{{ node.horizonCode }} ({{ node.effectiveCode }})</td>
            <td>{{ formatAxisValue(node.p10) }}</td>
            <td>{{ formatAxisValue(node.p25) }}</td>
            <td><strong>{{ formatAxisValue(node.p50) }}</strong></td>
            <td>{{ formatAxisValue(node.p75) }}</td>
            <td>{{ formatAxisValue(node.p90) }}</td>
          </tr>
        </tbody>
      </table>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'

import type { AssetReferenceSeriesResponse, PublicTermForecastItem } from '@/api/assetResearch'
import {
  buildForecastConeNodes,
  computeYDomain,
  extractHistoryValuesForAxis,
  FAN_CUTOFF_X,
  FAN_LEFT_X,
  formatFanAxisValue,
  mapValueToSvgY,
  resolveBaseReferencePrice,
} from '@/components/asset-research/priceFanChartGeometry'
import type { AuxiliaryAxisOption } from '@/composables/useAssetTermForecasts'

const props = withDefaults(
  defineProps<{
    forecasts: PublicTermForecastItem[]
    referenceSeries?: AssetReferenceSeriesResponse | null
    auxiliaryOptions?: AuxiliaryAxisOption[]
    activeAxis?: string
    hasPriceQuantiles?: boolean
  }>(),
  {
    referenceSeries: null,
    auxiliaryOptions: () => [],
    activeAxis: 'price',
    hasPriceQuantiles: true,
  },
)

const emit = defineEmits<{
  'update:activeAxis': [axisKey: string]
}>()

const { t } = useI18n()
const showTable = ref(false)

function localizedMetricLabel(metricCode: string, unit: string): string {
  const slug = metricCode.replace(/\./g, '_')
  const key = `assetResearch.multiHorizon.metrics.${slug}`
  const translated = t(key)
  return translated !== key ? translated : `${metricCode} (${unit})`
}

const axisOptions = computed(() => {
  const items: Array<{ key: string; label: string; unit: string }> = []
  if (props.hasPriceQuantiles) {
    items.push({
      key: 'price',
      label: t('assetResearch.multiHorizon.axisPrice'),
      unit: props.forecasts[0]?.currency ?? 'price',
    })
  }
  items.push({ key: 'return', label: t('assetResearch.multiHorizon.axisReturn'), unit: 'pct' })
  for (const aux of props.auxiliaryOptions) {
    items.push({
      key: aux.axisKey,
      label: localizedMetricLabel(aux.metricCode, aux.unit),
      unit: aux.unit,
    })
  }
  return items
})

const activeAuxOption = computed(() =>
  props.activeAxis.startsWith('aux:')
    ? props.auxiliaryOptions.find((item) => item.axisKey === props.activeAxis) ?? null
    : null,
)

const currentAxisLabel = computed(
  () => axisOptions.value.find((item) => item.key === props.activeAxis)?.label ?? props.activeAxis,
)

const baseReferencePrice = computed(() =>
  resolveBaseReferencePrice(props.forecasts, props.referenceSeries),
)

const historyPoints = computed(() =>
  extractHistoryValuesForAxis(
    props.referenceSeries,
    props.activeAxis,
    baseReferencePrice.value,
    activeAuxOption.value,
  ),
)

const anchorValue = computed<number | null>(() => {
  if (historyPoints.value.length) return historyPoints.value[historyPoints.value.length - 1]
  return props.activeAxis === 'price' ? baseReferencePrice.value : 0
})

const coneNodes = computed(() =>
  buildForecastConeNodes(props.forecasts, props.activeAxis, activeAuxOption.value),
)

const hasConeOnlyHorizons = computed(() => coneNodes.value.some((n) => n.coneOnly))
const yDomain = computed(() => computeYDomain(historyPoints.value, anchorValue.value, coneNodes.value))
const toY = (val: number) => mapValueToSvgY(val, yDomain.value)
const formatAxisValue = (val: number) => formatFanAxisValue(val, props.activeAxis, activeAuxOption.value)

const yTicks = computed(() => {
  const [min, max] = yDomain.value
  return [0, 0.25, 0.5, 0.75, 1].map((frac) => {
    const val = min + (max - min) * frac
    return { y: toY(val), label: formatAxisValue(val) }
  })
})

const historyPolyline = computed(() => {
  const pts = historyPoints.value
  if (pts.length < 2) return ''
  const span = FAN_CUTOFF_X - FAN_LEFT_X
  return pts
    .map((val, idx) => `${(FAN_LEFT_X + (span * idx) / (pts.length - 1)).toFixed(2)},${toY(val)}`)
    .join(' ')
})

const outerFanPolygon = computed(() => {
  if (!coneNodes.value.length) return ''
  const anchor = anchorValue.value ?? coneNodes.value[0].p50
  const upper = coneNodes.value.map((n) => `${n.x},${toY(n.p90)}`)
  const lower = [...coneNodes.value].reverse().map((n) => `${n.x},${toY(n.p10)}`)
  return [`${FAN_CUTOFF_X},${toY(anchor)}`, ...upper, ...lower].join(' ')
})

const innerFanPolygon = computed(() => {
  if (!coneNodes.value.length) return ''
  const anchor = anchorValue.value ?? coneNodes.value[0].p50
  const upper = coneNodes.value.map((n) => `${n.x},${toY(n.p75)}`)
  const lower = [...coneNodes.value].reverse().map((n) => `${n.x},${toY(n.p25)}`)
  return [`${FAN_CUTOFF_X},${toY(anchor)}`, ...upper, ...lower].join(' ')
})

const medianPolyline = computed(() => {
  if (!coneNodes.value.length) return ''
  const anchor = anchorValue.value ?? coneNodes.value[0].p50
  return [`${FAN_CUTOFF_X},${toY(anchor)}`, ...coneNodes.value.map((n) => `${n.x},${toY(n.p50)}`)].join(' ')
})

const cutoffBanner = computed(() =>
  t('assetResearch.multiHorizon.cutoffDivider', {
    date: props.referenceSeries?.cutoff_at?.slice(0, 10) ?? 't0',
  }),
)
</script>

<style scoped>
.price-fan-chart-panel { display: grid; gap: 16px; }
.fan-controls { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
.axis-switcher { display: inline-flex; flex-wrap: wrap; gap: 4px; padding: 3px; border-radius: 8px; background: var(--el-fill-color-light); }
.axis-btn, .table-toggle-btn { padding: 5px 10px; border: 1px solid transparent; border-radius: 6px; background: transparent; color: var(--el-text-color-regular); font-size: 12px; font-weight: 600; cursor: pointer; }
.axis-btn.is-active { background: var(--el-bg-color); border-color: var(--el-border-color); color: var(--el-color-primary); box-shadow: 0 1px 3px rgba(15, 23, 42, 0.08); }
.table-toggle-btn { border-color: var(--el-border-color); background: var(--el-bg-color); }
.fan-svg-wrap { display: grid; gap: 10px; }
.fan-svg { width: 100%; height: auto; overflow: visible; }
.grid-line { stroke: var(--el-border-color-lighter); stroke-width: 1; }
.axis-tick-text { fill: var(--el-text-color-secondary); font-size: 11px; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; }
.history-line { stroke: #334155; stroke-width: 2; }
.cutoff-line { stroke: #d97706; stroke-width: 1.5; stroke-dasharray: 4 3; }
.cutoff-text { fill: #b45309; font-size: 11px; font-weight: 600; }
.outer-fan-area { fill: rgba(37, 99, 235, 0.13); }
.inner-fan-area { fill: rgba(37, 99, 235, 0.24); }
.median-line { stroke: #2563eb; stroke-width: 2.2; }
.marker-calibrated { fill: #2563eb; stroke: #ffffff; stroke-width: 1.5; }
.marker-cone-only { fill: #ffffff; stroke: #4f46e5; stroke-width: 2; stroke-dasharray: 2 1; }
.fan-legend { display: flex; flex-wrap: wrap; gap: 14px; color: var(--el-text-color-secondary); font-size: 12px; }
.legend-item { display: inline-flex; align-items: center; gap: 6px; }
.swatch { display: inline-block; width: 12px; height: 10px; border-radius: 2px; }
.swatch-history { height: 2px; background: #334155; }
.swatch-outer { background: rgba(37, 99, 235, 0.18); border: 1px solid rgba(37, 99, 235, 0.35); }
.swatch-inner { background: rgba(37, 99, 235, 0.34); }
.swatch-median { height: 2.5px; background: #2563eb; }
.cone-note { color: #3730a3; }
.fan-data-table-wrap { overflow-x: auto; }
.fan-data-table { width: 100%; border-collapse: collapse; font-size: 12px; }
.fan-data-table th, .fan-data-table td { padding: 8px 10px; border-bottom: 1px solid var(--el-border-color-lighter); text-align: left; }
.fan-data-table th { background: var(--el-fill-color-lighter); color: var(--el-text-color-secondary); }
.sr-only { position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px; overflow: hidden; clip: rect(0, 0, 0, 0); white-space: nowrap; border: 0; }
</style>
