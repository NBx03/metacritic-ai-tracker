import { AlertCircle, CheckCircle2, Clock, MinusCircle, PlusCircle } from 'lucide-react'
import type { ReactNode } from 'react'
import type { ReviewSummaryPayload } from '../types/api'

interface AISummaryCardProps {
  title: string
  subtitle?: string
  icon: ReactNode
  accentClass: string
  status: string
  summaryData: ReviewSummaryPayload | null
  metaBadges?: ReactNode
  emptyMessages?: Record<string, string>
}

const STATUS_LABELS: Record<string, string> = {
  ok: 'Готово',
  pending: 'Ожидает',
  insufficient_data: 'Мало данных',
  no_video: 'Нет видео',
  no_transcript: 'Нет субтитров',
  error: 'Ошибка',
}

const DEFAULT_STATUS_MESSAGES: Record<string, string> = {
  pending: 'AI-резюме ещё не сформировано — игра ожидает обработки.',
  insufficient_data: 'Недостаточно данных для формирования достоверного AI-резюме.',
  no_video: 'Подходящий YouTube-летсплей с комментариями не найден.',
  no_transcript: 'Видео найдено, но у ролика отсутствуют доступные субтитры для анализа.',
  error: 'При генерации AI-резюме произошла ошибка. Повторная попытка будет выполнена при следующем запуске.',
}

export function AISummaryCard({
  title,
  subtitle,
  icon,
  accentClass,
  status,
  summaryData,
  metaBadges,
  emptyMessages,
}: AISummaryCardProps) {
  const isOk = status === 'ok' && Boolean(summaryData)
  const statusLabel = STATUS_LABELS[status] ?? status
  const statusMessage =
    emptyMessages?.[status] ??
    DEFAULT_STATUS_MESSAGES[status] ??
    `Статус: ${statusLabel}`

  return (
    <section className="flex flex-col rounded-xl border border-white/10 bg-[#131720] p-5">
      <div className="mb-4 flex flex-wrap items-start justify-between gap-3 border-b border-white/10 pb-4">
        <div className="flex items-center gap-3">
          <div className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-lg border border-white/10 ${accentClass}`}>
            {icon}
          </div>
          <div>
            <h3 className="text-base font-semibold text-white">{title}</h3>
            {subtitle && <p className="text-xs text-slate-400">{subtitle}</p>}
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {metaBadges}
          {isOk ? (
            <span className="inline-flex items-center gap-1 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-1 text-xs font-medium text-emerald-300">
              <CheckCircle2 className="h-3.5 w-3.5" />
              {statusLabel}
            </span>
          ) : (
            <span className="inline-flex items-center gap-1 rounded-full border border-white/10 bg-white/5 px-2.5 py-1 text-xs font-medium text-slate-300">
              <Clock className="h-3.5 w-3.5 text-slate-400" />
              {statusLabel}
            </span>
          )}
        </div>
      </div>

      {isOk && summaryData ? (
        <div className="flex flex-1 flex-col gap-4">
          {summaryData.summary && (
            <p className="rounded-lg border border-white/5 bg-[#0e1118] p-3.5 text-sm leading-relaxed text-slate-200">
              {summaryData.summary}
            </p>
          )}

          <div className="grid gap-4 sm:grid-cols-2">
            <div className="rounded-lg border border-emerald-500/20 bg-emerald-500/[0.06] p-3.5">
              <h4 className="mb-2 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-emerald-400">
                <PlusCircle className="h-4 w-4" />
                Плюсы
              </h4>
              {summaryData.likes && summaryData.likes.length > 0 ? (
                <ul className="space-y-1.5 text-sm text-slate-300">
                  {summaryData.likes.map((item, idx) => (
                    <li key={idx} className="flex items-start gap-2">
                      <span className="mt-2 h-1.5 w-1.5 shrink-0 rounded-full bg-emerald-400" />
                      <span>{item}</span>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="text-xs text-slate-500">Нет выделенных плюсов.</p>
              )}
            </div>

            <div className="rounded-lg border border-rose-500/20 bg-rose-500/[0.06] p-3.5">
              <h4 className="mb-2 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-rose-400">
                <MinusCircle className="h-4 w-4" />
                Минусы
              </h4>
              {summaryData.dislikes && summaryData.dislikes.length > 0 ? (
                <ul className="space-y-1.5 text-sm text-slate-300">
                  {summaryData.dislikes.map((item, idx) => (
                    <li key={idx} className="flex items-start gap-2">
                      <span className="mt-2 h-1.5 w-1.5 shrink-0 rounded-full bg-rose-400" />
                      <span>{item}</span>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="text-xs text-slate-500">Нет выделенных минусов.</p>
              )}
            </div>
          </div>

          {(summaryData.provider || summaryData.model) && (
            <div className="mt-auto pt-1 text-right font-mono text-[11px] text-slate-500">
              Модель: {[summaryData.provider, summaryData.model].filter(Boolean).join(' / ')}
            </div>
          )}
        </div>
      ) : (
        <div className="flex flex-1 items-center gap-3 rounded-lg border border-dashed border-white/10 bg-[#0e1118] p-4 text-sm text-slate-400">
          <AlertCircle className="h-5 w-5 shrink-0 text-slate-500" />
          <span>{statusMessage}</span>
        </div>
      )}
    </section>
  )
}
