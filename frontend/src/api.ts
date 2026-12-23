import type {
  Concept,
  HistoryStrip,
  PatternSummary,
  Profile,
  RecommendationPreview,
  Statistics,
  SyncStatus,
  Target,
  Timeline,
  TimelineProblem,
} from './types'

const API_BASE_URL = (
  import.meta.env.VITE_API_BASE_URL as string | undefined
)?.trim().replace(/\/+$/, '') ?? ''

function apiUrl(path: string): string {
  if (!API_BASE_URL) return path
  return `${API_BASE_URL}${path}`
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response
  try {
    response = await fetch(apiUrl(path), {
      ...init,
      headers: {
        Accept: 'application/json',
        ...(init?.body ? { 'Content-Type': 'application/json' } : {}),
        ...init?.headers,
      },
    })
  } catch (reason) {
    throw new Error(
      reason instanceof Error ? `Could not reach the local API: ${reason.message}` : 'Could not reach the local API.',
    )
  }
  const contentType = response.headers.get('content-type') ?? ''
  let payload: any = null
  let textBody = ''
  if (contentType.includes('application/json')) {
    payload = await response.json().catch(() => null)
  } else {
    textBody = await response.text().catch(() => '')
  }
  if (!response.ok) {
    const detail = payload?.detail
    const shortages = detail?.shortages as Record<
      string,
      { requested: number; available: number }
    > | undefined
    const shortageMessage = shortages
      ? Object.entries(shortages)
          .map(
            ([difficulty, counts]) =>
              `${difficulty}: ${Math.max(0, counts.requested - counts.available)} short`,
          )
          .join('; ')
      : ''
    const message =
      typeof detail === 'string'
        ? detail
        : typeof detail?.message === 'string'
          ? `${detail.message}${shortageMessage ? ` ${shortageMessage}.` : ''}`
          : textBody.trim()
            ? textBody.trim()
            : `Request failed (${response.status})`
    throw new Error(message)
  }
  if (payload === null) {
    throw new Error(`The local API returned an invalid ${contentType || 'non-JSON'} response (${response.status}).`)
  }
  return payload as T
}

export const api = {
  profile: () => request<Profile>('/api/profile'),
  saveProfile: (value: {
    username: string
    account_start_date: string | null
    timezone_name: string
  }) =>
    request<Profile>('/api/profile', {
      method: 'PUT',
      body: JSON.stringify(value),
    }),
  syncStatus: () => request<SyncStatus>('/api/sync/status'),
  startSync: () => request<{ status: string }>('/api/sync', { method: 'POST', body: '{}' }),
  statistics: () => request<Statistics>('/api/statistics'),
  historyStrip: () => request<HistoryStrip>('/api/history-strip'),
  timeline: (year: number) => request<Timeline>(`/api/timeline?year=${year}`),
  timelineDay: (day: string) =>
    request<{ date: string; timezone_name: string; problems: TimelineProblem[] }>(
      `/api/timeline/${day}`,
    ),
  concepts: () => request<Concept[]>('/api/concepts'),
  patterns: () =>
    request<{ patterns: PatternSummary[]; unlabelled_count: number }>('/api/patterns'),
  targets: () => request<Target[]>('/api/targets'),
  preview: (
    counts: Record<'easy_count' | 'medium_count' | 'hard_count', number>,
    concepts: string[],
    includePremium: boolean,
  ) => {
    const params = new URLSearchParams({
      easy_count: String(counts.easy_count),
      medium_count: String(counts.medium_count),
      hard_count: String(counts.hard_count),
      include_premium: String(includePremium),
    })
    concepts.forEach((concept) => params.append('concepts_selected', concept))
    return request<RecommendationPreview>(`/api/recommendations/preview?${params}`)
  },
  createTarget: (value: {
    easy_count: number
    medium_count: number
    hard_count: number
    concepts: string[]
    include_premium: boolean
  }) =>
    request<Target>('/api/targets', {
      method: 'POST',
      body: JSON.stringify(value),
    }),
  importHistory: (content: string, isCsv: boolean, historyComplete: boolean) =>
    request<{
      inserted_submissions: number
      total_submissions: number
      history_complete: boolean
      account_start_date: string | null
      account_start_date_source: string | null
    }>(`/api/import?history_complete=${historyComplete}`, {
      method: 'POST',
      headers: { 'Content-Type': isCsv ? 'text/csv' : 'application/json' },
      body: content,
    }),
  replace: (targetId: number, recommendationId: number) =>
    request<Target>(
      `/api/targets/${targetId}/recommendations/${recommendationId}/replace`,
      { method: 'POST' },
    ),
  dismiss: (targetId: number, recommendationId: number) =>
    request<{ status: string }>(
      `/api/targets/${targetId}/recommendations/${recommendationId}/dismiss`,
      { method: 'POST' },
    ),
  feedback: (targetId: number, recommendationId: number, feedback: string) =>
    request<{ status: string }>(
      `/api/targets/${targetId}/recommendations/${recommendationId}/feedback`,
      { method: 'POST', body: JSON.stringify({ feedback }) },
    ),
  updatePatterns: (slug: string, pattern_slugs: string[]) =>
    request<{ problem_slug: string; patterns: { slug: string; source: string }[] }>(
      `/api/problems/${slug}/patterns`,
      { method: 'PUT', body: JSON.stringify({ pattern_slugs }) },
    ),
}
