import {
  ArrowLeft,
  Calendar,
  ExternalLink,
  Eye,
  Film,
  MessageSquare,
  Newspaper,
  Sparkles,
  Users,
  Youtube,
} from 'lucide-react'
import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { fetchGameDetail } from '../api/client'
import { AISummaryCard } from '../components/AISummaryCard'
import { GameCover } from '../components/GameCover'
import { ScoreBadge } from '../components/ScoreBadge'
import type { GameDetail } from '../types/api'
import { formatReleaseDate, formatViews } from '../utils/format'

export function GameDetailPage() {
  const { slug } = useParams<{ slug: string }>()
  const navigate = useNavigate()
  const [game, setGame] = useState<GameDetail | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    window.scrollTo({ top: 0, behavior: 'instant' })
  }, [slug])

  useEffect(() => {
    if (!slug) return
    const controller = new AbortController()
    setLoading(true)
    setError(null)

    fetchGameDetail(slug, controller.signal)
      .then((data) => {
        setGame(data)
        setLoading(false)
      })
      .catch((err: unknown) => {
        if (err instanceof DOMException && err.name === 'AbortError') return
        setError(err instanceof Error ? err.message : 'Не удалось загрузить страницу игры')
        setLoading(false)
      })

    return () => controller.abort()
  }, [slug])

  const handleBack = () => {
    if (window.history.length > 1) {
      navigate(-1)
    } else {
      navigate('/')
    }
  }

  if (loading) {
    return (
      <div className="space-y-6">
        <div className="h-8 w-36 animate-pulse rounded-lg bg-slate-200" />
        <div className="h-72 animate-pulse rounded-2xl border border-slate-200 bg-white" />
        <div className="grid gap-6 lg:grid-cols-3">
          <div className="h-64 animate-pulse rounded-2xl border border-slate-200 bg-white" />
          <div className="h-64 animate-pulse rounded-2xl border border-slate-200 bg-white" />
          <div className="h-64 animate-pulse rounded-2xl border border-slate-200 bg-white" />
        </div>
      </div>
    )
  }

  if (error || !game) {
    return (
      <div className="space-y-4">
        <button
          type="button"
          onClick={handleBack}
          className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3.5 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
        >
          <ArrowLeft className="h-4 w-4" />
          Назад к каталогу
        </button>
        <div className="rounded-2xl border border-rose-200 bg-rose-50 p-6 text-rose-700">
          {error ?? 'Игра не найдена'}
        </div>
      </div>
    )
  }

  return (
    <div className="space-y-8">
      <div>
        <button
          type="button"
          onClick={handleBack}
          className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3.5 py-2 text-sm font-medium text-slate-700 shadow-xs transition-colors hover:bg-slate-50"
        >
          <ArrowLeft className="h-4 w-4" />
          Назад
        </button>
      </div>

      {/* Hero Info */}
      <section className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-xs">
        <div className="grid gap-6 p-5 sm:p-6 lg:grid-cols-12">
          <div className="lg:col-span-4">
            <div className="aspect-[16/10] overflow-hidden rounded-xl bg-slate-900 shadow-sm lg:aspect-[4/3]">
              <GameCover
                src={game.cover_url ? `/api/games/${encodeURIComponent(game.slug)}/cover` : null}
                title={game.title}
                className="h-full w-full"
              />
            </div>
          </div>

          <div className="flex flex-col justify-between gap-4 lg:col-span-8">
            <div className="space-y-3">
              <div className="flex flex-wrap items-start justify-between gap-4">
                <div>
                  <h1 className="text-2xl font-bold tracking-tight text-slate-900 sm:text-3xl">
                    {game.title}
                  </h1>
                  <div className="mt-1.5 flex flex-wrap items-center gap-x-4 gap-y-1 text-sm text-slate-500">
                    {game.developer && (
                      <span>
                        Разработчик: <strong className="font-medium text-slate-700">{game.developer}</strong>
                      </span>
                    )}
                    <span className="inline-flex items-center gap-1">
                      <Calendar className="h-3.5 w-3.5" />
                      {formatReleaseDate(game.release_date)}
                    </span>
                  </div>
                </div>

                {game.video_url && (
                  <a
                    href={game.video_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-2 rounded-xl bg-slate-900 px-4 py-2 text-sm font-medium text-white shadow-xs transition-colors hover:bg-slate-800"
                  >
                    <Film className="h-4 w-4 text-amber-400" />
                    Трейлер / Видео
                    <ExternalLink className="h-3.5 w-3.5 opacity-80" />
                  </a>
                )}
              </div>

              {game.genres.length > 0 && (
                <div className="flex flex-wrap gap-1.5">
                  {game.genres.map((genre) => (
                    <span
                      key={genre}
                      className="rounded-full bg-slate-100 px-2.5 py-0.5 text-xs font-medium text-slate-700"
                    >
                      {genre}
                    </span>
                  ))}
                </div>
              )}

              {game.description ? (
                <p className="text-sm leading-relaxed text-slate-600 sm:text-base">
                  {game.description}
                </p>
              ) : (
                <p className="text-sm italic text-slate-400">Описание отсутствует.</p>
              )}
            </div>

            <div className="flex flex-wrap items-center gap-6 border-t border-slate-100 pt-4">
              <ScoreBadge kind="metascore" value={game.max_metascore} size="lg" showLabel />
              <ScoreBadge kind="userscore" value={game.max_userscore} size="lg" showLabel />
            </div>
          </div>
        </div>

        {/* Per-platform scores */}
        {game.platforms.length > 0 && (
          <div className="border-t border-slate-100 bg-slate-50/70 px-5 py-4 sm:px-6">
            <h2 className="mb-3 text-xs font-semibold uppercase tracking-wider text-slate-500">
              Оценки по платформам
            </h2>
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
              {game.platforms.map((p) => (
                <div
                  key={p.platform_slug}
                  className="flex items-center justify-between rounded-xl border border-slate-200 bg-white px-3.5 py-2.5"
                >
                  <span className="text-sm font-medium text-slate-800">{p.platform_name}</span>
                  <div className="flex items-center gap-2">
                    <ScoreBadge kind="metascore" value={p.metascore} size="sm" />
                    <ScoreBadge kind="userscore" value={p.userscore} size="sm" />
                  </div>
                </div>
              ))}
            </div>
          </div>
        )}
      </section>

      {/* Three AI Summary Blocks */}
      <div className="space-y-4">
        <div className="flex items-center gap-2">
          <Sparkles className="h-5 w-5 text-amber-500" />
          <h2 className="text-xl font-bold tracking-tight text-slate-900">AI-резюме</h2>
        </div>

        <div className="grid gap-5 lg:grid-cols-1">
          <AISummaryCard
            title="Критики"
            subtitle="Профессиональные обзоры Metacritic"
            icon={<Newspaper className="h-5 w-5 text-slate-800" />}
            accentClass="bg-slate-100"
            status={game.critic_summary_status}
            summaryData={game.critic_summary}
            metaBadges={
              <span className="inline-flex items-center gap-1 rounded-full bg-slate-100 px-2.5 py-1 text-xs font-medium text-slate-600">
                <MessageSquare className="h-3.5 w-3.5" />
                {game.critic_reviews_count} отзывов
              </span>
            }
          />

          <AISummaryCard
            title="Игроки"
            subtitle="Пользовательские отзывы Metacritic"
            icon={<Users className="h-5 w-5 text-emerald-600" />}
            accentClass="bg-emerald-50"
            status={game.user_summary_status}
            summaryData={game.user_summary}
            metaBadges={
              <span className="inline-flex items-center gap-1 rounded-full bg-slate-100 px-2.5 py-1 text-xs font-medium text-slate-600">
                <MessageSquare className="h-3.5 w-3.5" />
                {game.user_reviews_count} отзывов
              </span>
            }
          />

          <AISummaryCard
            title="YouTube-летсплей"
            subtitle="Анализ транскрипта живого прохождения"
            icon={<Youtube className="h-5 w-5 text-rose-600" />}
            accentClass="bg-rose-50"
            status={game.youtube_summary_status}
            summaryData={game.youtube_summary}
            metaBadges={
              <>
                {game.youtube_video_views !== null && game.youtube_video_views !== undefined && (
                  <span className="inline-flex items-center gap-1 rounded-full bg-slate-100 px-2.5 py-1 text-xs font-medium text-slate-600">
                    <Eye className="h-3.5 w-3.5" />
                    {formatViews(game.youtube_video_views)} просм.
                  </span>
                )}
                {game.youtube_video_url && (
                  <a
                    href={game.youtube_video_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    title={game.youtube_video_title ?? 'Открыть ролик на YouTube'}
                    className="inline-flex max-w-xs items-center gap-1 truncate rounded-full bg-rose-50 px-2.5 py-1 text-xs font-medium text-rose-700 transition-colors hover:bg-rose-100"
                  >
                    <Youtube className="h-3.5 w-3.5 shrink-0" />
                    <span className="truncate">
                      {game.youtube_video_title || 'Смотреть на YouTube'}
                    </span>
                    <ExternalLink className="h-3 w-3 shrink-0" />
                  </a>
                )}
              </>
            }
          />
        </div>
      </div>

      {/* Similar Games */}
      <section className="space-y-4">
        <h2 className="text-xl font-bold tracking-tight text-slate-900">Похожие игры</h2>
        {game.similar_games.length === 0 ? (
          <div className="rounded-2xl border border-dashed border-slate-300 bg-white p-6 text-sm text-slate-500">
            Похожие игры пока не найдены.
          </div>
        ) : (
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
            {game.similar_games.map((sim) => (
              <Link
                key={sim.id}
                to={`/games/${sim.slug}`}
                onClick={() => window.scrollTo({ top: 0, behavior: 'instant' })}
                className="group flex flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-xs transition-all hover:-translate-y-0.5 hover:border-slate-400 hover:shadow-md"
              >
                <div className="relative aspect-[16/10] w-full overflow-hidden bg-slate-900">
                  <GameCover
                    src={sim.cover_url ? `/api/games/${encodeURIComponent(sim.slug)}/cover` : null}
                    title={sim.title}
                    className="h-full w-full transition-transform duration-300 group-hover:scale-105"
                  />
                  <span className="absolute top-2 right-2 rounded-full bg-slate-950/80 px-2 py-0.5 text-[10px] font-medium text-slate-200 backdrop-blur-xs">
                    {sim.match_method === 'pgvector' ? 'AI-вектор' : 'Метаданные'} ·{' '}
                    {Math.round(sim.score * 100)}%
                  </span>
                </div>

                <div className="flex flex-1 flex-col p-3.5">
                  <h3 className="line-clamp-2 text-sm font-semibold text-slate-900 group-hover:text-slate-950">
                    {sim.title}
                  </h3>
                  <p className="mt-1 text-xs text-slate-500">
                    {formatReleaseDate(sim.release_date)}
                  </p>
                  <div className="mt-auto flex items-center justify-between pt-3">
                    <ScoreBadge kind="metascore" value={sim.max_metascore} size="sm" />
                    <ScoreBadge kind="userscore" value={sim.max_userscore} size="sm" />
                  </div>
                </div>
              </Link>
            ))}
          </div>
        )}
      </section>
    </div>
  )
}
