import { Gamepad2 } from 'lucide-react'
import { useState } from 'react'

interface GameCoverProps {
  src: string | null | undefined
  title: string
  className?: string
}

export function GameCover({ src, title, className = '' }: GameCoverProps) {
  const [failedSrc, setFailedSrc] = useState<string | null>(null)
  const hasValidImage = Boolean(src) && failedSrc !== src

  if (hasValidImage && src) {
    return (
      <img
        src={src}
        alt={title}
        loading="lazy"
        onError={() => setFailedSrc(src)}
        className={`object-cover object-top ${className}`}
      />
    )
  }

  return (
    <div
      className={`flex flex-col items-center justify-center bg-gradient-to-b from-[#181d29] to-[#0e1118] p-4 text-center text-slate-400 ${className}`}
      aria-label={`Нет обложки для ${title}`}
    >
      <Gamepad2 className="mb-2 h-8 w-8 text-[#f5c518]/70" />
      <span className="line-clamp-2 text-xs font-medium text-slate-400">{title}</span>
    </div>
  )
}
