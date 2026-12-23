export type Difficulty = 'Easy' | 'Medium' | 'Hard'

export type DayCounts = Record<Difficulty, number>

export interface Profile {
  configured: boolean
  username: string | null
  cookies_configured: boolean
  account_start_date: string | null
  account_start_date_source?: string | null
  timezone_name?: string
  last_sync_at_utc?: number | null
}

export interface SyncStatus {
  status: string
  error?: string | null
  catalog_offset?: number
  catalog_complete?: boolean
  submission_offset?: number
  history_complete?: boolean
  profile_solved_count?: number | null
  synced_solved_count?: number | null
  solved_count_difference?: number | null
  last_sync_at_utc?: number | null
}

export interface Statistics {
  total_solved: number
  difficulty: Record<Difficulty, number>
  total_submissions: number
  acceptance_rate: number | null
  current_streak: number
  longest_streak: number
  timezone_name: string
  active_target: {
    id: number
    easy_count: number
    medium_count: number
    hard_count: number
    total: number
    solved: number
  } | null
  weak_patterns: PatternSummary[]
  stale_patterns: PatternSummary[]
}

export interface PatternSummary {
  slug: string
  name: string
  solve_count: number
  failed_attempts?: number
  last_practised?: string | null
  sources?: string[]
}

export interface HistoryDay {
  date: string
  counts: DayCounts
}

export interface HistoryStrip {
  start_date: string
  end_date: string
  timezone_name: string
  days: HistoryDay[]
}

export interface Timeline {
  year: number
  timezone_name: string
  days: HistoryDay[]
}

export interface TimelineProblem {
  slug: string
  title: string
  difficulty: Difficulty | 'Unknown'
  patterns: { slug: string; source: string; confidence?: number }[]
  attempts: {
    status: string
    language: string | null
    submitted_at_utc: number
  }[]
  attempt_count: number
  first_solved_today: boolean
}

export interface Concept {
  slug: string
  name: string
  solved: number
  available: number
  last_practised_utc: number | null
  patterns: {
    slug: string
    name: string
    solve_count: number
    last_practised_utc: number | null
  }[]
}

export interface ProblemSummary {
  slug: string
  title: string
  difficulty: Difficulty | 'Unknown'
  is_premium: boolean
  patterns: { slug: string; source: string; confidence?: number }[]
}

export interface Recommendation {
  id: number
  concept_slug: string
  problem: ProblemSummary
  score: number
  score_breakdown: Record<string, number>
  reason_problem: ProblemSummary | null
  status: string
  feedback: string | null
  solved: boolean
}

export interface Target {
  id: number
  created_at_utc: number
  easy_count: number
  medium_count: number
  hard_count: number
  include_premium: boolean
  status: string
  concepts: string[]
  progress: { solved: number; total: number }
  completion_rate: number
  recommendations: Recommendation[]
}

export interface RecommendationPreview {
  concepts: string[]
  available: Record<Difficulty, { requested: number; available: number }>
  preview_split: Record<string, Record<Difficulty, number>>
  shortages: Record<Difficulty, number>
}
