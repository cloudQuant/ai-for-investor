import { getCurrentInstance, inject, provide, type InjectionKey } from 'vue'
import type {
  TradingToolbarCapabilities,
  WorkspaceI18nContext,
  WorkspaceI18nProvider,
} from './types'

const WORKSPACE_I18N_KEY: InjectionKey<WorkspaceI18nProvider> = Symbol('bt-workspace-i18n')

let fallbackProvider: WorkspaceI18nProvider | null = null

export function provideWorkspaceI18n(provider: WorkspaceI18nProvider): void {
  fallbackProvider = provider
  if (getCurrentInstance()) {
    provide(WORKSPACE_I18N_KEY, provider)
  }
}

export function useWorkspaceI18n(): WorkspaceI18nContext {
  const injected = getCurrentInstance() ? inject(WORKSPACE_I18N_KEY, null) : null
  const active = injected ?? fallbackProvider
  return {
    locale: () => active?.locale?.() ?? 'en-US',
    t: (key: string, fallback = key, params?: Record<string, unknown>) => {
      const resolved = active?.t(key, params)
      return resolved !== undefined && resolved !== '' ? resolved : fallback
    },
  }
}

export function toPickerDate(value: unknown, fallback: Date): Date {
  if (value instanceof Date && !Number.isNaN(value.getTime())) {
    return value
  }
  if (typeof value === 'string' && value.trim()) {
    const parsed = new Date(value)
    if (!Number.isNaN(parsed.getTime())) {
      return parsed
    }
  }
  return fallback
}

export const TRADING_FULL_CAPABILITIES: TradingToolbarCapabilities = {
  autoTrading: true,
  locks: true,
  startStop: true,
  unitCrud: true,
  importExport: true,
  unitConfig: true,
  positions: true,
  chart: true,
  report: true,
  dailyStats: true,
  groupLink: true,
}

export const RESEARCH_CAPABILITIES: TradingToolbarCapabilities = {
  autoTrading: false,
  locks: false,
  startStop: true,
  unitCrud: true,
  importExport: true,
  unitConfig: true,
  positions: false,
  chart: true,
  report: true,
  dailyStats: false,
  groupLink: false,
}
