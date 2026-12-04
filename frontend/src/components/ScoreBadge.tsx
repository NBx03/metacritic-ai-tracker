import {
  formatMetascore,
  formatUserscore,
  getMetascoreBadgeClass,
  getUserscoreBadgeClass,
} from '../utils/format'

interface ScoreBadgeProps {
  kind: 'metascore' | 'userscore'
  value: number | string | null | undefined
  size?: 'sm' | 'md' | 'lg'
  showLabel?: boolean
}

export function ScoreBadge({
  kind,
  value,
  size = 'md',
  showLabel = false,
}: ScoreBadgeProps) {
  const isMeta = kind === 'metascore'
  const text = isMeta
    ? formatMetascore(typeof value === 'number' ? value : null)
    : formatUserscore(value)
  const colorClass = isMeta
    ? getMetascoreBadgeClass(typeof value === 'number' ? value : null)
    : getUserscoreBadgeClass(value)

  const sizeClass = {
    sm: 'h-7 min-w-7 px-1.5 text-xs',
    md: 'h-9 min-w-9 px-2 text-sm',
    lg: 'h-12 min-w-12 px-3 text-lg',
  }[size]

  const shapeClass = isMeta ? 'rounded-md' : 'rounded-full'

  return (
    <div className="inline-flex items-center gap-2">
      <span
        className={`inline-flex items-center justify-center font-bold tracking-tight shadow-xs ${sizeClass} ${shapeClass} ${colorClass}`}
        title={isMeta ? 'Metascore (критики)' : 'Userscore (игроки)'}
      >
        {text}
      </span>
      {showLabel && (
        <span className="text-xs font-medium text-slate-500">
          {isMeta ? 'Metascore' : 'User Score'}
        </span>
      )}
    </div>
  )
}
