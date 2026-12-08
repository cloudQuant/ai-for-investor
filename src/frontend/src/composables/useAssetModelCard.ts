import { computed, ref } from 'vue'

import { assetResearchApi, type AssetModelCard } from '@/api/assetResearch'
import { errorToText } from '@/views/investment/assetAnalysisCopy'

export function useAssetModelCard(
  getActivePredictionId: () => string | null | undefined,
  t: (key: string, params?: Record<string, unknown>) => string,
) {
  const modelCards = ref<AssetModelCard[]>([])
  const modelCardLoading = ref(false)
  const modelCardError = ref('')
  let generation = 0

  const primaryModelCard = computed<AssetModelCard | null>(() => modelCards.value[0] ?? null)

  async function loadPredictionModelCards(predictionId: string) {
    const requestGeneration = ++generation
    modelCardLoading.value = true
    modelCardError.value = ''
    modelCards.value = []
    try {
      const cards = await assetResearchApi.getPredictionModelCards(predictionId)
      if (requestGeneration !== generation || getActivePredictionId() !== predictionId) {
        return
      }
      modelCards.value = Array.isArray(cards) ? cards : []
    } catch (error) {
      if (requestGeneration === generation && getActivePredictionId() === predictionId) {
        modelCardError.value = t('assetResearch.page.modelCardLoadFailed', {
          reason: errorToText(error),
        })
      }
    } finally {
      if (requestGeneration === generation) {
        modelCardLoading.value = false
      }
    }
  }

  function resetModelCards() {
    generation += 1
    modelCards.value = []
    modelCardLoading.value = false
    modelCardError.value = ''
  }

  return {
    modelCards,
    primaryModelCard,
    modelCardLoading,
    modelCardError,
    loadPredictionModelCards,
    resetModelCards,
  }
}
