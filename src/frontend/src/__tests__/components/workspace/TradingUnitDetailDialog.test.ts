import { ref } from 'vue'
import { describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import zhCN from '@/i18n/locales/zh-CN'
import enUS from '@/i18n/locales/en-US'
import type { StrategyUnit } from '@/types/workspace'

const activeLocale = ref<'zh-CN' | 'en-US'>('en-US')

function lookupKey(messages: Record<string, unknown>, key: string): string {
  const parts = key.split('.')
  let cur: unknown = messages
  for (const part of parts) {
    if (cur && typeof cur === 'object' && part in (cur as Record<string, unknown>)) {
      cur = (cur as Record<string, unknown>)[part]
    } else {
      return key
    }
  }
  return typeof cur === 'string' ? cur : key
}

vi.mock('vue-i18n', () => ({
  useI18n: () => ({
    locale: activeLocale,
    t: (key: string) => lookupKey(
      (activeLocale.value === 'en-US' ? enUS : zhCN) as unknown as Record<string, unknown>,
      key,
    ),
  }),
}))

vi.mock('@/composables/useWorkspaceUiBridge', () => ({
  useWorkspaceUiBridge: () => undefined,
}))

vi.mock('@bt-api/workspace-ui/trading', () => ({
  TradingUnitDetailDialog: {
    name: 'SharedTradingUnitDetailDialog',
    props: ['modelValue', 'snapshot', 'snapshotLabels', 'formatTradeTime'],
    template: `
      <div class="shared-dialog-stub">
        <span class="long-short-label">{{ snapshotLabels.longShort }}</span>
        <span class="formatted-time">{{ formatTradeTime('2026-05-01 14:30:00') }}</span>
      </div>
    `,
  },
}))

import TradingUnitDetailDialog from '@/components/workspace/TradingUnitDetailDialog.vue'

function makeUnit(): StrategyUnit {
  return {
    id: 'u-1',
    workspace_id: 'ws-1',
    group_name: 'G1',
    strategy_id: 's-1',
    strategy_name: 'Trend',
    symbol: 'IF2612',
    symbol_name: 'CSI300',
    timeframe: '15m',
    timeframe_n: 1,
    category: 'futures',
    sort_order: 0,
    data_config: {},
    unit_settings: {},
    params: {},
    optimization_config: {},
    trading_mode: 'paper',
    gateway_config: {},
    lock_trading: false,
    lock_running: false,
    trading_instance_id: 'inst-1',
    trading_snapshot: {
      instance_id: 'inst-1',
      instance_status: 'running',
      mode: 'paper',
      error: null,
      started_at: '2026-05-01T00:00:00Z',
      stopped_at: null,
      gateway_summary: 'CTP',
      long_position: 2,
      short_position: 5,
      today_pnl: 120,
      position_pnl: 80,
      latest_price: 4100,
      change_pct: 0.5,
      long_market_value: 8200,
      short_market_value: 20500,
      leverage: 1.5,
      cumulative_pnl: 350,
      max_drawdown_rate: 1.2,
      trading_day: '2026-05-01',
      updated_at: '2026-05-01T01:00:00Z',
      detail_route: null,
      positions: [],
      trades: [],
    },
    run_status: 'running',
    run_count: 1,
    last_run_time: 1.2,
    last_task_id: null,
    last_optimization_task_id: null,
    bar_count: 100,
    metrics_snapshot: {},
    created_at: '2026-05-01T00:00:00Z',
    updated_at: '2026-05-01T01:00:00Z',
  }
}

describe('TradingUnitDetailDialog i18n & locale formatting (REV208-13)', () => {
  it('renders Long / Short instead of Long / Flat in English and respects active locale', async () => {
    activeLocale.value = 'en-US'
    const wrapper = mount(TradingUnitDetailDialog, {
      props: {
        visible: true,
        detailUnit: makeUnit(),
      },
    })

    expect(wrapper.find('.long-short-label').text()).toBe('Long / Short')
    expect(wrapper.find('.long-short-label').text()).not.toContain('Flat')
    expect(wrapper.find('.formatted-time').text()).not.toBe('-')

    activeLocale.value = 'zh-CN'
    await wrapper.vm.$nextTick()
    expect(wrapper.find('.long-short-label').text()).toBe('多仓 / 空头')
  })
})
