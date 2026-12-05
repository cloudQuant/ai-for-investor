import { ref, type Ref } from 'vue'

import { strategyApi, type StrategyOverfittingTaskResult } from '@/api/strategy'
import { getAccessToken } from '@/utils/session'
import i18n from '@/i18n'

function tt(key: string): string {
  return i18n.global.t(key)
}

const WS_TOKEN_PROTOCOL = 'access-token'
const POLL_BASE_DELAY_MS = 1000
const POLL_MAX_DELAY_MS = 5000
const POLL_MAX_ATTEMPTS = 60

interface UseOverfittingRuntimeOptions {
  currentResult: Ref<StrategyOverfittingTaskResult | null>
}

interface OverfittingRuntimeEvent {
  type: string
  task_id?: string
  progress?: number
  message?: string
  error?: string
  result?: StrategyOverfittingTaskResult | null
}

export function useOverfittingRuntime(options: UseOverfittingRuntimeOptions) {
  const loading = ref(false)
  const currentTaskId = ref('')
  const progressInfo = ref({ progress: 0, message: '' })

  let ws: WebSocket | null = null
  let heartbeatTimer: ReturnType<typeof setInterval> | null = null
  let pollingStarted = false
  let pollAbortController: AbortController | null = null
  let runtimeGeneration = 0
  let activeTaskId = ''

  function isCurrent(taskId: string, generation: number): boolean {
    return activeTaskId === taskId && runtimeGeneration === generation
  }

  function createWebSocketProtocols(): string[] {
    const token = getAccessToken()
    if (!token) {
      return []
    }
    return [WS_TOKEN_PROTOCOL, token]
  }

  function getPollingDelayMs(attempt: number): number {
    return Math.min(POLL_BASE_DELAY_MS * 2 ** attempt, POLL_MAX_DELAY_MS)
  }

  function sleep(ms: number, signal?: AbortSignal): Promise<void> {
    return new Promise((resolve, reject) => {
      if (signal?.aborted) {
        reject(signal.reason)
        return
      }
      const onAbort = () => {
        clearTimeout(timer)
        reject(signal?.reason)
      }
      const timer = window.setTimeout(() => {
        signal?.removeEventListener('abort', onAbort)
        resolve()
      }, ms)
      signal?.addEventListener('abort', onAbort, { once: true })
    })
  }

  function parseRuntimeEvent(payload: string): OverfittingRuntimeEvent | null {
    try {
      const parsed = JSON.parse(payload) as unknown
      if (!parsed || typeof parsed !== 'object' || !('type' in parsed)) {
        return null
      }
      return parsed as OverfittingRuntimeEvent
    } catch {
      return null
    }
  }

  function closeWebSocket() {
    if (pollAbortController) {
      pollAbortController.abort()
      pollAbortController = null
    }
    if (heartbeatTimer) {
      clearInterval(heartbeatTimer)
      heartbeatTimer = null
    }
    if (ws) {
      ws.onclose = null
      ws.onerror = null
      ws.onmessage = null
      ws.close()
      ws = null
    }
  }

  function finishWithResult(result: StrategyOverfittingTaskResult, taskId: string, generation: number) {
    if (!isCurrent(taskId, generation) || result.task_id !== taskId) return
    options.currentResult.value = result
    loading.value = false
    currentTaskId.value = ''
    activeTaskId = ''
    closeWebSocket()
  }

  function finishAsFailed(message: string, generation: number) {
    if (!isCurrent(activeTaskId, generation)) return
    progressInfo.value = {
      progress: progressInfo.value.progress,
      message,
    }
    loading.value = false
    currentTaskId.value = ''
    activeTaskId = ''
    closeWebSocket()
  }

  function startPollingFallback(taskId: string, generation = runtimeGeneration): void {
    if (pollingStarted || !loading.value || !isCurrent(taskId, generation)) {
      return
    }
    pollingStarted = true
    void pollResult(taskId, generation)
  }

  function connectWebSocket(taskId: string): boolean {
    closeWebSocket()
    const generation = ++runtimeGeneration
    activeTaskId = taskId
    if (typeof window === 'undefined' || typeof window.WebSocket === 'undefined') {
      return false
    }
    const protocols = createWebSocketProtocols()
    if (protocols.length === 0) {
      return false
    }
    const wsProtocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
    const wsUrl = `${wsProtocol}//${window.location.host}/ws/overfitting/${taskId}`
    pollingStarted = false
    const currentWs = new WebSocket(wsUrl, protocols)
    ws = currentWs

    heartbeatTimer = setInterval(() => {
      if (ws === currentWs && currentWs.readyState === WebSocket.OPEN) {
        currentWs.send('ping')
      }
    }, 30000)

    currentWs.onmessage = async (event) => {
      if (ws !== currentWs || !isCurrent(taskId, generation)) return
      try {
        const data = parseRuntimeEvent(event.data)
        if (data?.task_id && data.task_id !== taskId) return
        if (!data || data.type === 'pong' || data.type === 'connected') {
          return
        }
        if (data.type === 'task_created') {
          progressInfo.value = {
            progress: 0,
            message: typeof data.message === 'string' ? data.message : tt('overfittingRt.msgTaskSubmitted'),
          }
          return
        }
        if (data.type === 'progress') {
          progressInfo.value = {
            progress: typeof data.progress === 'number' ? data.progress : progressInfo.value.progress,
            message: typeof data.message === 'string' ? data.message : tt('overfittingRt.msgRunning'),
          }
          return
        }
        if (data.type === 'completed') {
          progressInfo.value = {
            progress: typeof data.progress === 'number' ? data.progress : 100,
            message: typeof data.message === 'string' ? data.message : tt('overfittingRt.msgCompleted'),
          }
          if (data.result) {
            finishWithResult(data.result, taskId, generation)
            return
          }
          const result = await strategyApi.getOverfittingTask(taskId)
          finishWithResult(result, taskId, generation)
          return
        }
        if (data.type === 'failed') {
          finishAsFailed(
            typeof data.error === 'string' ? data.error : (data.message || tt('overfittingRt.msgFailed')),
            generation,
          )
        }
      } catch (error) {
        finishAsFailed(
          error instanceof Error && error.message
            ? error.message
            : tt('overfittingRt.msgFailed'),
          generation,
        )
      }
    }

    currentWs.onerror = () => {
      if (ws !== currentWs || !isCurrent(taskId, generation)) return
      closeWebSocket()
      startPollingFallback(taskId, generation)
    }

    currentWs.onclose = (event) => {
      if (ws !== currentWs || !isCurrent(taskId, generation)) return
      if (!loading.value || event.code === 1000) {
        if (heartbeatTimer) {
          clearInterval(heartbeatTimer)
          heartbeatTimer = null
        }
        return
      }
      closeWebSocket()
      startPollingFallback(taskId, generation)
    }

    return true
  }

  async function pollResult(taskId: string, generation = runtimeGeneration) {
    pollAbortController = new AbortController()
    const { signal } = pollAbortController
    let attempts = 0

    while (attempts < POLL_MAX_ATTEMPTS && loading.value && !signal.aborted && isCurrent(taskId, generation)) {
      try {
        const result = await strategyApi.getOverfittingTask(taskId, { signal })
        if (!isCurrent(taskId, generation)) return
        if (result.status === 'completed') {
          finishWithResult(result, taskId, generation)
          return
        }
        if (result.status === 'failed' || result.status === 'cancelled') {
          finishAsFailed(result.error_message || result.summary || tt('overfittingRt.msgFailed'), generation)
          return
        }
        options.currentResult.value = result
        progressInfo.value = {
          progress: Math.min(progressInfo.value.progress + 5, 95),
          message: result.summary || tt('overfittingRt.msgFetchingProgress'),
        }
      } catch {
        if (signal.aborted || !isCurrent(taskId, generation)) {
          return
        }
      }

      try {
        await sleep(getPollingDelayMs(attempts), signal)
      } catch {
        return
      }
      attempts++
    }

    if (loading.value && !signal.aborted && isCurrent(taskId, generation)) {
      finishAsFailed(tt('overfittingRt.msgTimeout'), generation)
    }
  }

  function startRuntime(taskId: string) {
    loading.value = true
    currentTaskId.value = taskId
    progressInfo.value = { progress: 0, message: tt('overfittingRt.msgTaskSubmitted') }
    const connected = connectWebSocket(taskId)
    if (!connected) {
      startPollingFallback(taskId)
    }
  }

  function stopRuntime() {
    runtimeGeneration++
    activeTaskId = ''
    loading.value = false
    currentTaskId.value = ''
    closeWebSocket()
  }

  function disposeRuntime() {
    runtimeGeneration++
    activeTaskId = ''
    closeWebSocket()
  }

  return {
    loading,
    currentTaskId,
    progressInfo,
    startRuntime,
    stopRuntime,
    disposeRuntime,
  }
}
