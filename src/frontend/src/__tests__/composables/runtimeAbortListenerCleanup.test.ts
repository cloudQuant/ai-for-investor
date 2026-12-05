import { ref } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const backtestMocks = vi.hoisted(() => ({
  getStatus: vi.fn(),
  cancel: vi.fn(),
}))

const strategyMocks = vi.hoisted(() => ({
  getOverfittingTask: vi.fn(),
}))

vi.mock('element-plus', () => ({
  ElMessage: {
    success: vi.fn(),
    error: vi.fn(),
    warning: vi.fn(),
  },
}))

vi.mock('@/api/backtest', () => ({
  backtestApi: backtestMocks,
}))

vi.mock('@/api/strategy', () => ({
  strategyApi: strategyMocks,
}))

vi.mock('@/utils/session', () => ({
  getAccessToken: () => '',
}))

import { useBacktestRuntime } from '@/composables/useBacktestRuntime'
import { useOverfittingRuntime } from '@/composables/useOverfittingRuntime'
import type { BacktestResult } from '@/types'
import type { StrategyOverfittingTaskResult } from '@/api/strategy'

describe('Runtime polling AbortSignal listener cleanup (REV208-15)', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    vi.clearAllMocks()
  })

  afterEach(() => {
    vi.restoreAllMocks()
    vi.useRealTimers()
  })

  it('detaches abort listener after each completed sleep in useBacktestRuntime', async () => {
    const addSpy = vi.spyOn(AbortSignal.prototype, 'addEventListener')
    const removeSpy = vi.spyOn(AbortSignal.prototype, 'removeEventListener')

    class FailingWebSocket {
      static readonly OPEN = 1
      readyState = 0
      onclose: ((event: CloseEvent) => void) | null = null
      onerror: (() => void) | null = null
      onmessage: ((event: MessageEvent) => void) | null = null
      send = vi.fn()
      close = vi.fn()

      constructor() {
        queueMicrotask(() => {
          this.onerror?.()
        })
      }
    }
    vi.stubGlobal('WebSocket', FailingWebSocket)

    let calls = 0
    backtestMocks.getStatus.mockImplementation(async () => {
      calls += 1
      return { status: calls >= 3 ? 'completed' : 'running' }
    })

    const currentResult = ref<BacktestResult | null>(null)
    const runtime = useBacktestRuntime({
      currentResult,
      fetchResult: vi.fn().mockResolvedValue({ task_id: 'bt-1' } as BacktestResult),
      refreshResults: vi.fn().mockResolvedValue(undefined),
    })

    runtime.startRuntime('bt-1')
    await vi.runAllTimersAsync()

    expect(calls).toBe(3)
    expect(addSpy).toHaveBeenCalledTimes(2)
    expect(removeSpy).toHaveBeenCalledTimes(2)
    runtime.disposeRuntime()
  })

  it('detaches abort listener after each completed sleep in useOverfittingRuntime', async () => {
    const addSpy = vi.spyOn(AbortSignal.prototype, 'addEventListener')
    const removeSpy = vi.spyOn(AbortSignal.prototype, 'removeEventListener')

    let calls = 0
    strategyMocks.getOverfittingTask.mockImplementation(async () => {
      calls += 1
      return {
        task_id: 'of-1',
        backtest_id: 'bt-1',
        status: calls >= 3 ? 'completed' : 'running',
        overall_level: 'low',
        robustness_score: 90,
        summary: 'ok',
        methods: [],
      } as StrategyOverfittingTaskResult
    })

    const currentResult = ref<StrategyOverfittingTaskResult | null>(null)
    const runtime = useOverfittingRuntime({ currentResult })

    runtime.startRuntime('of-1')
    await vi.runAllTimersAsync()

    expect(calls).toBe(3)
    expect(addSpy).toHaveBeenCalledTimes(2)
    expect(removeSpy).toHaveBeenCalledTimes(2)
    runtime.disposeRuntime()
  })
})
