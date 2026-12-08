import { computed, ref, watch } from 'vue'

import {
  assetResearchApi,
  type AssetForecastHorizonCode,
  type AssetReferenceSeriesResponse,
  type AssetResearchResult,
  type PublicTermForecastItem,
} from '@/api/assetResearch'

export const STANDARD_FORECAST_HORIZONS: readonly AssetForecastHorizonCode[] = [
  '1d',
  '7d',
  '30d',
  '90d',
  '180d',
  '365d',
] as const

const HORIZON_RANK: Record<string, number> = {
  '1d': 0,
  '7d': 1,
  '30d': 2,
  '90d': 3,
  '180d': 4,
  '365d': 5,
}

export interface AuxiliaryAxisOption {
  axisKey: `aux:${string}`
  metricCode: string
  unit: string
}

export function useAssetTermForecasts(
  getResult: () => AssetResearchResult | null,
  translate: (key: string, params?: Record<string, unknown>) => string,
) {
  const termForecasts = ref<PublicTermForecastItem[]>([])
  const referenceSeries = ref<AssetReferenceSeriesResponse | null>(null)
  const termForecastsLoading = ref(false)
  const termForecastsError = ref('')
  const activeAxisMode = ref<string>('price')
  let loadGeneration = 0

  const orderedTermForecasts = computed<PublicTermForecastItem[]>(() =>
    [...termForecasts.value].sort(
      (left, right) =>
        (HORIZON_RANK[left.horizon_code] ?? 99) - (HORIZON_RANK[right.horizon_code] ?? 99),
    ),
  )

  const availableAuxiliaryMetrics = computed<AuxiliaryAxisOption[]>(() => {
    const seen = new Map<string, AuxiliaryAxisOption>()
    for (const item of orderedTermForecasts.value) {
      for (const aux of item.auxiliary_projections ?? []) {
        if (!aux.metric_code || seen.has(aux.metric_code)) continue
        if (Object.keys(aux.quantiles ?? {}).length === 0) continue
        seen.set(aux.metric_code, {
          axisKey: `aux:${aux.metric_code}`,
          metricCode: aux.metric_code,
          unit: aux.unit,
        })
      }
    }
    return [...seen.values()]
  })

  const hasPriceQuantiles = computed(() =>
    orderedTermForecasts.value.some((item) => Object.keys(item.price_quantiles ?? {}).length > 0),
  )

  const hasReturnQuantiles = computed(() =>
    orderedTermForecasts.value.some((item) => Object.keys(item.return_quantiles ?? {}).length > 0),
  )

  const showMultiHorizonWorkspace = computed(
    () =>
      Boolean(getResult()?.prediction_id) &&
      (orderedTermForecasts.value.length > 0 ||
        termForecastsLoading.value ||
        Boolean(termForecastsError.value)),
  )

  function ensureValidAxisMode() {
    if (activeAxisMode.value.startsWith('aux:')) {
      const valid = availableAuxiliaryMetrics.value.some(
        (opt) => opt.axisKey === activeAxisMode.value,
      )
      if (!valid) {
        activeAxisMode.value = hasPriceQuantiles.value ? 'price' : 'return'
      }
      return
    }
    if (activeAxisMode.value === 'price' && !hasPriceQuantiles.value && hasReturnQuantiles.value) {
      activeAxisMode.value = 'return'
    }
  }

  function resetTermForecasts() {
    loadGeneration += 1
    termForecasts.value = []
    referenceSeries.value = null
    termForecastsLoading.value = false
    termForecastsError.value = ''
    activeAxisMode.value = 'price'
  }

  async function loadForPrediction(predictionId: string, seeded: PublicTermForecastItem[]) {
    const generation = ++loadGeneration
    termForecastsError.value = ''
    referenceSeries.value = null
    termForecasts.value = Array.isArray(seeded) ? [...seeded] : []

    const canFetchForecasts =
      termForecasts.value.length === 0 &&
      typeof assetResearchApi.getPredictionTermForecasts === 'function'
    const canFetchSeries = typeof assetResearchApi.getPredictionReferenceSeries === 'function'

    if (!canFetchForecasts && !canFetchSeries) {
      ensureValidAxisMode()
      return
    }

    termForecastsLoading.value = true
    try {
      const [forecastOutcome, seriesOutcome] = await Promise.allSettled([
        canFetchForecasts
          ? assetResearchApi.getPredictionTermForecasts(predictionId)
          : Promise.resolve(termForecasts.value),
        canFetchSeries
          ? assetResearchApi.getPredictionReferenceSeries(predictionId, { limit: 180 })
          : Promise.resolve(null),
      ])
      if (generation !== loadGeneration) return

      if (forecastOutcome.status === 'fulfilled') {
        if (Array.isArray(forecastOutcome.value)) {
          termForecasts.value = forecastOutcome.value
        }
      } else if (termForecasts.value.length === 0) {
        const reason =
          forecastOutcome.reason instanceof Error
            ? forecastOutcome.reason.message
            : String(forecastOutcome.reason ?? '')
        termForecastsError.value = translate('assetResearch.multiHorizon.loadFailed', {
          reason: reason || translate('common.failed'),
        })
      }

      if (seriesOutcome.status === 'fulfilled' && seriesOutcome.value) {
        referenceSeries.value = seriesOutcome.value
      }
      ensureValidAxisMode()
    } finally {
      if (generation === loadGeneration) {
        termForecastsLoading.value = false
      }
    }
  }

  watch(
    () => ({
      predictionId: getResult()?.prediction_id ?? null,
      seeded: getResult()?.term_forecasts ?? [],
    }),
    ({ predictionId, seeded }) => {
      if (!predictionId) {
        resetTermForecasts()
        return
      }
      void loadForPrediction(predictionId, seeded)
    },
    { immediate: true },
  )

  return {
    orderedTermForecasts,
    referenceSeries,
    termForecastsLoading,
    termForecastsError,
    activeAxisMode,
    availableAuxiliaryMetrics,
    hasPriceQuantiles,
    hasReturnQuantiles,
    showMultiHorizonWorkspace,
    resetTermForecasts,
  }
}
