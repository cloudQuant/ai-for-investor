<template>
  <section
    class="panel multi-horizon-matrix-panel"
    aria-labelledby="multi-horizon-matrix-title"
  >
    <div class="panel-heading">
      <div>
        <p class="panel-kicker">
          {{ t('assetResearch.multiHorizon.matrixKicker') }}
        </p>
        <h3 id="multi-horizon-matrix-title">
          {{ t('assetResearch.multiHorizon.matrixTitle') }}
        </h3>
        <p
          v-if="headlineForecast"
          class="basis-summary"
        >
          {{
            t('assetResearch.multiHorizon.basisSummary', {
              metric: headlineForecast.primary_metric_code,
              basis: headlineForecast.return_basis,
              cost: formatRatioPercent(headlineForecast.cost_rate_assumed),
              tau: formatRatioPercent(headlineForecast.neutral_band_tau),
            })
          }}
        </p>
      </div>
      <CalibrationReliabilityBadge
        v-if="headlineForecast"
        :tier="headlineForecast.disclosure_tier"
        :n-eff="headlineForecast.n_eff"
        :calibration-version="headlineForecast.calibration_version"
        :head-spec-hash="headlineForecast.head_spec_hash"
      />
    </div>

    <p
      v-if="loading && !forecasts.length"
      class="empty-copy"
    >
      {{ t('assetResearch.multiHorizon.loading') }}
    </p>
    <p
      v-else-if="error && !forecasts.length"
      class="notice error"
    >
      {{ error }}
    </p>
    <template v-else-if="forecasts.length">
      <p
        v-if="isAllRegionRestricted"
        class="notice warning"
      >
        {{ t('assetResearch.multiHorizon.regionRestrictedNotice') }}
      </p>
      <p
        v-if="hasCalendarUncovered"
        class="notice warning"
      >
        {{ t('assetResearch.multiHorizon.calendarUncoveredNotice') }}
      </p>

      <div class="matrix-table-wrap">
        <table class="prob-matrix-table">
          <caption class="sr-only">
            {{ t('assetResearch.multiHorizon.matrixCaption') }}
          </caption>
          <thead>
            <tr>
              <th scope="col">
                {{ t('assetResearch.multiHorizon.colHorizon') }}
              </th>
              <th scope="col">
                {{ t('assetResearch.multiHorizon.colReliability') }}
              </th>
              <th scope="col">
                {{ t('assetResearch.multiHorizon.colProbabilities') }}
              </th>
              <th scope="col">
                {{ t('assetResearch.multiHorizon.colReturnCone') }}
              </th>
              <th scope="col">
                {{ t('assetResearch.multiHorizon.colValuationAux') }}
              </th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="row in forecasts"
              :key="row.horizon_code"
              :data-horizon="row.horizon_code"
              :data-tier="row.disclosure_tier"
            >
              <td class="horizon-cell">
                <strong class="horizon-code">{{ row.horizon_code }}</strong>
                <span
                  v-if="row.maturity_at"
                  class="horizon-sub"
                >{{ t('assetResearch.multiHorizon.maturityAtLabel', { date: shortIsoDate(row.maturity_at) }) }}</span>
              </td>
              <td>
                <CalibrationReliabilityBadge
                  :tier="row.disclosure_tier"
                  :n-eff="row.n_eff"
                  :maturity-reason="row.maturity_reason"
                  :effective-horizon-code="row.effective_horizon_code"
                  :maturity-at="row.maturity_at"
                  compact
                />
              </td>
              <td class="prob-cell">
                <template v-if="hasProbabilities(row)">
                  <div class="prob-values">
                    <span class="prob-up">{{ t('assetResearch.multiHorizon.upShort', { value: formatProb(row.up_probability) }) }}</span>
                    <span class="prob-flat">{{ t('assetResearch.multiHorizon.flatShort', { value: formatProb(row.flat_probability) }) }}</span>
                    <span class="prob-down">{{ t('assetResearch.multiHorizon.downShort', { value: formatProb(row.down_probability) }) }}</span>
                  </div>
                  <div
                    class="prob-bar"
                    aria-hidden="true"
                  >
                    <span
                      class="bar-up"
                      :style="{ width: pctWidth(row.up_probability) }"
                    />
                    <span
                      class="bar-flat"
                      :style="{ width: pctWidth(row.flat_probability) }"
                    />
                    <span
                      class="bar-down"
                      :style="{ width: pctWidth(row.down_probability) }"
                    />
                  </div>
                  <span class="prob-sub">
                    {{
                      t('assetResearch.multiHorizon.grossUpNote', {
                        gross: formatProb(row.gross_up_probability),
                        tau: formatRatioPercent(row.neutral_band_tau),
                      })
                    }}
                  </span>
                </template>
                <span
                  v-else-if="row.disclosure_tier === 'SCENARIO_CONE_ONLY'"
                  class="cone-only-note"
                >{{ t('assetResearch.multiHorizon.coneOnlyNoProb') }}</span>
                <span
                  v-else-if="row.disclosure_tier === 'REGION_RESTRICTED'"
                  class="muted-note"
                >{{ t('assetResearch.multiHorizon.regionRestrictedCell') }}</span>
                <span
                  v-else
                  class="muted-note"
                >{{ t('assetResearch.multiHorizon.insufficientDataCell') }}</span>
              </td>
              <td class="quantile-cell">
                <template v-if="hasQuantiles(row.return_quantiles)">
                  <span class="q-triplet">
                    {{ formatSignedPct(row.return_quantiles.p10) }} /
                    <strong>{{ formatSignedPct(row.return_quantiles.p50) }}</strong> /
                    {{ formatSignedPct(row.return_quantiles.p90) }}
                  </span>
                </template>
                <span
                  v-else
                  class="muted-note"
                >-</span>
              </td>
              <td class="valuation-cell">
                <template v-if="hasQuantiles(row.price_quantiles)">
                  <span class="q-triplet">
                    {{ formatPrice(row.price_quantiles.p10) }} /
                    <strong>{{ formatPrice(row.price_quantiles.p50) }}</strong> /
                    {{ formatPrice(row.price_quantiles.p90) }}
                    <small v-if="row.currency">{{ row.currency }}</small>
                  </span>
                </template>
                <span
                  v-if="primaryAuxiliarySummary(row)"
                  class="aux-inline"
                >{{ primaryAuxiliarySummary(row) }}</span>
                <span
                  v-if="!hasQuantiles(row.price_quantiles) && !primaryAuxiliarySummary(row)"
                  class="muted-note"
                >-</span>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </template>
  </section>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'

import type { PublicTermForecastItem } from '@/api/assetResearch'
import CalibrationReliabilityBadge from '@/components/asset-research/CalibrationReliabilityBadge.vue'

const props = withDefaults(
  defineProps<{
    forecasts: PublicTermForecastItem[]
    loading?: boolean
    error?: string
  }>(),
  {
    loading: false,
    error: '',
  },
)

const { t } = useI18n()

const headlineForecast = computed(() => props.forecasts[0] ?? null)

const isAllRegionRestricted = computed(
  () =>
    props.forecasts.length > 0 &&
    props.forecasts.every((item) => item.disclosure_tier === 'REGION_RESTRICTED'),
)

const hasCalendarUncovered = computed(() =>
  props.forecasts.some(
    (item) =>
      !item.maturity_at &&
      item.effective_horizon_code.startsWith('UNCOVERED_') &&
      item.disclosure_tier === 'SCENARIO_CONE_ONLY',
  ),
)

function hasProbabilities(row: PublicTermForecastItem): boolean {
  return (
    typeof row.up_probability === 'number' &&
    typeof row.flat_probability === 'number' &&
    typeof row.down_probability === 'number'
  )
}

function hasQuantiles(q: Record<string, number> | undefined): boolean {
  return Boolean(
    q &&
      typeof q.p10 === 'number' &&
      typeof q.p50 === 'number' &&
      typeof q.p90 === 'number',
  )
}

function formatProb(value: number | null | undefined): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '-'
  return `${(value * 100).toFixed(1)}%`
}

function pctWidth(value: number | null | undefined): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '0%'
  return `${Math.max(0, Math.min(100, value * 100)).toFixed(2)}%`
}

function formatRatioPercent(raw: string | number | null | undefined): string {
  const num = typeof raw === 'number' ? raw : Number(raw ?? NaN)
  if (!Number.isFinite(num)) return '-'
  return `${(num * 100).toFixed(2)}%`
}

function formatSignedPct(ratio: number | undefined): string {
  if (typeof ratio !== 'number' || !Number.isFinite(ratio)) return '-'
  const pct = ratio * 100
  return `${pct >= 0 ? '+' : ''}${pct.toFixed(2)}%`
}

function formatPrice(val: number | undefined): string {
  if (typeof val !== 'number' || !Number.isFinite(val)) return '-'
  if (Math.abs(val) >= 1000) return val.toFixed(2)
  if (Math.abs(val) >= 10) return val.toFixed(3)
  return val.toFixed(4)
}

function shortIsoDate(iso: string): string {
  return iso.slice(0, 10)
}

function localizedAuxLabel(metricCode: string): string {
  const slug = metricCode.replace(/\./g, '_')
  const key = `assetResearch.multiHorizon.metrics.${slug}`
  const translated = t(key)
  return translated !== key ? translated : metricCode
}

function primaryAuxiliarySummary(row: PublicTermForecastItem): string {
  const first = row.auxiliary_projections?.find(
    (aux) => typeof aux.quantiles?.p50 === 'number' || typeof aux.point_estimate === 'number',
  )
  if (!first) return ''
  const p50 = first.quantiles?.p50 ?? first.point_estimate
  if (typeof p50 !== 'number' || !Number.isFinite(p50)) return ''
  const label = localizedAuxLabel(first.metric_code)
  if (first.unit === 'bps') {
    return `${label}: ${p50 >= 0 ? '+' : ''}${p50.toFixed(1)} bps`
  }
  if (first.unit === 'ratio') {
    const pct = p50 * 100
    return `${label}: ${pct >= 0 ? '+' : ''}${pct.toFixed(2)}%`
  }
  return `${label}: ${p50.toFixed(3)} ${first.unit}`
}
</script>

<style scoped>
.multi-horizon-matrix-panel {
  display: grid;
  gap: 14px;
}

.basis-summary {
  margin: 4px 0 0;
  color: var(--el-text-color-secondary);
  font-size: 12px;
}

.matrix-table-wrap {
  overflow-x: auto;
}

.prob-matrix-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
}

.prob-matrix-table th,
.prob-matrix-table td {
  padding: 11px 10px;
  border-bottom: 1px solid var(--el-border-color-lighter);
  text-align: left;
  vertical-align: middle;
}

.prob-matrix-table th {
  color: var(--el-text-color-secondary);
  font-size: 12px;
  font-weight: 600;
  background: var(--el-fill-color-lighter);
}

.horizon-cell {
  white-space: nowrap;
}

.horizon-code {
  display: block;
  font-size: 14px;
}

.horizon-sub {
  display: block;
  margin-top: 2px;
  color: var(--el-text-color-secondary);
  font-size: 11px;
}

.prob-cell {
  min-width: 215px;
}

.prob-values {
  display: flex;
  justify-content: space-between;
  gap: 8px;
  font-size: 12px;
  font-weight: 600;
}

.prob-up { color: #059669; }
.prob-flat { color: #475569; }
.prob-down { color: #dc2626; }

.prob-bar {
  display: flex;
  height: 6px;
  margin: 5px 0 4px;
  border-radius: 999px;
  overflow: hidden;
  background: var(--el-fill-color);
}

.bar-up { background: #10b981; }
.bar-flat { background: #94a3b8; }
.bar-down { background: #ef4444; }

.prob-sub {
  display: block;
  color: var(--el-text-color-secondary);
  font-size: 11px;
}

.cone-only-note {
  display: inline-block;
  padding: 3px 8px;
  border-radius: 6px;
  background: rgba(99, 102, 241, 0.1);
  color: #3730a3;
  font-size: 12px;
  font-weight: 500;
}

.muted-note {
  color: var(--el-text-color-secondary);
  font-size: 12px;
}

.q-triplet {
  display: block;
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 12px;
  white-space: nowrap;
}

.aux-inline {
  display: block;
  margin-top: 3px;
  color: var(--el-text-color-secondary);
  font-size: 11px;
}

.sr-only {
  position: absolute;
  width: 1px;
  height: 1px;
  padding: 0;
  margin: -1px;
  overflow: hidden;
  clip: rect(0, 0, 0, 0);
  white-space: nowrap;
  border: 0;
}
</style>
