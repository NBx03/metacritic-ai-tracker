import {
  ArrowDownUp,
  ChevronLeft,
  ChevronRight,
  Search,
  Sparkles,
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
  userscore: 'User Score',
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

  // Sync local search input when URL changes via browser Back/Forward
  useEffect(() => {
    setSearchInput(q)
  }, [q])

  // Debounce search input -> URL query param `q`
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

  // Load platform filter options
  useEffect(() => {
    const controller = new AbortController()
    fetchPlatforms(controller.signal)
      .then(setPlatforms)
      .catch(() => {
        // Non-critical if platforms fail to load
      })
    return () => controller.abort()
  }, [])

  // Load games list whenever URL query params change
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
      <div className="flex flex-col gap-4 rounded-2xl border border-slate-200 bg-white p-4 shadow-xs sm:p-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-xl font-bold tracking-tight text-slate-900 sm:text-2xl">
              Каталог игр
            </h1>
            <p className="text-sm text-slate-500">
              Оценки Metacritic и AI-выжимки из обзоров критиков, игроков и YouTube
            </p>
          </div>
          <div className="rounded-full bg-slate-100 px-3 py-1 text-xs font-medium text-slate-600">
            Найдено: {total}
          </div>
        </div>

        <div className="grid gap-3 md:grid-cols-12">
          {/* Search */}
          <div className="relative md:col-span-5">
            <Search className="pointer-events-none absolute top-1/2 left-3 h-4 w-4 -translate-y-1/2 text-slate-400" />
            <input
              type="text"
              value={searchInput}
              onChange={(e) => setSearchInput(e.target.value)}
              placeholder="Поиск по названию игры..."
              className="w-full rounded-xl border border-slate-200 bg-slate-50 py-2.5 pr-9 pl-9 text-sm text-slate-900 placeholder:text-slate-400 focus:border-slate-900 focus:bg-white focus:ring-2 focus:ring-slate-900/15 focus:outline-none"
            />
            {searchInput && (
              <button
                type="button"
                onClick={() => setSearchInput('')}
                className="absolute top-1/2 right-2.5 -translate-y-1/2 rounded-md p-1 text-slate-400 hover:bg-slate-200/70 hover:text-slate-600"
                aria-label="Очистить поиск"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            )}
          </div>

          {/* Platform filter */}
          <div className="md:col-span-3">
            <select
              value={platform}
              onChange={(e) =>
                updateParam({
                  platform: e.target.value || null,
                  page: null,
                })
              }
              aria-label="Фильтр по платформе"
              className="w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2.5 text-sm text-slate-900 focus:border-slate-900 focus:bg-white focus:ring-2 focus:ring-slate-900/15 focus:outline-none"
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
          <div className="flex gap-2 md:col-span-4">
            <select
              value={sortBy}
              onChange={(e) =>
                updateParam({
                  sort_by: e.target.value,
                  page: null,
                })
              }
              aria-label="Сортировка"
              className="w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2.5 text-sm text-slate-900 focus:border-slate-900 focus:bg-white focus:ring-2 focus:ring-slate-900/15 focus:outline-none"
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
              className="inline-flex shrink-0 items-center gap-1.5 rounded-xl border border-slate-200 bg-slate-50 px-3 py-2.5 text-sm font-medium text-slate-700 transition-colors hover:bg-slate-100"
              title={sortOrder === 'desc' ? 'По убыванию' : 'По возрастанию'}
            >
              <ArrowDownUp className="h-4 w-4 text-slate-500" />
              <span>{sortOrder === 'desc' ? 'Убыв.' : 'Возр.'}</span>
            </button>
          </div>
        </div>
      </div>

      {error && (
        <div className="rounded-2xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-700">
          {error}
        </div>
      )}

      {loading ? (
        <div className="grid gap-5 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
          {Array.from({ length: 8 }).map((_, idx) => (
            <div
              key={idx}
              className="h-80 animate-pulse rounded-2xl border border-slate-200 bg-white p-4"
            >
              <div className="mb-3 h-40 rounded-xl bg-slate-200" />
              <div className="mb-2 h-5 w-3/4 rounded bg-slate-200" />
              <div className="h-4 w-1/2 rounded bg-slate-100" />
            </div>
          ))}
        </div>
      ) : games.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-slate-300 bg-white p-12 text-center">
          <p className="text-base font-medium text-slate-700">Игры не найдены</p>
          <p className="mt-1 text-sm text-slate-500">
            Попробуйте изменить поисковый запрос, фильтр платформы или запустите краулер на вкладке «Мониторинг».
          </p>
        </div>
      ) : (
        <div className="grid gap-5 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
          {games.map((game) => {
            const readyCount = [
              game.critic_summary_status,
              game.user_summary_status,
              game.youtube_summary_status,
            ].filter((s) => s === 'ok').length

            return (
              <Link
                key={game.id}
                to={`/games/${game.slug}`}
                className="group flex flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-xs transition-all hover:-translate-y-0.5 hover:border-slate-400 hover:shadow-md"
              >
                <div className="relative aspect-[16/10] w-full overflow-hidden bg-slate-900">
                  <GameCover
                    src={game.cover_url ? `/api/games/${encodeURIComponent(game.slug)}/cover` : null}
                    title={game.title}
                    className="h-full w-full transition-transform duration-300 group-hover:scale-105"
                  />
                  {readyCount > 0 && (
                    <span className="absolute top-2.5 right-2.5 inline-flex items-center gap-1 rounded-full bg-slate-950/85 px-2 py-0.5 text-[11px] font-medium text-amber-300 backdrop-blur-xs">
                      <Sparkles className="h-3 w-3 text-amber-400" />
                      AI {readyCount}/3
                    </span>
                  )}
                </div>

                <div className="flex flex-1 flex-col p-4">
                  <h2 className="line-clamp-2 text-base font-semibold text-slate-900 group-hover:text-slate-950">
                    {game.title}
                  </h2>

                  <p className="mt-1 text-xs text-slate-500">
                    {formatReleaseDate(game.release_date)}
                    {game.developer ? ` · ${game.developer}` : ''}
                  </p>

                  {game.platforms.length > 0 && (
                    <div className="mt-3 flex flex-wrap gap-1.5">
                      {game.platforms.slice(0, 3).map((p) => (
                        <span
                          key={p.platform_slug}
                          className="rounded-md bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-600"
                        >
                          {p.platform_name}
                        </span>
                      ))}
                      {game.platforms.length > 3 && (
                        <span className="rounded-md bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-500">
                          +{game.platforms.length - 3}
                        </span>
                      )}
                    </div>
                  )}

                  <div className="mt-auto flex items-center justify-between border-t border-slate-100 pt-3 mt-4">
                    <ScoreBadge kind="metascore" value={game.max_metascore} size="sm" showLabel />
                    <ScoreBadge kind="userscore" value={game.max_userscore} size="sm" />
                  </div>
                </div>
              </Link>
            )
          })}
        </div>
      )}

      {/* Pagination */}
      {totalPages > 1 && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200 bg-white px-4 py-3 shadow-xs">
          <span className="text-sm text-slate-500">
            Страница <strong className="text-slate-900">{page}</strong> из{' '}
            <strong className="text-slate-900">{totalPages}</strong>
          </span>

          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={page <= 1}
              onClick={() => updateParam({ page: page - 1 > 1 ? String(page - 1) : null })}
              className="inline-flex items-center gap-1 rounded-xl border border-slate-200 px-3 py-1.5 text-sm font-medium text-slate-700 transition-colors hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-40"
            >
              <ChevronLeft className="h-4 w-4" />
              Назад
            </button>
            <button
              type="button"
              disabled={page >= totalPages}
              onClick={() => updateParam({ page: String(page + 1) })}
              className="inline-flex items-center gap-1 rounded-xl border border-slate-200 px-3 py-1.5 text-sm font-medium text-slate-700 transition-colors hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-40"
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
