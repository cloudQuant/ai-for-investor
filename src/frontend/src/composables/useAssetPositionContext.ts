import { computed, ref } from 'vue'

import {
  assetResearchApi,
  type AssetPositionContextValue,
  type AssetResearchDecision,
  type PositionContextSnapshot,
} from '@/api/assetResearch'
import { createIdempotencyKey } from '@/views/investment/assetAnalysisCopy'

const DEFAULT_SNAPSHOT_TTL_MS = 24 * 60 * 60 * 1000

export interface PositionContextFormSlice {
  positionContext: AssetPositionContextValue
  positionQuantity: string
}

export function useAssetPositionContext(
  form: PositionContextFormSlice,
  t: (key: string, params?: Record<string, unknown>) => string,
) {
  const lastPositionSnapshot = ref<PositionContextSnapshot | null>(null)
  const lastDeclaredPositionContext = ref<AssetPositionContextValue>('UNKNOWN')

  const requiresPositionQuantity = computed(
    () => form.positionContext === 'LONG' || form.positionContext === 'SHORT',
  )

  function validatePositionQuantity(): string | null {
    if (!requiresPositionQuantity.value) {
      return null
    }
    const trimmed = String(form.positionQuantity ?? '').trim()
    if (!trimmed) {
      return t('assetResearch.page.positionQuantityRequired')
    }
    const parsed = Number(trimmed)
    if (!Number.isFinite(parsed) || parsed <= 0) {
      return t('assetResearch.page.positionQuantityRequired')
    }
    return null
  }

  async function preparePositionContextSnapshot(canonicalId: string): Promise<{
    positionContext: AssetPositionContextValue
    snapshotId?: string
    validationError?: string
  }> {
    if (form.positionContext === 'UNKNOWN') {
      lastPositionSnapshot.value = null
      lastDeclaredPositionContext.value = 'UNKNOWN'
      return { positionContext: 'UNKNOWN' }
    }

    const validationError = validatePositionQuantity()
    if (validationError) {
      return {
        positionContext: form.positionContext,
        validationError,
      }
    }

    const now = new Date()
    const asOfAt = now.toISOString()
    const expiresAt = new Date(now.getTime() + DEFAULT_SNAPSHOT_TTL_MS).toISOString()
    const quantityText = String(form.positionQuantity ?? '').trim()

    const snapshot = await assetResearchApi.createPositionContext(
      {
        canonical_id: canonicalId,
        position_context: form.positionContext,
        long_quantity: form.positionContext === 'LONG' ? quantityText : '0',
        short_quantity: form.positionContext === 'SHORT' ? quantityText : '0',
        as_of_at: asOfAt,
        expires_at: expiresAt,
      },
      createIdempotencyKey('asset-pos-ctx'),
    )
    lastPositionSnapshot.value = snapshot
    lastDeclaredPositionContext.value = form.positionContext
    return {
      positionContext: form.positionContext,
      snapshotId: snapshot.snapshot_id,
    }
  }

  function isPositionContextDowngraded(decision: AssetResearchDecision | null): boolean {
    if (!decision) {
      return false
    }
    if (decision.reason_codes.includes('COMMON.POSITION_CONTEXT_DOWNGRADED')) {
      return true
    }
    return (
      lastDeclaredPositionContext.value !== 'UNKNOWN'
      && decision.position_context === 'UNKNOWN'
    )
  }

  function resetPositionContextState() {
    lastPositionSnapshot.value = null
    lastDeclaredPositionContext.value = 'UNKNOWN'
  }

  return {
    lastPositionSnapshot,
    lastDeclaredPositionContext,
    requiresPositionQuantity,
    validatePositionQuantity,
    preparePositionContextSnapshot,
    isPositionContextDowngraded,
    resetPositionContextState,
  }
}
