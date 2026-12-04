import { Activity, Gamepad2, Radio } from 'lucide-react'
import { Link, NavLink } from 'react-router-dom'
import { useCrawler } from '../context/CrawlerContext'

export function Navbar() {
  const { snapshot, connectionState } = useCrawler()
  const isRunning = snapshot?.is_running ?? false
  const processed = snapshot?.counters.processed ?? 0
  const queued = snapshot?.counters.queued ?? 0

  const navLinkClass = ({ isActive }: { isActive: boolean }) =>
    `inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-sm font-medium transition-colors ${
      isActive
        ? 'bg-slate-800 text-white'
        : 'text-slate-300 hover:bg-slate-800/60 hover:text-white'
    }`

  return (
    <header className="sticky top-0 z-30 border-b border-slate-800 bg-slate-950/95 text-slate-100 backdrop-blur">
      <div className="mx-auto flex max-w-7xl items-center justify-between gap-4 px-4 py-3 sm:px-6">
        <div className="flex items-center gap-6">
          <Link to="/" className="flex items-center gap-2.5 text-white">
            <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-amber-400 text-slate-950 shadow-sm">
              <Gamepad2 className="h-5 w-5" />
            </span>
            <span className="text-base font-semibold tracking-tight sm:text-lg">
              Metacritic <span className="text-amber-400">AI Tracker</span>
            </span>
          </Link>

          <nav className="flex items-center gap-1">
            <NavLink to="/" end className={navLinkClass}>
              Каталог
            </NavLink>
            <NavLink to="/monitor" className={navLinkClass}>
              <Activity className="h-4 w-4" />
              Мониторинг
            </NavLink>
          </nav>
        </div>

        <Link
          to="/monitor"
          className="inline-flex items-center gap-2 rounded-full border border-slate-800 bg-slate-900 px-3 py-1.5 text-xs font-medium text-slate-200 transition-colors hover:border-slate-700 hover:bg-slate-800"
          title="Перейти к мониторингу краулера"
        >
          <span className="relative flex h-2.5 w-2.5">
            {isRunning && (
              <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-emerald-400 opacity-75" />
            )}
            <span
              className={`relative inline-flex h-2.5 w-2.5 rounded-full ${
                isRunning
                  ? 'bg-emerald-400'
                  : connectionState === 'open'
                    ? 'bg-slate-400'
                    : 'bg-amber-400'
              }`}
            />
          </span>

          {isRunning ? (
            <span className="text-emerald-300">
              Сбор данных{queued > 0 ? `: ${processed}/${queued}` : '...'}
            </span>
          ) : connectionState === 'open' ? (
            <span className="flex items-center gap-1 text-slate-300">
              <Radio className="h-3.5 w-3.5 text-emerald-400" />
              <span className="hidden sm:inline">Краулер:</span> ожидание
            </span>
          ) : (
            <span className="text-amber-300">SSE переподключение…</span>
          )}
        </Link>
      </div>
    </header>
  )
}
