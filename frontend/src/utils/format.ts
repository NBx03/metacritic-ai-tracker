export function parseNumericScore(value: string | number | null | undefined): number | null {
  if (value === null || value === undefined || value === '') {
    return null
  }
  const num = typeof value === 'number' ? value : Number.parseFloat(value)
  return Number.isFinite(num) ? num : null
}

export function getMetascoreBadgeClass(score: number | null | undefined): string {
  if (score === null || score === undefined) {
    return 'bg-[#1e2433] text-slate-400 border border-white/10'
  }
  if (score >= 75) {
    return 'bg-emerald-500 text-slate-950'
  }
  if (score >= 50) {
    return 'bg-[#f5c518] text-slate-950'
  }
  return 'bg-rose-500 text-white'
}

export function getUserscoreBadgeClass(score: string | number | null | undefined): string {
  const num = parseNumericScore(score)
  if (num === null) {
    return 'bg-[#1e2433] text-slate-400 border border-white/10'
  }
  if (num >= 7.5) {
    return 'bg-emerald-500 text-slate-950'
  }
  if (num >= 5.0) {
    return 'bg-[#f5c518] text-slate-950'
  }
  return 'bg-rose-500 text-white'
}

export function formatUserscore(score: string | number | null | undefined): string {
  const num = parseNumericScore(score)
  return num === null ? 'tbd' : num.toFixed(1)
}

export function formatMetascore(score: number | null | undefined): string {
  return score === null || score === undefined ? 'tbd' : String(score)
}

export function formatReleaseDate(dateStr: string | null | undefined): string {
  if (!dateStr) return 'Дата не указана'
  const parsed = new Date(`${dateStr}T00:00:00`)
  if (Number.isNaN(parsed.getTime())) return dateStr
  return new Intl.DateTimeFormat('ru-RU', {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
  }).format(parsed)
}

export function formatDateTime(isoStr: string | null | undefined): string {
  if (!isoStr) return '—'
  const parsed = new Date(isoStr)
  if (Number.isNaN(parsed.getTime())) return isoStr
  return new Intl.DateTimeFormat('ru-RU', {
    day: '2-digit',
    month: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  }).format(parsed)
}

export function formatTimeOnly(isoStr: string | null | undefined): string {
  if (!isoStr) return '—'
  const parsed = new Date(isoStr)
  if (Number.isNaN(parsed.getTime())) return isoStr
  return new Intl.DateTimeFormat('ru-RU', {
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  }).format(parsed)
}

export function formatViews(views: number | null | undefined): string {
  if (views === null || views === undefined) return ''
  return new Intl.NumberFormat('ru-RU').format(views)
}

export function formatDuration(startedAt: string | null, finishedAt: string | null): string {
  if (!startedAt || !finishedAt) return '—'
  const start = new Date(startedAt).getTime()
  const end = new Date(finishedAt).getTime()
  if (Number.isNaN(start) || Number.isNaN(end) || end < start) return '—'
  const totalSec = Math.round((end - start) / 1000)
  if (totalSec < 60) return `${totalSec} с`
  const mins = Math.floor(totalSec / 60)
  const secs = totalSec % 60
  return `${mins} м ${secs} с`
}
