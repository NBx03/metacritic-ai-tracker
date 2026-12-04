export interface PlatformScore {
  platform_name: string
  platform_slug: string
  metascore: number | null
  userscore: string | number | null
}

export interface GameListItem {
  id: number
  slug: string
  title: string
  cover_url: string | null
  developer: string | null
  genres: string[]
  release_date: string | null
  max_metascore: number | null
  max_userscore: string | number | null
  critic_summary_status: string
  user_summary_status: string
  youtube_summary_status: string
  platforms: PlatformScore[]
}

export interface GameListResponse {
  items: GameListItem[]
  total: number
  page: number
  page_size: number
}

export interface PlatformFilterItem {
  platform_slug: string
  platform_name: string
  games_count: number
}

export interface SimilarGame {
  id: number
  slug: string
  title: string
  cover_url: string | null
  developer: string | null
  genres: string[]
  release_date: string | null
  max_metascore: number | null
  max_userscore: string | number | null
  score: number
  match_method: 'pgvector' | 'trgm_metadata'
}

export interface ReviewSummaryPayload {
  likes?: string[]
  dislikes?: string[]
  summary?: string
  provider?: string | null
  model?: string | null
  status?: string
}

export interface GameDetail {
  id: number
  slug: string
  title: string
  cover_url: string | null
  developer: string | null
  genres: string[]
  description: string | null
  release_date: string | null
  video_url: string | null
  max_metascore: number | null
  max_userscore: string | number | null
  critic_summary: ReviewSummaryPayload | null
  critic_reviews_count: number
  critic_summary_status: string
  user_summary: ReviewSummaryPayload | null
  user_reviews_count: number
  user_summary_status: string
  youtube_summary: ReviewSummaryPayload | null
  youtube_summary_status: string
  youtube_video_url: string | null
  youtube_video_title: string | null
  youtube_video_views: number | null
  last_processed_date: string | null
  created_at: string
  updated_at: string
  platforms: PlatformScore[]
  similar_games: SimilarGame[]
}

export type WorkerState = 'idle' | 'working'
export type LogLevel = 'info' | 'warning' | 'error'

export interface WorkerSlotStatus {
  slot: string
  state: WorkerState
  game_slug: string | null
  game_title: string | null
  stage: string | null
  updated_at: string
}

export interface CrawlCounters {
  discovered: number
  queued: number
  processed: number
  failed: number
  llm_cache_hits: number
  llm_calls: number
  youtube_skipped: number
  youtube_fetched: number
  embeddings_updated: number
}

export interface MonitorLogEntry {
  id: number
  timestamp: string
  level: LogLevel
  message: string
  slot: string | null
  game_slug: string | null
  stage: string | null
}

export interface CrawlMonitorSnapshot {
  is_running: boolean
  run_id: number | null
  trigger: string | null
  mode: string | null
  crawl_date: string | null
  current_page: number
  started_at: string | null
  finished_at: string | null
  last_status: string | null
  last_error: string | null
  counters: CrawlCounters
  workers: WorkerSlotStatus[]
  logs: MonitorLogEntry[]
}

export interface CrawlRun {
  id: number
  status: string
  trigger: string
  mode: string | null
  games_discovered: number
  games_processed: number
  games_failed: number
  error_message: string | null
  started_at: string
  finished_at: string | null
}

export interface CooldownStatus {
  active: boolean
  retry_after_seconds: number
}

export interface CrawlerStatusResponse {
  monitor: CrawlMonitorSnapshot
  recent_runs: CrawlRun[]
  cooldown: CooldownStatus
  next_scheduled_run_at: string | null
}

export interface CrawlerTriggerResponse {
  status: 'accepted'
  message: string
  limit: number
}

export type SortBy = 'metascore' | 'userscore' | 'release_date'
export type SortOrder = 'desc' | 'asc'
