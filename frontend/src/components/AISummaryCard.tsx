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
  const statusMessage =
    emptyMessages?.[status] ??
    DEFAULT_STATUS_MESSAGES[status] ??
    `Статус: ${status}`

  return (
    <section className="flex flex-col rounded-2xl border border-slate-200 bg-white p-5 shadow-xs">
      <div className="mb-4 flex flex-wrap items-start justify-between gap-3 border-b border-slate-100 pb-4">
        <div className="flex items-center gap-3">
          <div className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-xl ${accentClass}`}>
            {icon}
          </div>
          <div>
            <h3 className="text-base font-semibold text-slate-900">{title}</h3>
            {subtitle && <p className="text-xs text-slate-500">{subtitle}</p>}
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {metaBadges}
          {isOk ? (
            <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2.5 py-1 text-xs font-medium text-emerald-700">
              <CheckCircle2 className="h-3.5 w-3.5" />
              Готово
            </span>
          ) : (
            <span className="inline-flex items-center gap-1 rounded-full bg-slate-100 px-2.5 py-1 text-xs font-medium text-slate-600">
              <Clock className="h-3.5 w-3.5" />
              {status}
            </span>
          )}
        </div>
      </div>

      {isOk && summaryData ? (
        <div className="flex flex-1 flex-col gap-4">
          {summaryData.summary && (
            <p className="rounded-xl bg-slate-50 p-3.5 text-sm leading-relaxed text-slate-700">
              {summaryData.summary}
            </p>
          )}

          <div className="grid gap-4 sm:grid-cols-2">
            <div className="rounded-xl border border-emerald-100 bg-emerald-50/40 p-3.5">
              <h4 className="mb-2 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-emerald-800">
                <PlusCircle className="h-4 w-4 text-emerald-600" />
                Плюсы
              </h4>
              {summaryData.likes && summaryData.likes.length > 0 ? (
                <ul className="space-y-1.5 text-sm text-slate-700">
                  {summaryData.likes.map((item, idx) => (
                    <li key={idx} className="flex items-start gap-2">
                      <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-emerald-500" />
                      <span>{item}</span>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="text-xs text-slate-500">Нет выделенных плюсов.</p>
              )}
            </div>

            <div className="rounded-xl border border-rose-100 bg-rose-50/40 p-3.5">
              <h4 className="mb-2 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-rose-800">
                <MinusCircle className="h-4 w-4 text-rose-600" />
                Минусы
              </h4>
              {summaryData.dislikes && summaryData.dislikes.length > 0 ? (
                <ul className="space-y-1.5 text-sm text-slate-700">
                  {summaryData.dislikes.map((item, idx) => (
                    <li key={idx} className="flex items-start gap-2">
                      <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-rose-500" />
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
            <div className="mt-auto pt-1 text-right text-[11px] text-slate-400">
              Модель: {[summaryData.provider, summaryData.model].filter(Boolean).join(' / ')}
            </div>
          )}
        </div>
      ) : (
        <div className="flex flex-1 items-center gap-3 rounded-xl border border-dashed border-slate-200 bg-slate-50/70 p-4 text-sm text-slate-600">
          <AlertCircle className="h-5 w-5 shrink-0 text-slate-400" />
          <span>{statusMessage}</span>
        </div>
      )}
    </section>
  )
}
