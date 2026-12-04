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
  labelPosition?: 'right' | 'left'
}

export function ScoreBadge({
  kind,
  value,
  size = 'md',
  showLabel = false,
  labelPosition = 'right',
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
  const labelText = isMeta ? 'Metascore' : 'Userscore'

  return (
    <div className="inline-flex items-center gap-2">
      {showLabel && labelPosition === 'left' && (
        <span className="text-[11px] font-medium uppercase tracking-wider text-slate-400">
          {labelText}
        </span>
      )}
      <span
        className={`inline-flex items-center justify-center font-mono font-bold tabular-nums tracking-tight ${sizeClass} ${shapeClass} ${colorClass}`}
        title={isMeta ? 'Metascore (критики)' : 'Userscore (игроки)'}
      >
        {text}
      </span>
      {showLabel && labelPosition === 'right' && (
        <span className="text-xs font-medium text-slate-400">{labelText}</span>
      )}
    </div>
  )
}
