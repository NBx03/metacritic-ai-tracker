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
        <div className="h-9 w-28 animate-pulse rounded-lg bg-white/10" />
        <div className="h-80 animate-pulse rounded-xl border border-white/10 bg-[#131720]" />
        <div className="grid gap-5">
          <div className="h-56 animate-pulse rounded-xl border border-white/10 bg-[#131720]" />
          <div className="h-56 animate-pulse rounded-xl border border-white/10 bg-[#131720]" />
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
          className="inline-flex h-9 items-center gap-1.5 rounded-lg border border-white/10 bg-[#131720] px-3.5 text-sm font-medium text-slate-200 hover:bg-white/5"
        >
          <ArrowLeft className="h-4 w-4" />
          Назад к каталогу
        </button>
        <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 p-6 text-rose-300">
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
          className="inline-flex h-9 items-center gap-1.5 rounded-lg border border-white/10 bg-[#131720] px-3.5 text-sm font-medium text-slate-200 transition-colors hover:border-white/20 hover:bg-white/5"
        >
          <ArrowLeft className="h-4 w-4" />
          Назад
        </button>
      </div>

      {/* Hero Info */}
      <section className="overflow-hidden rounded-xl border border-white/10 bg-[#131720]">
        <div className="grid gap-6 p-5 sm:p-6 lg:grid-cols-12">
          <div className="lg:col-span-3">
            <div className="aspect-[3/4] overflow-hidden rounded-lg border border-white/10 bg-[#0e1118]">
              <GameCover
                src={game.cover_url ? `/api/games/${encodeURIComponent(game.slug)}/cover` : null}
                title={game.title}
                className="h-full w-full"
              />
            </div>
          </div>

          <div className="flex flex-col justify-between gap-5 lg:col-span-9">
            <div className="space-y-4">
              <div className="flex flex-wrap items-start justify-between gap-4">
                <div>
                  <h1 className="text-2xl font-bold tracking-tight text-white sm:text-3xl">
                    {game.title}
                  </h1>
                  <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-sm text-slate-400">
                    {game.developer && (
                      <span>
                        Разработчик:{' '}
                        <strong className="font-medium text-slate-200">{game.developer}</strong>
                      </span>
                    )}
                    <span className="inline-flex items-center gap-1.5 font-mono text-xs tabular-nums text-slate-300">
                      <Calendar className="h-3.5 w-3.5 text-[#f5c518]" />
                      {formatReleaseDate(game.release_date)}
                    </span>
                  </div>
                </div>

                {game.video_url && (
                  <a
                    href={game.video_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex h-10 items-center gap-2 rounded-lg bg-[#f5c518] px-4 text-sm font-semibold text-[#0b0d12] transition-colors hover:bg-[#ffd43b]"
                  >
                    <Film className="h-4 w-4" />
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
                      className="rounded-md border border-white/10 bg-white/[0.04] px-2.5 py-0.5 text-xs font-medium text-slate-300"
                    >
                      {genre}
                    </span>
                  ))}
                </div>
              )}

              {game.description ? (
                <p className="text-sm leading-relaxed text-slate-300 sm:text-base">
                  {game.description}
                </p>
              ) : (
                <p className="text-sm italic text-slate-500">Описание отсутствует.</p>
              )}
            </div>

            <div className="flex flex-wrap items-center gap-6 border-t border-white/10 pt-4">
              <ScoreBadge kind="metascore" value={game.max_metascore} size="lg" showLabel />
              <ScoreBadge kind="userscore" value={game.max_userscore} size="lg" showLabel />
            </div>
          </div>
        </div>

        {/* Per-platform scores */}
        {game.platforms.length > 0 && (
          <div className="border-t border-white/10 bg-[#0e1118] px-5 py-4 sm:px-6">
            <h2 className="mb-3 text-xs font-semibold uppercase tracking-wider text-slate-400">
              Оценки по платформам
            </h2>
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
              {game.platforms.map((p) => (
                <div
                  key={p.platform_slug}
                  className="flex items-center justify-between rounded-lg border border-white/10 bg-[#131720] px-3.5 py-2.5"
                >
                  <span className="text-sm font-medium text-slate-200">{p.platform_name}</span>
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
          <Sparkles className="h-5 w-5 text-[#f5c518]" />
          <h2 className="text-xl font-bold tracking-tight text-white">AI-резюме</h2>
        </div>

        <div className="grid gap-5">
          <AISummaryCard
            title="Критики"
            subtitle="Профессиональные обзоры Metacritic"
            icon={<Newspaper className="h-5 w-5 text-[#f5c518]" />}
            accentClass="bg-[#f5c518]/10"
            status={game.critic_summary_status}
            summaryData={game.critic_summary}
            metaBadges={
              <span className="inline-flex items-center gap-1 rounded-full border border-white/10 bg-white/5 px-2.5 py-1 font-mono text-xs font-medium tabular-nums text-slate-300">
                <MessageSquare className="h-3.5 w-3.5 text-slate-400" />
                {game.critic_reviews_count} отзывов
              </span>
            }
          />

          <AISummaryCard
            title="Игроки"
            subtitle="Пользовательские отзывы Metacritic"
            icon={<Users className="h-5 w-5 text-emerald-400" />}
            accentClass="bg-emerald-500/10"
            status={game.user_summary_status}
            summaryData={game.user_summary}
            metaBadges={
              <span className="inline-flex items-center gap-1 rounded-full border border-white/10 bg-white/5 px-2.5 py-1 font-mono text-xs font-medium tabular-nums text-slate-300">
                <MessageSquare className="h-3.5 w-3.5 text-slate-400" />
                {game.user_reviews_count} отзывов
              </span>
            }
          />

          <AISummaryCard
            title="YouTube-летсплей"
            subtitle="Анализ транскрипта живого прохождения"
            icon={<Youtube className="h-5 w-5 text-rose-400" />}
            accentClass="bg-rose-500/10"
            status={game.youtube_summary_status}
            summaryData={game.youtube_summary}
            metaBadges={
              <>
                {game.youtube_video_views !== null && game.youtube_video_views !== undefined && (
                  <span className="inline-flex items-center gap-1 rounded-full border border-white/10 bg-white/5 px-2.5 py-1 font-mono text-xs font-medium tabular-nums text-slate-300">
                    <Eye className="h-3.5 w-3.5 text-slate-400" />
                    {formatViews(game.youtube_video_views)} просм.
                  </span>
                )}
                {game.youtube_video_url && (
                  <a
                    href={game.youtube_video_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    title={game.youtube_video_title ?? 'Открыть ролик на YouTube'}
                    className="inline-flex max-w-xs items-center gap-1.5 truncate rounded-full border border-rose-500/30 bg-rose-500/10 px-2.5 py-1 text-xs font-medium text-rose-300 transition-colors hover:bg-rose-500/20"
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
        <h2 className="text-xl font-bold tracking-tight text-white">Похожие игры</h2>
        {game.similar_games.length === 0 ? (
          <div className="rounded-xl border border-dashed border-white/15 bg-[#131720] p-6 text-sm text-slate-400">
            Похожие игры пока не найдены.
          </div>
        ) : (
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
            {game.similar_games.map((sim) => (
              <Link
                key={sim.id}
                to={`/games/${sim.slug}`}
                onClick={() => window.scrollTo({ top: 0, behavior: 'instant' })}
                className="group flex flex-col overflow-hidden rounded-xl border border-white/10 bg-[#131720] transition-colors hover:border-[#f5c518]/50"
              >
                <div className="relative aspect-[3/4] w-full overflow-hidden bg-[#0e1118]">
                  <GameCover
                    src={sim.cover_url ? `/api/games/${encodeURIComponent(sim.slug)}/cover` : null}
                    title={sim.title}
                    className="h-full w-full transition-transform duration-300 group-hover:scale-[1.03]"
                  />
                  <span className="absolute top-2 right-2 rounded border border-white/15 bg-[#0b0d12]/85 px-2 py-0.5 font-mono text-[10px] font-medium tabular-nums text-slate-200 backdrop-blur-xs">
                    {sim.match_method === 'pgvector' ? 'AI-вектор' : 'Метаданные'} ·{' '}
                    {Math.round(sim.score * 100)}%
                  </span>
                </div>

                <div className="flex flex-1 flex-col p-3.5">
                  <h3 className="line-clamp-2 text-sm font-semibold text-white group-hover:text-[#f5c518]">
                    {sim.title}
                  </h3>
                  <p className="mt-1 font-mono text-xs tabular-nums text-slate-400">
                    {formatReleaseDate(sim.release_date)}
                  </p>
                  <div className="mt-auto flex items-center justify-between border-t border-white/10 pt-3 mt-3">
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
