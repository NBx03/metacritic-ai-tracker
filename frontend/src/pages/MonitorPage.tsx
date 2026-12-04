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

const RUN_STATUS_META: Record<string, { label: string; cls: string }> = {
  running: {
    label: 'Выполняется',
    cls: 'border-[#f5c518]/30 bg-[#f5c518]/10 text-[#f5c518]',
  },
  completed: {
    label: 'Завершён',
    cls: 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300',
  },
  failed: {
    label: 'Ошибка',
    cls: 'border-rose-500/30 bg-rose-500/10 text-rose-300',
  },
}

const TRIGGER_LABELS: Record<string, string> = {
  manual: 'Вручную',
  scheduler: 'По расписанию',
}

const MODE_LABELS: Record<string, string> = {
  new_releases: 'Новые релизы',
  browse_new: 'Каталог новинок',
}

const STAGE_LABELS: Record<string, string> = {
  fetch_detail: 'Загрузка карточки',
  critic_reviews: 'Отзывы критиков',
  user_reviews: 'Отзывы игроков',
  youtube: 'Поиск на YouTube',
  embeddings: 'Эмбеддинги',
  saving: 'Сохранение',
  done: 'Готово',
}

const LOG_LEVEL_CLASS: Record<string, string> = {
  info: 'text-slate-300',
  warning: 'text-[#f5c518]',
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
  const modeLabel = snapshot?.mode ? (MODE_LABELS[snapshot.mode] ?? snapshot.mode) : '—'

  // Even 4x2 grid of 8 metrics
  const counterCards = [
    {
      label: 'Найдено / В очереди',
      value: `${counters.discovered} / ${counters.queued}`,
      valueClass: 'text-white',
    },
    {
      label: 'Обработано',
      value: String(counters.processed),
      valueClass: counters.processed > 0 ? 'text-emerald-400' : 'text-white',
    },
    {
      label: 'Ошибок',
      value: String(counters.failed),
      valueClass: counters.failed > 0 ? 'text-rose-400' : 'text-white',
    },
    {
      label: 'LLM Cache Hits',
      value: String(counters.llm_cache_hits),
      valueClass: counters.llm_cache_hits > 0 ? 'text-[#f5c518]' : 'text-white',
    },
    { label: 'LLM-запросы', value: String(counters.llm_calls), valueClass: 'text-white' },
    { label: 'YouTube загружено', value: String(counters.youtube_fetched), valueClass: 'text-white' },
    { label: 'YouTube пропущено', value: String(counters.youtube_skipped), valueClass: 'text-white' },
    { label: 'Эмбеддинги', value: String(counters.embeddings_updated), valueClass: 'text-white' },
  ]

  return (
    <div className="space-y-4">
      {/* Control Header */}
      <section className="rounded-xl border border-white/10 bg-[#131720] p-4 sm:p-5">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="space-y-1">
            <div className="flex flex-wrap items-center gap-2.5">
              <h1 className="text-xl font-bold tracking-tight text-white sm:text-2xl">
                Мониторинг краулера
              </h1>
              <span
                className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-medium ${
                  isRunning
                    ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300'
                    : 'border-white/10 bg-white/5 text-slate-300'
                }`}
              >
                <span
                  className={`h-2 w-2 rounded-full ${
                    isRunning ? 'animate-pulse bg-emerald-400' : 'bg-slate-400'
                  }`}
                />
                {isRunning ? `Выполняется (№${snapshot?.run_id ?? '—'})` : 'Ожидание'}
              </span>
              <span className="rounded-full border border-white/10 bg-[#0e1118] px-2.5 py-0.5 text-xs text-slate-300">
                SSE:{' '}
                <span className={connectionState === 'open' ? 'text-emerald-400' : 'text-[#f5c518]'}>
                  {connectionState === 'open'
                    ? 'подключено'
                    : connectionState === 'connecting'
                      ? 'подключение…'
                      : 'переподключение…'}
                </span>
              </span>
            </div>

            <p className="text-xs text-slate-400">
              Режим: <strong className="font-medium text-slate-200">{modeLabel}</strong>
              {snapshot?.mode === 'browse_new' && (
                <>
                  {' · Страница: '}
                  <strong className="font-mono tabular-nums text-slate-200">
                    {snapshot.current_page}
                  </strong>
                </>
              )}
              {' · Следующий автозапуск: '}
              <strong className="font-mono tabular-nums text-slate-200">
                {formatDateTime(nextScheduledRunAt)}
              </strong>
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            <button
              type="button"
              onClick={() => void refreshStatus()}
              className="inline-flex h-10 items-center gap-1.5 rounded-lg border border-white/10 bg-[#0e1118] px-3.5 text-sm font-medium text-slate-200 transition-colors hover:border-white/20 hover:bg-white/5"
            >
              <RefreshCw className="h-4 w-4" />
              Обновить
            </button>

            <button
              type="button"
              disabled={buttonDisabled}
              onClick={() => void runCrawlerNow()}
              className="inline-flex h-10 items-center gap-2 rounded-lg bg-[#f5c518] px-4 text-sm font-semibold text-[#0b0d12] transition-colors hover:bg-[#ffd43b] disabled:cursor-not-allowed disabled:bg-white/10 disabled:text-slate-500"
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
            className={`mt-4 flex items-center justify-between gap-3 rounded-lg border px-4 py-2.5 text-sm ${
              triggerFeedback.type === 'success'
                ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300'
                : triggerFeedback.type === 'warning'
                  ? 'border-[#f5c518]/30 bg-[#f5c518]/10 text-[#f5c518]'
                  : triggerFeedback.type === 'info'
                    ? 'border-sky-500/30 bg-sky-500/10 text-sky-300'
                    : 'border-rose-500/30 bg-rose-500/10 text-rose-300'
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
        <div className="mt-4 space-y-1.5">
          <div className="flex items-center justify-between text-xs font-medium text-slate-400">
            <span>Прогресс текущего прогона</span>
            <span className="font-mono tabular-nums text-slate-200">
              {completedCount} / {totalTarget} ({progressPct}%)
            </span>
          </div>
          <div className="h-2 w-full overflow-hidden rounded-full bg-[#0e1118]">
            <div
              className={`h-full rounded-full transition-all duration-300 ${
                isRunning ? 'bg-[#f5c518]' : 'bg-emerald-500'
              }`}
              style={{ width: `${progressPct}%` }}
            />
          </div>
        </div>
      </section>

      {/* Counters: Even 4x2 Grid */}
      <section className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
        {counterCards.map((item) => (
          <div
            key={item.label}
            className="rounded-xl border border-white/10 bg-[#131720] px-3.5 py-2.5"
          >
            <div className="truncate text-[11px] font-medium text-slate-400">{item.label}</div>
            <div
              className={`mt-0.5 font-mono text-lg font-bold tabular-nums tracking-tight ${item.valueClass}`}
            >
              {item.value}
            </div>
          </div>
        ))}
      </section>

      {/* Worker Slots */}
      <section className="space-y-2.5">
        <div className="flex items-center gap-2">
          <Cpu className="h-4 w-4 text-slate-400" />
          <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
            Слоты воркеров
          </h2>
        </div>

        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {(snapshot?.workers ?? []).map((worker) => {
            const working = worker.state === 'working'
            const stageLabel = worker.stage ? (STAGE_LABELS[worker.stage] ?? worker.stage) : '—'

            return (
              <div
                key={worker.slot}
                className={`rounded-xl border p-3.5 transition-colors ${
                  working
                    ? 'border-[#f5c518]/40 bg-[#161b26]'
                    : 'border-white/10 bg-[#131720]'
                }`}
              >
                <div className="flex items-center justify-between">
                  <span className="font-mono text-sm font-semibold text-white">
                    {worker.slot}
                  </span>
                  <span
                    className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-medium ${
                      working
                        ? 'border-[#f5c518]/30 bg-[#f5c518]/10 text-[#f5c518]'
                        : 'border-white/10 bg-white/5 text-slate-400'
                    }`}
                  >
                    <span
                      className={`h-1.5 w-1.5 rounded-full ${
                        working ? 'animate-ping bg-[#f5c518]' : 'bg-slate-500'
                      }`}
                    />
                    {working ? 'В работе' : 'Свободен'}
                  </span>
                </div>

                {working ? (
                  <div className="mt-2 space-y-0.5 text-sm">
                    <div className="truncate font-medium text-white">
                      {worker.game_title || worker.game_slug || 'Обработка…'}
                    </div>
                    <div className="text-xs text-slate-400">
                      Этап: <span className="font-medium text-[#f5c518]">{stageLabel}</span>
                    </div>
                  </div>
                ) : (
                  <p className="mt-2 font-mono text-xs tabular-nums text-slate-500">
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
        <section className="flex flex-col overflow-hidden rounded-xl border border-white/10 bg-[#0e1118] lg:col-span-7">
          <div className="flex items-center justify-between border-b border-white/10 bg-[#131720] px-4 py-2.5">
            <div className="flex items-center gap-2">
              <Terminal className="h-4 w-4 text-[#f5c518]" />
              <h2 className="text-sm font-semibold text-white">Живая лента логов</h2>
            </div>
            <span className="font-mono text-xs tabular-nums text-slate-400">
              {logs.length} записей
            </span>
          </div>

          <div
            className={`overflow-y-auto p-3.5 font-mono text-xs leading-relaxed ${
              logs.length === 0 ? 'h-24' : 'h-56'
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
                    <span className="shrink-0 tabular-nums text-slate-500">
                      {formatTimeOnly(entry.timestamp)}
                    </span>
                    <span className="shrink-0 rounded border border-white/10 bg-white/5 px-1.5 text-[10px] text-slate-300">
                      {entry.slot ?? 'ядро'}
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
        <section className="flex flex-col overflow-hidden rounded-xl border border-white/10 bg-[#131720] lg:col-span-5">
          <div className="flex items-center justify-between border-b border-white/10 px-4 py-2.5">
            <div className="flex items-center gap-2">
              <Database className="h-4 w-4 text-slate-400" />
              <h2 className="text-sm font-semibold text-white">Последние запуски</h2>
            </div>
            <span className="font-mono text-xs tabular-nums text-slate-400">
              Всего: {recentRuns.length}
            </span>
          </div>

          <div className="max-h-56 divide-y divide-white/10 overflow-y-auto">
            {recentRuns.length === 0 ? (
              <div className="flex h-24 items-center justify-center p-4 text-sm text-slate-500">
                История запусков пока пуста.
              </div>
            ) : (
              recentRuns.map((run) => {
                const statusMeta = RUN_STATUS_META[run.status] ?? {
                  label: run.status,
                  cls: 'border-white/10 bg-white/5 text-slate-300',
                }
                const triggerLabel = TRIGGER_LABELS[run.trigger] ?? run.trigger

                return (
                  <div key={run.id} className="space-y-1.5 p-3.5 text-sm">
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex items-center gap-2">
                        <span className="font-mono text-xs font-semibold tabular-nums text-slate-300">
                          #{run.id}
                        </span>
                        <span
                          className={`rounded-full border px-2 py-0.5 text-[11px] font-medium ${statusMeta.cls}`}
                        >
                          {statusMeta.label}
                        </span>
                        <span className="rounded border border-white/10 bg-white/5 px-1.5 py-0.5 text-[11px] text-slate-300">
                          {triggerLabel}
                        </span>
                      </div>
                      <span className="font-mono text-xs tabular-nums text-slate-400">
                        {formatDuration(run.started_at, run.finished_at)}
                      </span>
                    </div>

                    <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-slate-400">
                      <span className="font-mono tabular-nums">
                        Старт: {formatDateTime(run.started_at)}
                      </span>
                      <span className="font-mono tabular-nums">
                        Найдено: <strong className="text-slate-200">{run.games_discovered}</strong>
                      </span>
                      <span className="font-mono tabular-nums">
                        Обработано: <strong className="text-slate-200">{run.games_processed}</strong>
                      </span>
                      {run.games_failed > 0 && (
                        <span className="font-mono tabular-nums text-rose-400">
                          Ошибок: <strong>{run.games_failed}</strong>
                        </span>
                      )}
                    </div>

                    {run.error_message && (
                      <p className="rounded border border-rose-500/20 bg-rose-500/10 px-2.5 py-1.5 text-xs text-rose-300">
                        {run.error_message}
                      </p>
                    )}
                  </div>
                )
              })
            )}
          </div>
        </section>
      </div>
    </div>
  )
}
