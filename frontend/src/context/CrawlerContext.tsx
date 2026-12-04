import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from 'react'
import { ApiError, fetchCrawlerStatus, triggerCrawlerRun } from '../api/client'
import type {
  CrawlCounters,
  CrawlMonitorSnapshot,
  CrawlRun,
  MonitorLogEntry,
  WorkerSlotStatus,
} from '../types/api'

export type SseConnectionState = 'connecting' | 'open' | 'reconnecting'

export interface TriggerFeedback {
  type: 'success' | 'info' | 'warning' | 'error'
  text: string
}

interface CrawlerContextValue {
  snapshot: CrawlMonitorSnapshot | null
  connectionState: SseConnectionState
  recentRuns: CrawlRun[]
  nextScheduledRunAt: string | null
  cooldownSeconds: number
  isTriggering: boolean
  triggerFeedback: TriggerFeedback | null
  statusLoading: boolean
  refreshStatus: () => Promise<void>
  runCrawlerNow: () => Promise<void>
  clearFeedback: () => void
}

const CrawlerContext = createContext<CrawlerContextValue | null>(null)

const MAX_CLIENT_LOGS = 100

function sortWorkers(workers: WorkerSlotStatus[]): WorkerSlotStatus[] {
  return [...workers].sort((a, b) => a.slot.localeCompare(b.slot, undefined, { numeric: true }))
}

export function CrawlerProvider({ children }: { children: ReactNode }) {
  const [snapshot, setSnapshot] = useState<CrawlMonitorSnapshot | null>(null)
  const [connectionState, setConnectionState] = useState<SseConnectionState>('connecting')
  const [recentRuns, setRecentRuns] = useState<CrawlRun[]>([])
  const [nextScheduledRunAt, setNextScheduledRunAt] = useState<string | null>(null)
  const [cooldownSeconds, setCooldownSeconds] = useState<number>(0)
  const [isTriggering, setIsTriggering] = useState<boolean>(false)
  const [triggerFeedback, setTriggerFeedback] = useState<TriggerFeedback | null>(null)
  const [statusLoading, setStatusLoading] = useState<boolean>(true)
  const mountedRef = useRef(true)

  const refreshStatus = useCallback(async () => {
    try {
      const data = await fetchCrawlerStatus()
      if (!mountedRef.current) return
      setSnapshot((prev) => prev ?? data.monitor)
      setRecentRuns(data.recent_runs)
      setNextScheduledRunAt(data.next_scheduled_run_at)
      setCooldownSeconds(data.cooldown.active ? data.cooldown.retry_after_seconds : 0)
    } catch {
      // SSE or manual retry will recover; avoid noisy crashes on transient errors
    } finally {
      if (mountedRef.current) {
        setStatusLoading(false)
      }
    }
  }, [])

  // Initial status fetch
  useEffect(() => {
    mountedRef.current = true
    void refreshStatus()
    return () => {
      mountedRef.current = false
    }
  }, [refreshStatus])

  // Live 1s countdown for 429 cooldown
  useEffect(() => {
    if (cooldownSeconds <= 0) return
    const timer = window.setInterval(() => {
      setCooldownSeconds((prev) => (prev > 1 ? prev - 1 : 0))
    }, 1000)
    return () => window.clearInterval(timer)
  }, [cooldownSeconds > 0])

  // Single shared EventSource connection at app level
  useEffect(() => {
    setConnectionState('connecting')
    const es = new EventSource('/api/crawler/events')

    es.onopen = () => {
      setConnectionState('open')
    }

    es.onerror = () => {
      setConnectionState('reconnecting')
    }

    const handleSnapshot = (event: MessageEvent<string>) => {
      setConnectionState('open')
      const parsed = JSON.parse(event.data) as CrawlMonitorSnapshot
      setSnapshot({
        ...parsed,
        workers: sortWorkers(parsed.workers ?? []),
        logs: parsed.logs ?? [],
      })
    }

    const handleRunStarted = (event: MessageEvent<string>) => {
      setConnectionState('open')
      const parsed = JSON.parse(event.data) as CrawlMonitorSnapshot
      setSnapshot({
        ...parsed,
        workers: sortWorkers(parsed.workers ?? []),
        logs: parsed.logs ?? [],
      })
      void refreshStatus()
    }

    const handleRunFinished = (event: MessageEvent<string>) => {
      setConnectionState('open')
      const parsed = JSON.parse(event.data) as CrawlMonitorSnapshot
      setSnapshot({
        ...parsed,
        workers: sortWorkers(parsed.workers ?? []),
        logs: parsed.logs ?? [],
      })
      void refreshStatus()
    }

    const handleWorkerUpdated = (event: MessageEvent<string>) => {
      setConnectionState('open')
      const worker = JSON.parse(event.data) as WorkerSlotStatus
      setSnapshot((prev) => {
        if (!prev) return prev
        const existingIdx = prev.workers.findIndex((w) => w.slot === worker.slot)
        const nextWorkers =
          existingIdx >= 0
            ? prev.workers.map((w, i) => (i === existingIdx ? worker : w))
            : [...prev.workers, worker]
        return {
          ...prev,
          workers: sortWorkers(nextWorkers),
        }
      })
    }

    const handleCountersUpdated = (event: MessageEvent<string>) => {
      const payload = JSON.parse(event.data) as {
        mode?: string | null
        current_page?: number
        counters: CrawlCounters
      }
      setSnapshot((prev) => {
        if (!prev) return prev
        return {
          ...prev,
          mode: payload.mode !== undefined ? payload.mode : prev.mode,
          current_page:
            payload.current_page !== undefined ? payload.current_page : prev.current_page,
          counters: payload.counters,
        }
      })
    }

    const handleLog = (event: MessageEvent<string>) => {
      const entry = JSON.parse(event.data) as MonitorLogEntry
      setSnapshot((prev) => {
        if (!prev) return prev
        if (prev.logs.some((item) => item.id === entry.id)) {
          return prev
        }
        const nextLogs = [...prev.logs, entry].slice(-MAX_CLIENT_LOGS)
        return {
          ...prev,
          logs: nextLogs,
        }
      })
    }

    es.addEventListener('snapshot', handleSnapshot as EventListener)
    es.addEventListener('run_started', handleRunStarted as EventListener)
    es.addEventListener('run_finished', handleRunFinished as EventListener)
    es.addEventListener('worker_updated', handleWorkerUpdated as EventListener)
    es.addEventListener('counters_updated', handleCountersUpdated as EventListener)
    es.addEventListener('log', handleLog as EventListener)

    return () => {
      es.close()
    }
  }, [refreshStatus])

  const runCrawlerNow = useCallback(async () => {
    setIsTriggering(true)
    setTriggerFeedback(null)
    try {
      const res = await triggerCrawlerRun()
      setTriggerFeedback({
        type: 'success',
        text: `${res.message} (лимит: ${res.limit} игр)`,
      })
      await refreshStatus()
    } catch (err) {
      if (err instanceof ApiError) {
        if (err.status === 409) {
          setTriggerFeedback({
            type: 'info',
            text: err.message || 'Краулер уже выполняется.',
          })
          await refreshStatus()
        } else if (err.status === 429) {
          const retry = err.retryAfterSeconds ?? 90
          setCooldownSeconds(retry)
          setTriggerFeedback({
            type: 'warning',
            text: `Слишком частый запуск. Повтор доступен через ${retry} с.`,
          })
        } else {
          setTriggerFeedback({
            type: 'error',
            text: err.message || 'Не удалось запустить краулер.',
          })
        }
      } else {
        setTriggerFeedback({
          type: 'error',
          text: 'Ошибка сети при запуске краулера.',
        })
      }
    } finally {
      setIsTriggering(false)
    }
  }, [refreshStatus])

  const clearFeedback = useCallback(() => {
    setTriggerFeedback(null)
  }, [])

  const value = useMemo<CrawlerContextValue>(
    () => ({
      snapshot,
      connectionState,
      recentRuns,
      nextScheduledRunAt,
      cooldownSeconds,
      isTriggering,
      triggerFeedback,
      statusLoading,
      refreshStatus,
      runCrawlerNow,
      clearFeedback,
    }),
    [
      snapshot,
      connectionState,
      recentRuns,
      nextScheduledRunAt,
      cooldownSeconds,
      isTriggering,
      triggerFeedback,
      statusLoading,
      refreshStatus,
      runCrawlerNow,
      clearFeedback,
    ],
  )

  return <CrawlerContext.Provider value={value}>{children}</CrawlerContext.Provider>
}

export function useCrawler(): CrawlerContextValue {
  const ctx = useContext(CrawlerContext)
  if (!ctx) {
    throw new Error('useCrawler must be used within CrawlerProvider')
  }
  return ctx
}
