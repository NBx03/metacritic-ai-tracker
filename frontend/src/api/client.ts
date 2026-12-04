import type {
  CrawlerStatusResponse,
  CrawlerTriggerResponse,
  GameDetail,
  GameListResponse,
  PlatformFilterItem,
  SortBy,
  SortOrder,
} from '../types/api'

export class ApiError extends Error {
  status: number
  retryAfterSeconds?: number

  constructor(message: string, status: number, retryAfterSeconds?: number) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.retryAfterSeconds = retryAfterSeconds
  }
}

async function parseError(response: Response): Promise<ApiError> {
  let detail = `HTTP ${response.status}`
  try {
    const body = (await response.json()) as { detail?: string }
    if (body?.detail) {
      detail = body.detail
    }
  } catch {
    // Ignore JSON parse failure on non-JSON error responses
  }

  const retryHeader = response.headers.get('Retry-After')
  const parsedRetry = retryHeader ? Number.parseInt(retryHeader, 10) : Number.NaN
  const retryAfterSeconds = Number.isFinite(parsedRetry) && parsedRetry > 0 ? parsedRetry : undefined

  return new ApiError(detail, response.status, retryAfterSeconds)
}

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, init)
  if (!response.ok) {
    throw await parseError(response)
  }
  return (await response.json()) as T
}

export interface ListGamesParams {
  q?: string
  platform?: string
  sort_by?: SortBy
  sort_order?: SortOrder
  page?: number
  page_size?: number
}

export function fetchGames(params: ListGamesParams, signal?: AbortSignal): Promise<GameListResponse> {
  const search = new URLSearchParams()
  if (params.q?.trim()) search.set('q', params.q.trim())
  if (params.platform?.trim()) search.set('platform', params.platform.trim())
  if (params.sort_by) search.set('sort_by', params.sort_by)
  if (params.sort_order) search.set('sort_order', params.sort_order)
  if (params.page && params.page > 1) search.set('page', String(params.page))
  if (params.page_size) search.set('page_size', String(params.page_size))

  const qs = search.toString()
  return requestJson<GameListResponse>(`/api/games${qs ? `?${qs}` : ''}`, { signal })
}

export function fetchPlatforms(signal?: AbortSignal): Promise<PlatformFilterItem[]> {
  return requestJson<PlatformFilterItem[]>('/api/platforms', { signal })
}

export function fetchGameDetail(slug: string, signal?: AbortSignal): Promise<GameDetail> {
  return requestJson<GameDetail>(`/api/games/${encodeURIComponent(slug)}`, { signal })
}

export function fetchCrawlerStatus(signal?: AbortSignal): Promise<CrawlerStatusResponse> {
  return requestJson<CrawlerStatusResponse>('/api/crawler/status', { signal })
}

export function triggerCrawlerRun(limit?: number): Promise<CrawlerTriggerResponse> {
  const qs = limit ? `?limit=${encodeURIComponent(String(limit))}` : ''
  return requestJson<CrawlerTriggerResponse>(`/api/crawler/run${qs}`, {
    method: 'POST',
  })
}
