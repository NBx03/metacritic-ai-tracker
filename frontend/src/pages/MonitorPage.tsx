import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  Cpu,
  Database,
  Play,
  RefreshCw,
  Terminal,
  XCircle,
} from 'lucide-react'
import { useEffect, useRef } from 'react'
import { useCrawler } from '../context/CrawlerContext'
import { formatDateTime, formatDuration, formatTimeOnly } from '../utils/format'

const RUN_STATUS_BADGE: Record<string, string> = {
  running: 'bg-indigo-50 text-indigo-700 border-indigo-200',
  completed: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  failed: 'bg-rose-50 text-rose-700 border-rose-200',
}

const LOG_LEVEL_CLASS: Record<string, string> = {
  info: 'text-slate-300',
  warning: 'text-amber-300',
  error: 'text-rose-400',
}

export function MonitorPage() {
  const {
    snapshot,
    connectionState,
    recentRuns,
    nextScheduledRunAt,
    cooldownSeconds,
    isTriggering,
    triggerFeedback,
    refreshStatus,
    runCrawlerNow,
    clearFeedback,
  } = useCrawler()

  const logEndRef = useRef<HTMLDivElement | null>(null)
  const logs = snapshot?.logs ?? []

  useEffect(() => {
    logEndRef.current?.scrollIntoView({ behavior: 'smooth', block: 'nearest' })
  }, [logs.length])

  const isRunning = snapshot?.is_running ?? false
  const counters = snapshot?.counters ?? {
    discovered: 0,
    queued: 0,
    processed: 0,
    failed: 0,
    llm_cache_hits: 0,
    llm_calls: 0,
    youtube_skipped: 0,
    youtube_fetched: 0,
    embeddings_updated: 0,
  }

  const totalTarget = counters.queued > 0 ? counters.queued : counters.discovered
  const completedCount = counters.processed + counters.failed
  const progressPct =
    totalTarget > 0 ? Math.min(100, Math.round((completedCount / totalTarget) * 100)) : 0

  const buttonDisabled = isTriggering || isRunning || cooldownSeconds > 0

  const counterCards = [
    { label: 'Обнаружено', value: counters.discovered, highlight: false },
    { label: 'В очереди', value: counters.queued, highlight: false },
    { label: 'Обработано', value: counters.processed, highlight: true },
    { label: 'Ошибок', value: counters.failed, highlight: false },
    { label: 'LLM Cache Hits', value: counters.llm_cache_hits, highlight: true },
    { label: 'LLM Calls', value: counters.llm_calls, highlight: false },
    { label: 'YouTube загружено', value: counters.youtube_fetched, highlight: false },
    { label: 'YouTube пропущено', value: counters.youtube_skipped, highlight: false },
    { label: 'Эмбеддинги', value: counters.embeddings_updated, highlight: false },
  ]

  return (
    <div className="space-y-4">
      {/* Control Header */}
      <section className="rounded-2xl border border-slate-200 bg-white p-4 shadow-xs sm:p-5">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="space-y-1">
            <div className="flex flex-wrap items-center gap-2.5">
              <h1 className="text-xl font-bold tracking-tight text-slate-900 sm:text-2xl">
                Мониторинг краулера
              </h1>
              <span
                className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-medium ${
                  isRunning
                    ? 'border-emerald-200 bg-emerald-50 text-emerald-700'
                    : 'border-slate-200 bg-slate-100 text-slate-700'
                }`}
              >
                <span
                  className={`h-2 w-2 rounded-full ${
                    isRunning ? 'animate-pulse bg-emerald-500' : 'bg-slate-400'
                  }`}
                />
                {isRunning ? `Выполняется (Run #${snapshot?.run_id ?? '—'})` : 'Ожидание'}
              </span>
              <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-xs text-slate-600">
                SSE: {connectionState === 'open' ? 'подключено' : connectionState === 'connecting' ? 'подключение…' : 'переподключение…'}
              </span>
            </div>

            <p className="text-xs text-slate-500">
              Режим: <strong className="text-slate-700">{snapshot?.mode ?? '—'}</strong> · Страница:{' '}
              <strong className="text-slate-700">{snapshot?.current_page ?? 0}</strong> · Следующий
              запуск по расписанию:{' '}
              <strong className="text-slate-700">{formatDateTime(nextScheduledRunAt)}</strong>
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            <button
              type="button"
              onClick={() => void refreshStatus()}
              className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3.5 py-2 text-sm font-medium text-slate-700 transition-colors hover:bg-slate-50"
            >
              <RefreshCw className="h-4 w-4" />
              Обновить
            </button>

            <button
              type="button"
              disabled={buttonDisabled}
              onClick={() => void runCrawlerNow()}
              className="inline-flex items-center gap-2 rounded-xl bg-slate-900 px-4 py-2 text-sm font-semibold text-white shadow-xs transition-colors hover:bg-slate-800 disabled:cursor-not-allowed disabled:bg-slate-300 disabled:text-slate-600"
            >
              <Play className="h-4 w-4" />
              {isRunning
                ? 'Идёт сбор…'
                : cooldownSeconds > 0
                  ? `Пауза (${cooldownSeconds} с)`
                  : isTriggering
                    ? 'Запуск…'
                    : 'Запустить краулер'}
            </button>
          </div>
        </div>

        {triggerFeedback && (
          <div
            className={`mt-4 flex items-center justify-between gap-3 rounded-xl border px-4 py-2.5 text-sm ${
              triggerFeedback.type === 'success'
                ? 'border-emerald-200 bg-emerald-50 text-emerald-800'
                : triggerFeedback.type === 'warning'
                  ? 'border-amber-200 bg-amber-50 text-amber-800'
                  : triggerFeedback.type === 'info'
                    ? 'border-indigo-200 bg-indigo-50 text-indigo-800'
                    : 'border-rose-200 bg-rose-50 text-rose-800'
            }`}
          >
            <div className="flex items-center gap-2">
              {triggerFeedback.type === 'success' ? (
                <CheckCircle2 className="h-4 w-4 shrink-0" />
              ) : triggerFeedback.type === 'warning' ? (
                <Clock className="h-4 w-4 shrink-0" />
              ) : triggerFeedback.type === 'error' ? (
                <XCircle className="h-4 w-4 shrink-0" />
              ) : (
                <AlertTriangle className="h-4 w-4 shrink-0" />
              )}
              <span>
                {triggerFeedback.type === 'warning' && cooldownSeconds > 0
                  ? `Активен кулдаун ручного запуска. Повтор через ${cooldownSeconds} с.`
                  : triggerFeedback.text}
              </span>
            </div>
            <button
              type="button"
              onClick={clearFeedback}
              className="text-xs font-medium underline opacity-75 hover:opacity-100"
            >
              Скрыть
            </button>
          </div>
        )}

        {/* Progress Bar */}
        <div className="mt-5 space-y-1.5">
          <div className="flex items-center justify-between text-xs font-medium text-slate-600">
            <span>Прогресс текущего прогона</span>
            <span>
              {completedCount} / {totalTarget} ({progressPct}%)
            </span>
          </div>
          <div className="h-2 w-full overflow-hidden rounded-full bg-slate-100">
            <div
              className={`h-full rounded-full transition-all duration-300 ${
                isRunning ? 'bg-slate-900' : 'bg-emerald-500'
              }`}
              style={{ width: `${progressPct}%` }}
            />
          </div>
        </div>
      </section>

      {/* Counters */}
      <section className="grid grid-cols-3 gap-2 sm:grid-cols-5 lg:grid-cols-9">
        {counterCards.map((item) => (
          <div
            key={item.label}
            className={`rounded-xl border px-3 py-2 shadow-xs ${
              item.highlight
                ? 'border-slate-300 bg-slate-100/70'
                : 'border-slate-200 bg-white'
            }`}
          >
            <div className="truncate text-[11px] font-medium text-slate-500">{item.label}</div>
            <div className="mt-0.5 text-lg font-bold tracking-tight text-slate-900">{item.value}</div>
          </div>
        ))}
      </section>

      {/* Worker Slots */}
      <section className="space-y-3">
        <div className="flex items-center gap-2">
          <Cpu className="h-4 w-4 text-slate-500" />
          <h2 className="text-sm font-semibold uppercase tracking-wider text-slate-600">
            Слоты воркеров
          </h2>
        </div>

        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {(snapshot?.workers ?? []).map((worker) => {
            const working = worker.state === 'working'
            return (
              <div
                key={worker.slot}
                className={`rounded-xl border p-3.5 shadow-xs transition-colors ${
                  working
                    ? 'border-slate-400 bg-slate-100/60'
                    : 'border-slate-200 bg-white'
                }`}
              >
                <div className="flex items-center justify-between">
                  <span className="font-mono text-sm font-semibold text-slate-900">
                    {worker.slot}
                  </span>
                  <span
                    className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-medium ${
                      working
                        ? 'bg-slate-900 text-amber-300'
                        : 'bg-slate-100 text-slate-600'
                    }`}
                  >
                    <span
                      className={`h-1.5 w-1.5 rounded-full ${
                        working ? 'animate-ping bg-amber-400' : 'bg-slate-400'
                      }`}
                    />
                    {working ? 'в работе' : 'свободен'}
                  </span>
                </div>

                {working ? (
                  <div className="mt-2 space-y-0.5 text-sm">
                    <div className="truncate font-medium text-slate-900">
                      {worker.game_title || worker.game_slug || 'Обработка…'}
                    </div>
                    <div className="text-xs text-slate-600">
                      Этап: <span className="font-medium text-slate-900">{worker.stage ?? '—'}</span>
                    </div>
                  </div>
                ) : (
                  <p className="mt-2 text-xs text-slate-400">
                    Обновлено: {formatTimeOnly(worker.updated_at)}
                  </p>
                )}
              </div>
            )
          })}
        </div>
      </section>

      {/* Logs & Recent Runs */}
      <div className="grid gap-5 lg:grid-cols-12">
        {/* Live Logs */}
        <section className="flex flex-col overflow-hidden rounded-2xl border border-slate-800 bg-slate-950 text-slate-200 shadow-xs lg:col-span-7">
          <div className="flex items-center justify-between border-b border-slate-800 px-4 py-2.5">
            <div className="flex items-center gap-2">
              <Terminal className="h-4 w-4 text-amber-400" />
              <h2 className="text-sm font-semibold text-white">Живая лента логов</h2>
            </div>
            <span className="text-xs text-slate-400">{logs.length} записей</span>
          </div>

          <div
            className={`overflow-y-auto p-4 font-mono text-xs leading-relaxed ${
              logs.length === 0 ? 'h-28' : 'h-72'
            }`}
          >
            {logs.length === 0 ? (
              <div className="flex h-full items-center justify-center text-slate-500">
                Логи появятся при активности краулера…
              </div>
            ) : (
              <div className="space-y-1.5">
                {logs.map((entry) => (
                  <div key={entry.id} className="flex gap-2 break-words">
                    <span className="shrink-0 text-slate-500">
                      {formatTimeOnly(entry.timestamp)}
                    </span>
                    <span className="shrink-0 rounded bg-slate-800 px-1.5 text-[10px] text-slate-300">
                      {entry.slot ?? 'core'}
                    </span>
                    <span className={LOG_LEVEL_CLASS[entry.level] ?? 'text-slate-300'}>
                      {entry.game_slug ? `[${entry.game_slug}] ` : ''}
                      {entry.message}
                    </span>
                  </div>
                ))}
                <div ref={logEndRef} />
              </div>
            )}
          </div>
        </section>

        {/* Recent Runs */}
        <section className="flex flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-xs lg:col-span-5">
          <div className="flex items-center justify-between border-b border-slate-100 px-4 py-2.5">
            <div className="flex items-center gap-2">
              <Database className="h-4 w-4 text-slate-500" />
              <h2 className="text-sm font-semibold text-slate-900">Последние запуски</h2>
            </div>
            <span className="text-xs text-slate-500">Всего: {recentRuns.length}</span>
          </div>

          <div className="max-h-72 divide-y divide-slate-100 overflow-y-auto">
            {recentRuns.length === 0 ? (
              <div className="flex h-40 items-center justify-center p-4 text-sm text-slate-500">
                История запусков пока пуста.
              </div>
            ) : (
              recentRuns.map((run) => (
                <div key={run.id} className="space-y-1.5 p-4 text-sm">
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <span className="font-mono text-xs font-semibold text-slate-700">
                        #{run.id}
                      </span>
                      <span
                        className={`rounded-full border px-2 py-0.5 text-[11px] font-medium ${
                          RUN_STATUS_BADGE[run.status] ??
                          'border-slate-200 bg-slate-100 text-slate-600'
                        }`}
                      >
                        {run.status}
                      </span>
                      <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[11px] text-slate-600">
                        {run.trigger}
                      </span>
                    </div>
                    <span className="text-xs text-slate-400">
                      {formatDuration(run.started_at, run.finished_at)}
                    </span>
                  </div>

                  <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-slate-500">
                    <span>Старт: {formatDateTime(run.started_at)}</span>
                    <span>
                      Найдено: <strong className="text-slate-700">{run.games_discovered}</strong>
                    </span>
                    <span>
                      Обработано: <strong className="text-slate-700">{run.games_processed}</strong>
                    </span>
                    {run.games_failed > 0 && (
                      <span className="text-rose-600">
                        Ошибок: <strong>{run.games_failed}</strong>
                      </span>
                    )}
                  </div>

                  {run.error_message && (
                    <p className="rounded-lg bg-rose-50 px-2.5 py-1.5 text-xs text-rose-700">
                      {run.error_message}
                    </p>
                  )}
                </div>
              ))
            )}
          </div>
        </section>
      </div>
    </div>
  )
}
