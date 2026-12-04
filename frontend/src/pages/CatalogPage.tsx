import {
  ArrowDownUp,
  ChevronLeft,
  ChevronRight,
  Search,
  X,
} from 'lucide-react'
import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { fetchGames, fetchPlatforms } from '../api/client'
import { GameCover } from '../components/GameCover'
import { ScoreBadge } from '../components/ScoreBadge'
import type {
  GameListItem,
  PlatformFilterItem,
  SortBy,
  SortOrder,
} from '../types/api'
import { formatReleaseDate } from '../utils/format'

const PAGE_SIZE = 20

const SORT_LABELS: Record<SortBy, string> = {
  metascore: 'Metascore',
  userscore: 'Userscore',
  release_date: 'Дата релиза',
}

function parseSortBy(raw: string | null): SortBy {
  if (raw === 'userscore' || raw === 'release_date' || raw === 'metascore') {
    return raw
  }
  return 'metascore'
}

function parseSortOrder(raw: string | null): SortOrder {
  return raw === 'asc' ? 'asc' : 'desc'
}

function parsePage(raw: string | null): number {
  if (!raw) return 1
  const n = Number.parseInt(raw, 10)
  return Number.isFinite(n) && n >= 1 ? n : 1
}

export function CatalogPage() {
  const [searchParams, setSearchParams] = useSearchParams()

  const q = searchParams.get('q') ?? ''
  const platform = searchParams.get('platform') ?? ''
  const sortBy = parseSortBy(searchParams.get('sort_by'))
  const sortOrder = parseSortOrder(searchParams.get('sort_order'))
  const page = parsePage(searchParams.get('page'))

  const [searchInput, setSearchInput] = useState(q)
  const [platforms, setPlatforms] = useState<PlatformFilterItem[]>([])
  const [games, setGames] = useState<GameListItem[]>([])
  const [total, setTotal] = useState(0)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    setSearchInput(q)
  }, [q])

  useEffect(() => {
    const trimmed = searchInput.trim()
    if (trimmed === q.trim()) return

    const timer = window.setTimeout(() => {
      setSearchParams(
        (prev) => {
          const next = new URLSearchParams(prev)
          if (trimmed) {
            next.set('q', trimmed)
          } else {
            next.delete('q')
          }
          next.delete('page')
          return next
        },
        { replace: true },
      )
    }, 350)

    return () => window.clearTimeout(timer)
  }, [searchInput, q, setSearchParams])

  useEffect(() => {
    const controller = new AbortController()
    fetchPlatforms(controller.signal)
      .then(setPlatforms)
      .catch(() => {})
    return () => controller.abort()
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    setLoading(true)
    setError(null)

    fetchGames(
      {
        q: q || undefined,
        platform: platform || undefined,
        sort_by: sortBy,
        sort_order: sortOrder,
        page,
        page_size: PAGE_SIZE,
      },
      controller.signal,
    )
      .then((res) => {
        setGames(res.items)
        setTotal(res.total)
        setLoading(false)
      })
      .catch((err: unknown) => {
        if (err instanceof DOMException && err.name === 'AbortError') return
        setError(err instanceof Error ? err.message : 'Не удалось загрузить каталог игр')
        setLoading(false)
      })

    return () => controller.abort()
  }, [q, platform, sortBy, sortOrder, page])

  const updateParam = (updates: Record<string, string | null>) => {
    setSearchParams((prev) => {
      const next = new URLSearchParams(prev)
      for (const [key, val] of Object.entries(updates)) {
        if (val === null || val === '') {
          next.delete(key)
        } else {
          next.set(key, val)
        }
      }
      return next
    })
  }

  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE))

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-4 rounded-xl border border-white/10 bg-[#131720] p-4 sm:p-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-xl font-bold tracking-tight text-white sm:text-2xl">
              Каталог игр
            </h1>
            <p className="text-sm text-slate-400">
              Оценки Metacritic и AI-выжимки из обзоров критиков, игроков и YouTube
            </p>
          </div>
          <div className="rounded-md border border-white/10 bg-[#0e1118] px-3 py-1 font-mono text-xs font-medium tabular-nums text-slate-300">
            Найдено: <span className="text-[#f5c518]">{total}</span>
          </div>
        </div>

        <div className="flex flex-col gap-2.5 md:flex-row md:items-center">
          {/* Search */}
          <div className="relative flex-1 min-w-0">
            <Search className="pointer-events-none absolute top-1/2 left-3 h-4 w-4 -translate-y-1/2 text-slate-400" />
            <input
              type="text"
              value={searchInput}
              onChange={(e) => setSearchInput(e.target.value)}
              placeholder="Поиск по названию игры..."
              className="h-10 w-full rounded-lg border border-white/10 bg-[#0e1118] pr-9 pl-9 text-sm text-slate-100 placeholder:text-slate-500 focus:border-[#f5c518]/60 focus:ring-2 focus:ring-[#f5c518]/15 focus:outline-none"
            />
            {searchInput && (
              <button
                type="button"
                onClick={() => setSearchInput('')}
                className="absolute top-1/2 right-2.5 -translate-y-1/2 rounded p-1 text-slate-400 hover:bg-white/10 hover:text-slate-200"
                aria-label="Очистить поиск"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            )}
          </div>

          {/* Platform filter */}
          <div className="w-full md:w-48 lg:w-56 shrink-0">
            <select
              value={platform}
              onChange={(e) =>
                updateParam({
                  platform: e.target.value || null,
                  page: null,
                })
              }
              aria-label="Фильтр по платформе"
              className="h-10 w-full rounded-lg border border-white/10 bg-[#0e1118] px-3 text-sm text-slate-100 focus:border-[#f5c518]/60 focus:ring-2 focus:ring-[#f5c518]/15 focus:outline-none"
            >
              <option value="">Все платформы</option>
              {platforms.map((p) => (
                <option key={p.platform_slug} value={p.platform_slug}>
                  {p.platform_name} ({p.games_count})
                </option>
              ))}
            </select>
          </div>

          {/* Sort field + direction */}
          <div className="flex w-full shrink-0 items-center gap-2 md:w-auto">
            <select
              value={sortBy}
              onChange={(e) =>
                updateParam({
                  sort_by: e.target.value,
                  page: null,
                })
              }
              aria-label="Сортировка"
              className="h-10 min-w-[185px] flex-1 whitespace-nowrap rounded-lg border border-white/10 bg-[#0e1118] px-3 text-sm text-slate-100 focus:border-[#f5c518]/60 focus:ring-2 focus:ring-[#f5c518]/15 focus:outline-none md:flex-none"
            >
              {(Object.keys(SORT_LABELS) as SortBy[]).map((key) => (
                <option key={key} value={key}>
                  Сортировка: {SORT_LABELS[key]}
                </option>
              ))}
            </select>

            <button
              type="button"
              onClick={() =>
                updateParam({
                  sort_order: sortOrder === 'desc' ? 'asc' : 'desc',
                  page: null,
                })
              }
              className="inline-flex h-10 shrink-0 items-center gap-1.5 whitespace-nowrap rounded-lg border border-white/10 bg-[#0e1118] px-3 text-sm font-medium text-slate-200 transition-colors hover:border-white/20 hover:bg-white/5"
              title={sortOrder === 'desc' ? 'По убыванию' : 'По возрастанию'}
            >
              <ArrowDownUp className="h-4 w-4 text-[#f5c518]" />
              <span>{sortOrder === 'desc' ? 'Убыв.' : 'Возр.'}</span>
            </button>
          </div>
        </div>
      </div>

      {error && (
        <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 p-4 text-sm text-rose-300">
          {error}
        </div>
      )}

      {loading ? (
        <div className="grid gap-5 sm:grid-cols-2 md:grid-cols-3 xl:grid-cols-4">
          {Array.from({ length: 8 }).map((_, idx) => (
            <div
              key={idx}
              className="h-[460px] animate-pulse rounded-xl border border-white/10 bg-[#131720] p-4"
            >
              <div className="mb-3 aspect-[3/4] rounded-lg bg-white/5" />
              <div className="mb-2 h-5 w-3/4 rounded bg-white/10" />
              <div className="h-4 w-1/2 rounded bg-white/5" />
            </div>
          ))}
        </div>
      ) : games.length === 0 ? (
        <div className="rounded-xl border border-dashed border-white/15 bg-[#131720] p-12 text-center">
          <p className="text-base font-medium text-slate-200">Игры не найдены</p>
          <p className="mt-1 text-sm text-slate-400">
            Попробуйте изменить поисковый запрос, фильтр платформы или запустите краулер на вкладке «Мониторинг».
          </p>
        </div>
      ) : (
        <div className="grid gap-5 sm:grid-cols-2 md:grid-cols-3 xl:grid-cols-4">
          {games.map((game) => {
            const summarySources = [
              { label: 'Критики', ok: game.critic_summary_status === 'ok' },
              { label: 'Игроки', ok: game.user_summary_status === 'ok' },
              { label: 'YouTube', ok: game.youtube_summary_status === 'ok' },
            ]

            return (
              <Link
                key={game.id}
                to={`/games/${game.slug}`}
                className="group flex flex-col overflow-hidden rounded-xl border border-white/10 bg-[#131720] transition-colors hover:border-[#f5c518]/50"
              >
                <div className="relative aspect-[3/4] w-full overflow-hidden bg-[#0e1118]">
                  <GameCover
                    src={game.cover_url ? `/api/games/${encodeURIComponent(game.slug)}/cover` : null}
                    title={game.title}
                    className="h-full w-full transition-transform duration-300 group-hover:scale-[1.03]"
                  />
                </div>

                <div className="flex flex-1 flex-col p-4">
                  <h2 className="line-clamp-2 text-base font-semibold leading-snug text-white group-hover:text-[#f5c518]">
                    {game.title}
                  </h2>

                  <p className="mt-1.5 font-mono text-xs tabular-nums text-slate-400">
                    {formatReleaseDate(game.release_date)}
                    {game.developer ? (
                      <span className="font-sans text-slate-500"> · {game.developer}</span>
                    ) : null}
                  </p>

                  {game.platforms.length > 0 && (
                    <div className="mt-3 flex flex-wrap gap-1.5">
                      {game.platforms.slice(0, 3).map((p) => (
                        <span
                          key={p.platform_slug}
                          className="rounded border border-white/10 bg-white/[0.04] px-2 py-0.5 text-[11px] font-medium text-slate-300"
                        >
                          {p.platform_name}
                        </span>
                      ))}
                      {game.platforms.length > 3 && (
                        <span className="rounded border border-white/10 bg-white/[0.04] px-2 py-0.5 font-mono text-[11px] text-slate-400">
                          +{game.platforms.length - 3}
                        </span>
                      )}
                    </div>
                  )}

                  {/* Compact AI summary indicators inside card */}
                  <div className="mt-3 flex flex-wrap items-center gap-1.5">
                    {summarySources.map((src) => (
                      <span
                        key={src.label}
                        className={`inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[10px] font-medium ${
                          src.ok
                            ? 'border border-emerald-500/25 bg-emerald-500/10 text-emerald-300'
                            : 'border border-white/5 bg-white/[0.03] text-slate-500'
                        }`}
                      >
                        <span
                          className={`h-1.5 w-1.5 rounded-full ${
                            src.ok ? 'bg-emerald-400' : 'bg-slate-600'
                          }`}
                        />
                        {src.label}
                      </span>
                    ))}
                  </div>

                  <div className="mt-4 flex items-center justify-between gap-2 border-t border-white/10 pt-3">
                    <ScoreBadge kind="metascore" value={game.max_metascore} size="sm" showLabel />
                    <ScoreBadge
                      kind="userscore"
                      value={game.max_userscore}
                      size="sm"
                      showLabel
                      labelPosition="left"
                    />
                  </div>
                </div>
              </Link>
            )
          })}
        </div>
      )}

      {/* Pagination */}
      {totalPages > 1 && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-white/10 bg-[#131720] px-4 py-3">
          <span className="font-mono text-sm tabular-nums text-slate-400">
            Страница <strong className="text-white">{page}</strong> из{' '}
            <strong className="text-white">{totalPages}</strong>
          </span>

          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={page <= 1}
              onClick={() => updateParam({ page: page - 1 > 1 ? String(page - 1) : null })}
              className="inline-flex h-9 items-center gap-1 rounded-lg border border-white/10 bg-[#0e1118] px-3 text-sm font-medium text-slate-200 transition-colors hover:bg-white/5 disabled:cursor-not-allowed disabled:opacity-40"
            >
              <ChevronLeft className="h-4 w-4" />
              Назад
            </button>
            <button
              type="button"
              disabled={page >= totalPages}
              onClick={() => updateParam({ page: String(page + 1) })}
              className="inline-flex h-9 items-center gap-1 rounded-lg border border-white/10 bg-[#0e1118] px-3 text-sm font-medium text-slate-200 transition-colors hover:bg-white/5 disabled:cursor-not-allowed disabled:opacity-40"
            >
              Вперёд
              <ChevronRight className="h-4 w-4" />
            </button>
          </div>
        </div>
      )}
    </div>
  )
}
