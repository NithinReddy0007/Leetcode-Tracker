import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import {
  BookOpenCheck,
  CalendarDays,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  LayoutDashboard,
  Moon,
  RefreshCw,
  Settings,
  Sun,
  Target,
  X,
} from 'lucide-react'
import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { api } from './api'
import type {
  Concept,
  Difficulty,
  HistoryDay,
  HistoryStrip,
  PatternSummary,
  Profile,
  RecommendationPreview,
  Statistics,
  SyncStatus,
  Target as PracticeTarget,
  Timeline,
  TimelineProblem,
} from './types'

type Page = 'dashboard' | 'timeline' | 'skills' | 'practice' | 'results' | 'history' | 'settings'

const navigation: { id: Page; label: string; icon: typeof LayoutDashboard }[] = [
  { id: 'dashboard', label: 'Dashboard', icon: LayoutDashboard },
  { id: 'timeline', label: 'Timeline', icon: CalendarDays },
  { id: 'skills', label: 'Skills', icon: BookOpenCheck },
  { id: 'practice', label: 'Practice', icon: Target },
  { id: 'history', label: 'History', icon: CalendarDays },
  { id: 'settings', label: 'Settings', icon: Settings },
]

const difficultyOrder: Difficulty[] = ['Easy', 'Medium', 'Hard']
const CURRENT_YEAR = new Date().getFullYear()

function formatDate(value: string | null | undefined): string {
  if (!value) return 'Not practised'
  return new Intl.DateTimeFormat(undefined, {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
  }).format(new Date(`${value.slice(0, 10)}T12:00:00`))
}

function formatTimestamp(seconds: number | null | undefined, timezone?: string): string {
  if (!seconds) return 'Not synced'
  return new Intl.DateTimeFormat(undefined, {
    dateStyle: 'medium',
    timeStyle: 'short',
    ...(timezone ? { timeZone: timezone } : {}),
  }).format(new Date(seconds * 1000))
}

function pageTitle(page: Page): string {
  return navigation.find((item) => item.id === page)?.label ?? 'Dashboard'
}

function DifficultyBadge({ difficulty }: { difficulty: string }) {
  const known = difficultyOrder.includes(difficulty as Difficulty)
  return (
    <span className={`difficulty-badge ${known ? `difficulty-${difficulty.toLowerCase()}` : ''}`}>
      {difficulty}
    </span>
  )
}

function EmptyState({ children }: { children: string }) {
  return <p className="empty-state">{children}</p>
}

function LoadingState({ label = 'Loading data' }: { label?: string }) {
  return (
    <div className="loading-state" role="status">
      <span className="loading-dot" />
      {label}
    </div>
  )
}

function HistoryStripView({
  history,
  onSelect,
}: {
  history: HistoryStrip
  onSelect: (day: string) => void
}) {
  if (history.days.length === 0) {
    return <EmptyState>No history is available yet. Sync your submissions to begin.</EmptyState>
  }
  return (
    <div className="history-strip-wrap">
      <div
        className="history-strip"
        role="group"
        aria-label={`Daily accepted submissions from ${history.start_date} to ${history.end_date}`}
      >
        {history.days.map((day) => {
          const total = day.counts.Easy + day.counts.Medium + day.counts.Hard
          return (
            <button
              className="history-day"
              key={day.date}
              type="button"
              aria-label={`${day.date}: ${day.counts.Easy} Easy, ${day.counts.Medium} Medium, ${day.counts.Hard} Hard`}
              title={`${day.date} · ${day.counts.Easy} Easy · ${day.counts.Medium} Medium · ${day.counts.Hard} Hard`}
              onClick={() => onSelect(day.date)}
            >
              <span className="history-stack">
                {difficultyOrder.map((difficulty) => (
                  <span
                    className={`history-segment difficulty-${difficulty.toLowerCase()}`}
                    key={difficulty}
                    style={{
                      height: total
                        ? `${Math.max(4, (day.counts[difficulty] / total) * 100)}%`
                        : '0%',
                    }}
                  />
                ))}
              </span>
            </button>
          )
        })}
      </div>
      <div className="history-strip-labels">
        <span>{formatDate(history.start_date)}</span>
        <span>{formatDate(history.end_date)}</span>
      </div>
    </div>
  )
}

function HistoryLegend() {
  return (
    <div className="legend" aria-label="Difficulty colours">
      {difficultyOrder.map((difficulty) => (
        <span key={difficulty}>
          <i className={`legend-mark difficulty-${difficulty.toLowerCase()}`} />
          {difficulty}
        </span>
      ))}
    </div>
  )
}

function DayPanel({
  day,
  patterns,
  timezone,
  onClose,
  onRefresh,
}: {
  day: string
  patterns: PatternSummary[]
  timezone: string
  onClose: () => void
  onRefresh: () => Promise<void>
}) {
  const [problems, setProblems] = useState<TimelineProblem[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [editing, setEditing] = useState<string | null>(null)
  const [selectedPatterns, setSelectedPatterns] = useState<string[]>([])
  const [saving, setSaving] = useState(false)
  const panelRef = useRef<HTMLElement>(null)
  const closeRef = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    let active = true
    api.timelineDay(day)
      .then((response) => {
        if (active) {
          setProblems(response.problems)
          setLoading(false)
        }
      })
      .catch((reason: unknown) => {
        if (active) {
          setError(reason instanceof Error ? reason.message : 'Could not load this day.')
          setLoading(false)
        }
      })
    return () => {
      active = false
    }
  }, [day])

  const loadDay = useCallback(async () => {
    setLoading(true)
    setError('')
    try {
      const response = await api.timelineDay(day)
      setProblems(response.problems)
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not load this day.')
    } finally {
      setLoading(false)
    }
  }, [day])

  useEffect(() => {
    const previousFocus = document.activeElement as HTMLElement | null
    closeRef.current?.focus()
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        onClose()
        return
      }
      if (event.key !== 'Tab' || !panelRef.current) return
      const focusable = panelRef.current.querySelectorAll<HTMLElement>(
        'button:not([disabled]), a[href], input:not([disabled]), select:not([disabled])',
      )
      if (!focusable.length) return
      const first = focusable[0]
      const last = focusable[focusable.length - 1]
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault()
        last.focus()
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault()
        first.focus()
      }
    }
    document.addEventListener('keydown', handleKeyDown)
    return () => {
      document.removeEventListener('keydown', handleKeyDown)
      window.setTimeout(() => previousFocus?.focus(), 0)
    }
  }, [onClose])

  const startEditing = (problem: TimelineProblem) => {
    setEditing(problem.slug)
    setSelectedPatterns(problem.patterns.map((pattern) => pattern.slug))
  }

  const saveLabels = async (slug: string) => {
    setSaving(true)
    setError('')
    try {
      await api.updatePatterns(slug, selectedPatterns)
      await loadDay()
      await onRefresh()
      setEditing(null)
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not save pattern labels.')
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="panel-backdrop" role="presentation" onMouseDown={onClose}>
      <aside
        ref={panelRef}
        className="day-panel"
        role="dialog"
        aria-modal="true"
        aria-labelledby="day-panel-title"
        onMouseDown={(event) => event.stopPropagation()}
      >
        <div className="panel-heading">
          <div>
            <p className="muted small">Submission day</p>
            <h2 id="day-panel-title">{formatDate(day)}</h2>
          </div>
          <button
            ref={closeRef}
            className="icon-button"
            type="button"
            aria-label="Close day details"
            onClick={onClose}
          >
            <X size={18} />
          </button>
        </div>
        {error && <p className="inline-error" role="alert">{error}</p>}
        {loading ? (
          <LoadingState label="Loading submissions" />
        ) : problems.length === 0 ? (
          <EmptyState>No submissions on this day.</EmptyState>
        ) : (
          <div className="day-problems">
            {problems.map((problem) => (
              <article className="day-problem" key={problem.slug}>
                <div className="row-between">
                  <a
                    className="problem-title"
                    href={`https://leetcode.com/problems/${problem.slug}/`}
                    target="_blank"
                    rel="noreferrer"
                  >
                    {problem.title}
                  </a>
                  <DifficultyBadge difficulty={problem.difficulty} />
                </div>
                <p className="muted small">
                  {problem.attempt_count} {problem.attempt_count === 1 ? 'attempt' : 'attempts'}
                  {problem.first_solved_today ? ' · first accepted solve' : ''}
                </p>
                <div className="chip-row">
                  {problem.patterns.length ? (
                    problem.patterns.map((pattern) => (
                      <span
                        className="tag"
                        key={pattern.slug}
                        title={`${pattern.source.replaceAll('_', ' ')} · confidence ${pattern.confidence ?? 'unknown'}`}
                      >
                        {patterns.find((item) => item.slug === pattern.slug)?.name ?? pattern.slug}
                      </span>
                    ))
                  ) : (
                    <span className="muted small">Unlabelled</span>
                  )}
                  <button className="text-button" type="button" onClick={() => startEditing(problem)}>
                    Edit patterns
                  </button>
                </div>
                {editing === problem.slug && (
                  <div className="pattern-editor">
                    <div className="pattern-options">
                      {patterns.map((pattern) => (
                        <label className="check-option" key={pattern.slug}>
                          <input
                            type="checkbox"
                            checked={selectedPatterns.includes(pattern.slug)}
                            onChange={(event) =>
                              setSelectedPatterns((current) =>
                                event.target.checked
                                  ? [...current, pattern.slug]
                                  : current.filter((value) => value !== pattern.slug),
                              )
                            }
                          />
                          {pattern.name}
                        </label>
                      ))}
                    </div>
                    <div className="button-row">
                      <button
                        className="button button-primary button-small"
                        type="button"
                        disabled={saving}
                        onClick={() => void saveLabels(problem.slug)}
                      >
                        {saving ? 'Saving' : 'Save labels'}
                      </button>
                      <button className="text-button" type="button" onClick={() => setEditing(null)}>
                        Cancel
                      </button>
                    </div>
                  </div>
                )}
                <ol className="attempt-list">
                  {problem.attempts.map((attempt, index) => (
                    <li key={`${attempt.submitted_at_utc}-${index}`}>
                      <span>{attempt.status}</span>
                      <span>{attempt.language ?? 'Unknown language'}</span>
                      <time>
                        {formatTimestamp(attempt.submitted_at_utc, timezone)}
                      </time>
                    </li>
                  ))}
                </ol>
              </article>
            ))}
          </div>
        )}
      </aside>
    </div>
  )
}

function SetupForm({
  profile,
  onSave,
  onSync,
  syncStatus,
}: {
  profile: Profile
  onSave: (value: { username: string; account_start_date: string | null; timezone_name: string }) => Promise<void>
  onSync: () => Promise<void>
  syncStatus: SyncStatus
}) {
  const [username, setUsername] = useState(profile.username ?? '')
  const [startDate, setStartDate] = useState(profile.account_start_date ?? '')
  const [timezone, setTimezone] = useState(profile.timezone_name ?? 'Asia/Kolkata')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')

  const submit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    setSaving(true)
    setError('')
    try {
      await onSave({
        username: username.trim(),
        account_start_date: startDate || null,
        timezone_name: timezone.trim(),
      })
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not save profile.')
    } finally {
      setSaving(false)
    }
  }

  return (
    <section className="setup-section">
      <p className="muted">Private local tracker</p>
      <h1>{profile.configured ? 'Profile settings' : 'Set up your logbook'}</h1>
      <p className="lede">
        Enter your LeetCode username. Cookies stay in the local backend and never reach this page.
      </p>
      {error && <p className="inline-error" role="alert">{error}</p>}
      <form className="setup-form" onSubmit={(event) => void submit(event)}>
        <label>
          LeetCode username
          <input
            autoComplete="username"
            required
            value={username}
            onChange={(event) => setUsername(event.target.value)}
            placeholder="Your public username"
          />
        </label>
        <label>
          Account start date <span className="muted">(optional)</span>
          <input
            type="date"
            value={startDate}
            onChange={(event) => setStartDate(event.target.value)}
          />
        </label>
        <label>
          Day grouping timezone
          <input
            required
            value={timezone}
            onChange={(event) => setTimezone(event.target.value)}
            placeholder="Asia/Kolkata"
          />
        </label>
        <button className="button button-primary" type="submit" disabled={saving}>
          {saving ? 'Saving profile' : 'Save profile'}
        </button>
      </form>

      <section className="setup-credentials">
        <h2>Session cookies</h2>
        <p>
          For full submission history, put <code>LEETCODE_SESSION</code> and <code>LEETCODE_CSRF</code>
          in the project-root <code>.env</code> file. Do not paste cookies into this app.
        </p>
        <p className={profile.cookies_configured ? 'status-good' : 'status-warning'}>
          {profile.cookies_configured ? 'Both cookie variables are present.' : 'Cookie variables are missing.'}
        </p>
      </section>

      {profile.configured && (
        <section className="setup-sync">
          <div className="row-between">
            <div>
              <h2>Submission history</h2>
              <p className="muted">Sync resumes from the last saved page.</p>
            </div>
            <button className="button button-secondary" type="button" onClick={() => void onSync()}>
              <RefreshCw size={15} /> Sync now
            </button>
          </div>
          <SyncProgress status={syncStatus} />
        </section>
      )}
    </section>
  )
}

function SyncProgress({ status }: { status: SyncStatus }) {
  const running = ['queued', 'catalog', 'submissions', 'incremental'].includes(status.status)
  const label =
    status.status === 'catalog'
      ? `Loading problem catalog · ${status.catalog_offset ?? 0} items`
      : status.status === 'submissions'
        ? `Loading submissions · ${status.submission_offset ?? 0} records`
        : status.status === 'incremental'
          ? 'Checking for new submissions'
          : status.status === 'queued'
            ? 'Sync queued'
            : status.status === 'complete'
              ? 'Sync complete'
              : status.status === 'imported'
                ? 'History imported'
              : status.status === 'auth_error'
                ? 'Cookies expired or rejected'
                : status.status === 'error'
                  ? 'Sync stopped'
                  : 'Not synced yet'
  return (
    <div className="sync-progress" aria-live="polite">
      <div className="row-between">
        <span>{label}</span>
        {running && <span className="loading-dot" aria-hidden="true" />}
      </div>
      {status.error && <p className="inline-error">{status.error}</p>}
      {status.solved_count_difference !== undefined &&
        status.solved_count_difference !== null &&
        status.solved_count_difference !== 0 && (
          <p className="inline-warning">
            LeetCode reports {status.profile_solved_count} solved; this database has{' '}
            {status.synced_solved_count}. Difference: {status.solved_count_difference}.
          </p>
        )}
      {status.status === 'complete' && status.solved_count_difference === 0 && (
        <p className="status-good">Accepted problem count matches LeetCode.</p>
      )}
    </div>
  )
}

function HistoryDayGrid({
  timeline,
  onSelect,
}: {
  timeline: Timeline
  onSelect: (day: string) => void
}) {
  const firstDay = new Date(Date.UTC(timeline.year, 0, 1)).getUTCDay()
  const columns = Math.ceil((timeline.days.length + firstDay) / 7)
  const dayLookup = new Map(timeline.days.map((day) => [day.date, day]))
  const dates = timeline.days
  const count = (day: HistoryDay) => day.counts.Easy + day.counts.Medium + day.counts.Hard
  return (
    <div className="calendar-scroll">
      <div className="calendar-months" style={{ gridTemplateColumns: `repeat(${columns}, 13px)` }}>
        {Array.from({ length: 12 }, (_, month) => {
          const monthDay = new Date(Date.UTC(timeline.year, month, 1))
          const dayIndex = Math.floor(
            (monthDay.getTime() - Date.UTC(timeline.year, 0, 1)) / 86400000,
          )
          return (
            <span
              key={month}
              style={{ gridColumn: `${Math.floor((dayIndex + firstDay) / 7) + 1}` }}
            >
              {monthDay.toLocaleDateString(undefined, { month: 'short', timeZone: 'UTC' })}
            </span>
          )
        })}
      </div>
      <div
        className="calendar-grid"
        role="group"
        aria-label={`Accepted submissions in ${timeline.year}`}
        style={{ gridTemplateColumns: `repeat(${columns}, 13px)` }}
      >
        {dates.map((day, index) => {
          const dayNumber = index + firstDay
          const total = count(day)
          const level = total === 0 ? 0 : total < 3 ? 1 : total < 6 ? 2 : 3
          return (
            <button
              className="calendar-day"
              data-level={level}
              key={day.date}
              style={{
                gridColumn: `${Math.floor(dayNumber / 7) + 1}`,
                gridRow: `${(dayNumber % 7) + 1}`,
              }}
              type="button"
              title={`${day.date}: ${total} solved`}
              aria-label={`${day.date}, ${total} solved`}
              onClick={() => onSelect(day.date)}
            />
          )
        })}
      </div>
      <div className="calendar-week-labels" aria-hidden="true">
        <span>Mon</span><span>Wed</span><span>Fri</span>
      </div>
      {dayLookup.size === 0 && <p className="muted">No timeline data for this year.</p>}
    </div>
  )
}

function Dashboard({
  profile,
  stats,
  history,
  syncStatus,
  onSelectDay,
  onGoPractice,
  onSync,
  syncing,
}: {
  profile: Profile
  stats: Statistics
  history: HistoryStrip
  syncStatus: SyncStatus
  onSelectDay: (day: string) => void
  onGoPractice: (concept?: string) => void
  onSync: () => Promise<void>
  syncing: boolean
}) {
  const target = stats.active_target
  const lastSynced = profile.last_sync_at_utc
  return (
    <div className="page-stack">
      <section className="section-block">
        <div className="row-between section-heading">
          <div>
            <h2>Solving history</h2>
            <p className="muted">First accepted solve per problem, by local day.</p>
          </div>
          <HistoryLegend />
        </div>
        {history.days.length ? (
          <HistoryStripView history={history} onSelect={onSelectDay} />
        ) : (
          <EmptyState>No solves yet. Sync your account history to build this strip.</EmptyState>
        )}
      </section>

      <section className="totals-line" aria-label="Profile statistics">
        <div><strong>{stats.total_solved}</strong><span>Solved</span></div>
        {difficultyOrder.map((difficulty) => (
          <div key={difficulty}>
            <strong className={`text-${difficulty.toLowerCase()}`}>
              {stats.difficulty[difficulty]}
            </strong>
            <span>{difficulty}</span>
          </div>
        ))}
        <div><strong>{stats.current_streak}</strong><span>Current streak</span></div>
        <div>
          <strong>{stats.acceptance_rate === null ? '—' : `${stats.acceptance_rate}%`}</strong>
          <span>Acceptance rate</span>
        </div>
        <div className="sync-inline">
          <span>Last synced {formatTimestamp(lastSynced, profile.timezone_name)}</span>
          <button
            className="text-button"
            type="button"
            disabled={syncing}
            onClick={() => void onSync()}
          >
            <RefreshCw size={14} /> {syncing ? 'Syncing' : 'Sync now'}
          </button>
        </div>
      </section>
      {syncStatus.error && <p className="inline-error" role="alert">{syncStatus.error}</p>}

      <section className="section-block target-summary">
        <div className="row-between">
          <div>
            <h2>Active target</h2>
            {target ? (
              <p className="muted">
                {target.solved} of {target.total} recommended problems solved
              </p>
            ) : (
              <p className="muted">No active practice target.</p>
            )}
          </div>
          <button className="button button-secondary" type="button" onClick={() => onGoPractice()}>
            {target ? 'View target' : 'Set a target'}
          </button>
        </div>
        {target && (
          <>
            <div
              className="progress-track"
              role="progressbar"
              aria-label="Active target progress"
              aria-valuenow={target.solved}
              aria-valuemin={0}
              aria-valuemax={target.total}
            >
              <span style={{ width: `${target.total ? (target.solved / target.total) * 100 : 0}%` }} />
            </div>
            <p className="muted small">
              Easy {target.easy_count} · Medium {target.medium_count} · Hard {target.hard_count}
            </p>
          </>
        )}
      </section>

      <div className="pattern-columns">
        <PatternList
          title="Weak patterns"
          subtitle="Patterns with the most failed attempts."
          items={stats.weak_patterns}
          actionLabel="Practise"
          onAction={() => onGoPractice()}
        />
        <PatternList
          title="Stale patterns"
          subtitle="Patterns not practised in at least 14 days."
          items={stats.stale_patterns}
          actionLabel="Practise"
          onAction={(pattern) => onGoPractice(pattern.slug)}
        />
      </div>
    </div>
  )
}

function PatternList({
  title,
  subtitle,
  items,
  actionLabel,
  onAction,
}: {
  title: string
  subtitle: string
  items: PatternSummary[]
  actionLabel: string
  onAction: (item: PatternSummary) => void
}) {
  return (
    <section className="section-block">
      <h2>{title}</h2>
      <p className="muted">{subtitle}</p>
      {items.length === 0 ? (
        <EmptyState>No pattern data yet.</EmptyState>
      ) : (
        <ul className="divided-list">
          {items.map((item) => (
            <li className="pattern-list-row" key={item.slug}>
              <div>
                <strong>{item.name}</strong>
                <span className="muted small">
                  {item.solve_count} solves
                  {item.failed_attempts !== undefined ? ` · ${item.failed_attempts} failed attempts` : ''}
                  {item.last_practised ? ` · last ${formatDate(item.last_practised)}` : ''}
                </span>
              </div>
              <button className="text-button" type="button" onClick={() => onAction(item)}>
                {actionLabel}
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}

function TimelinePage({
  timeline,
  loading,
  year,
  onYear,
  onSelectDay,
}: {
  timeline: Timeline | null
  loading: boolean
  year: number
  onYear: (year: number) => void
  onSelectDay: (day: string) => void
}) {
  return (
    <div className="page-stack">
      <section className="section-block">
        <div className="row-between section-heading">
          <div>
            <h2>Daily accepted solves</h2>
            <p className="muted">Each problem appears on its first accepted day.</p>
          </div>
          <div className="year-switcher">
            <button className="icon-button" type="button" aria-label="Previous year" onClick={() => onYear(year - 1)}>
              <ChevronLeft size={17} />
            </button>
            <strong>{year}</strong>
            <button className="icon-button" type="button" aria-label="Next year" onClick={() => onYear(year + 1)}>
              <ChevronRight size={17} />
            </button>
          </div>
        </div>
        <HistoryLegend />
        {loading ? (
          <LoadingState label="Loading timeline" />
        ) : timeline ? (
          <HistoryDayGrid timeline={timeline} onSelect={onSelectDay} />
        ) : (
          <EmptyState>No timeline data is available.</EmptyState>
        )}
      </section>
    </div>
  )
}

function SkillsPage({
  concepts,
  patterns,
  loading,
  onPractice,
}: {
  concepts: Concept[]
  initialConcept?: string
  patterns: PatternSummary[]
  loading: boolean
  onPractice: (concept: string) => void
}) {
  const [sortKey, setSortKey] = useState<'name' | 'solved' | 'available' | 'last'>('solved')
  const [ascending, setAscending] = useState(false)
  const [expanded, setExpanded] = useState<string | null>(null)
  const sorted = useMemo(() => {
    return [...concepts].sort((left, right) => {
      let result = 0
      if (sortKey === 'name') result = left.name.localeCompare(right.name)
      if (sortKey === 'solved') result = left.solved - right.solved
      if (sortKey === 'available') result = left.available - right.available
      if (sortKey === 'last') result = (left.last_practised_utc ?? 0) - (right.last_practised_utc ?? 0)
      return ascending ? result : -result
    })
  }, [ascending, concepts, sortKey])
  const chartData = [...concepts]
    .sort((left, right) => right.solved - left.solved)
    .slice(0, 10)
    .map((concept) => ({ name: concept.name, solved: concept.solved }))

  const header = (label: string, key: typeof sortKey) => (
    <button
      className="table-sort"
      type="button"
      aria-label={`Sort by ${label}`}
      onClick={() => {
        if (sortKey === key) setAscending((value) => !value)
        else {
          setSortKey(key)
          setAscending(key === 'name')
        }
      }}
    >
      {label} {sortKey === key ? <ChevronDown size={13} className={ascending ? 'sort-up' : ''} /> : null}
    </button>
  )

  return (
    <div className="page-stack">
      {loading ? (
        <LoadingState label="Loading skills" />
      ) : concepts.length === 0 ? (
        <EmptyState>Sync your submissions to see concept progress.</EmptyState>
      ) : (
        <>
          <section className="section-block">
            <h2>Most practised concepts</h2>
            <div className="skills-chart" role="img" aria-label="Solved problems by concept">
              <ResponsiveContainer width="100%" height={190}>
                <BarChart data={chartData} layout="vertical" margin={{ left: 0, right: 12 }}>
                  <CartesianGrid horizontal={false} stroke="var(--line)" />
                  <XAxis type="number" hide />
                  <YAxis
                    type="category"
                    dataKey="name"
                    width={112}
                    tick={{ fill: 'var(--muted)', fontSize: 12 }}
                    axisLine={false}
                    tickLine={false}
                  />
                  <Tooltip
                    cursor={{ fill: 'var(--surface-alt)' }}
                    contentStyle={{
                      background: 'var(--surface)',
                      border: '1px solid var(--line)',
                      borderRadius: 4,
                      color: 'var(--text)',
                    }}
                  />
                  <Bar dataKey="solved" fill="var(--action)" barSize={9} radius={[0, 2, 2, 0]}>
                    {chartData.map((item) => (
                      <Cell key={item.name} fill="var(--action)" />
                    ))}
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
            </div>
          </section>
          <section className="section-block">
            <div className="row-between section-heading">
              <div>
                <h2>Concepts</h2>
                <p className="muted">Expand a concept to see its labelled patterns.</p>
              </div>
              <span className="muted small">{patterns.length} taxonomy patterns</span>
            </div>
            <div className="table-scroll">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>{header('Concept', 'name')}</th>
                    <th>{header('Solved', 'solved')}</th>
                    <th>{header('Unsolved', 'available')}</th>
                    <th>{header('Last practised', 'last')}</th>
                    <th><span className="visually-hidden">Actions</span></th>
                  </tr>
                </thead>
                <tbody>
                  {sorted.map((concept) => (
                                <Fragment key={concept.slug}>
                      <tr className="concept-row">
                        <td>
                          <button
                            className="table-expand"
                            type="button"
                            aria-expanded={expanded === concept.slug}
                            onClick={() => setExpanded(expanded === concept.slug ? null : concept.slug)}
                          >
                            <ChevronRight size={14} className={expanded === concept.slug ? 'turn-down' : ''} />
                            {concept.name}
                          </button>
                        </td>
                        <td>{concept.solved}</td>
                        <td>{concept.available}</td>
                        <td>{formatTimestamp(concept.last_practised_utc)}</td>
                        <td>
                          <button className="text-button" type="button" onClick={() => onPractice(concept.slug)}>
                            Practise this
                          </button>
                        </td>
                      </tr>
                      {expanded === concept.slug && (
                        <tr className="expanded-row">
                          <td colSpan={5}>
                            {concept.patterns.length ? (
                              <div className="nested-patterns">
                                {concept.patterns.map((pattern) => (
                                  <div className="nested-pattern-row" key={pattern.slug}>
                                    <span>{pattern.name}</span>
                                    <span className="muted">
                                      {pattern.solve_count} solves · last practised{' '}
                                      {formatTimestamp(pattern.last_practised_utc)}
                                    </span>
                                  </div>
                                ))}
                              </div>
                            ) : (
                              <span className="muted">No labelled patterns in this concept yet.</span>
                            )}
                          </td>
                        </tr>
                      )}
                    </Fragment>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        </>
      )}
    </div>
  )
}

function PracticePage({
  concepts,
  initialConcept,
  onGenerate,
  working,
}: {
  concepts: Concept[]
  initialConcept?: string
  onGenerate: (value: {
    easy_count: number
    medium_count: number
    hard_count: number
    concepts: string[]
    include_premium: boolean
  }) => Promise<void>
  working: boolean
}) {
  const [counts, setCounts] = useState({ easy_count: 0, medium_count: 3, hard_count: 0 })
  const [selected, setSelected] = useState<string[]>(() =>
    initialConcept ? [initialConcept] : [],
  )
  const [search, setSearch] = useState('')
  const [includePremium, setIncludePremium] = useState(false)
  const [preview, setPreview] = useState<RecommendationPreview | null>(null)
  const [previewLoading, setPreviewLoading] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    let active = true
    const timer = window.setTimeout(() => {
      setPreview(null)
      setError('')
      setPreviewLoading(true)
      void api.preview(counts, selected, includePremium)
        .then((result) => {
          if (active) {
            setPreview(result)
            setError('')
          }
        })
        .catch((reason: unknown) => {
          if (active) setError(reason instanceof Error ? reason.message : 'Could not load preview.')
        })
        .finally(() => {
          if (active) setPreviewLoading(false)
        })
    }, 250)
    return () => {
      active = false
      window.clearTimeout(timer)
    }
  }, [counts, includePremium, selected])

  const filteredConcepts = concepts.filter((concept) =>
    concept.name.toLowerCase().includes(search.trim().toLowerCase()),
  )
  const total = counts.easy_count + counts.medium_count + counts.hard_count
  const toggle = (slug: string) =>
    setSelected((current) =>
      current.includes(slug) ? current.filter((item) => item !== slug) : [...current, slug],
    )
  const changeCount = (field: keyof typeof counts, amount: number) =>
    setCounts((current) => ({ ...current, [field]: Math.max(0, Math.min(100, current[field] + amount)) }))

  return (
    <div className="practice-layout">
      <div className="page-stack">
        <section className="section-block">
          <h2>Choose your target</h2>
          <p className="muted">Set exact counts. The generator does not lower them if candidates run short.</p>
          <div className="difficulty-steppers">
            {difficultyOrder.map((difficulty) => {
              const key = `${difficulty.toLowerCase()}_count` as keyof typeof counts
              return (
                <div className="stepper-row" key={difficulty}>
                  <DifficultyBadge difficulty={difficulty} />
                  <div className="stepper">
                    <button
                      className="icon-button"
                      type="button"
                      aria-label={`Remove one ${difficulty} problem`}
                      onClick={() => changeCount(key, -1)}
                    >
                      −
                    </button>
                    <output aria-label={`${difficulty} count`}>{counts[key]}</output>
                    <button
                      className="icon-button"
                      type="button"
                      aria-label={`Add one ${difficulty} problem`}
                      onClick={() => changeCount(key, 1)}
                    >
                      +
                    </button>
                  </div>
                </div>
              )
            })}
          </div>
        </section>

        <section className="section-block">
          <div className="row-between section-heading">
            <div>
              <h2>Concepts</h2>
              <p className="muted">
                {selected.length
                  ? `${selected.length} selected`
                  : 'No concepts selected: use recent solves, or your last 30 solves.'}
              </p>
            </div>
            <input
              className="search-input"
              type="search"
              value={search}
              placeholder="Search concepts"
              aria-label="Search concepts"
              onChange={(event) => setSearch(event.target.value)}
            />
          </div>
          <div className="concept-picker">
            {filteredConcepts.length === 0 ? (
              <EmptyState>No matching concepts.</EmptyState>
            ) : (
              filteredConcepts.map((concept) => (
                <button
                  className={`concept-chip ${selected.includes(concept.slug) ? 'is-selected' : ''}`}
                  key={concept.slug}
                  type="button"
                  aria-pressed={selected.includes(concept.slug)}
                  onClick={() => toggle(concept.slug)}
                >
                  {concept.name}
                  <span>{concept.available}</span>
                </button>
              ))
            )}
          </div>
        </section>
        <label className="check-option premium-toggle">
          <input
            type="checkbox"
            checked={includePremium}
            onChange={(event) => setIncludePremium(event.target.checked)}
          />
          Include premium problems
        </label>
      </div>

      <aside className="practice-preview section-block">
        <h2>Preview</h2>
        <p className="muted">{total} exact problems requested</p>
        {previewLoading ? (
          <LoadingState label="Updating availability" />
        ) : preview ? (
          <>
            {difficultyOrder.map((difficulty) => {
              const item = preview.available[difficulty]
              return (
                <div className="preview-row" key={difficulty}>
                  <DifficultyBadge difficulty={difficulty} />
                  <span>{item?.requested ?? 0} requested</span>
                  <strong>{item?.available ?? 0} available</strong>
                </div>
              )
            })}
            {Object.values(preview.shortages).some((value) => value > 0) && (
              <p className="inline-warning">
                Some requested counts exceed available problems. Choose different concepts or counts.
              </p>
            )}
            {preview.concepts.length > 0 && (
              <div className="preview-split">
                <h3>Balanced concept split</h3>
                {preview.concepts.map((concept) => (
                  <div className="row-between small" key={concept}>
                    <span>{concepts.find((item) => item.slug === concept)?.name ?? concept}</span>
                    <span>
                      {difficultyOrder
                        .map((difficulty) => `${difficulty[0]} ${preview.preview_split[concept]?.[difficulty] ?? 0}`)
                        .join(' · ')}
                    </span>
                  </div>
                ))}
              </div>
            )}
          </>
        ) : (
          <EmptyState>Availability preview is not ready.</EmptyState>
        )}
        {error && <p className="inline-error" role="alert">{error}</p>}
        <button
          className="button button-primary generate-button"
          type="button"
          disabled={working || previewLoading || total === 0}
          onClick={() => void onGenerate({ ...counts, concepts: selected, include_premium: includePremium })}
        >
          {working ? 'Generating recommendations' : 'Generate recommendations'}
        </button>
      </aside>
    </div>
  )
}

function ResultsPage({
  target,
  concepts,
  patternNames,
  onReplace,
  onDismiss,
  onFeedback,
  workingId,
}: {
  target: PracticeTarget | null
  concepts: Concept[]
  patternNames: PatternSummary[]
  onReplace: (recommendationId: number) => Promise<void>
  onDismiss: (recommendationId: number) => Promise<void>
  onFeedback: (recommendationId: number, feedback: string) => Promise<void>
  workingId: number | null
}) {
  if (!target) {
    return (
      <section className="section-block">
        <EmptyState>No recommendations yet. Set a target to get started.</EmptyState>
      </section>
    )
  }
  const visible = target.recommendations.filter((item) => item.status !== 'replaced' && item.status !== 'dismissed')
  const groups = new Map<string, typeof visible>()
  for (const item of visible) {
    groups.set(item.concept_slug, [...(groups.get(item.concept_slug) ?? []), item])
  }
  return (
    <div className="page-stack">
      <section className="section-block">
        <div className="row-between section-heading">
          <div>
            <h2>Recommendations</h2>
            <p className="muted">
              {target.progress.solved} of {target.progress.total} accepted
            </p>
          </div>
          <div className="target-counts">
            <span><DifficultyBadge difficulty="Easy" /> {target.easy_count}</span>
            <span><DifficultyBadge difficulty="Medium" /> {target.medium_count}</span>
            <span><DifficultyBadge difficulty="Hard" /> {target.hard_count}</span>
          </div>
        </div>
        <div className="progress-track">
          <span style={{ width: `${target.completion_rate}%` }} />
        </div>
      </section>
      {visible.length === 0 ? (
        <section className="section-block">
          <EmptyState>All recommendations were dismissed or replaced.</EmptyState>
        </section>
      ) : (
        Array.from(groups.entries()).map(([conceptSlug, recommendations]) => (
          <section className="section-block result-group" key={conceptSlug}>
            <h2>{concepts.find((item) => item.slug === conceptSlug)?.name ?? conceptSlug}</h2>
            <div className="result-list">
              {recommendations.map((item) => (
                <article className={`result-row ${item.solved ? 'is-solved' : ''}`} key={item.id}>
                  <div className="result-main">
                    <div className="row-between result-title-line">
                      <div className="result-title-wrap">
                        {item.solved && <span className="solved-check" aria-label="Solved">✓</span>}
                        <a
                          className="problem-title"
                          href={`https://leetcode.com/problems/${item.problem.slug}/`}
                          target="_blank"
                          rel="noreferrer"
                        >
                          {item.problem.title}
                        </a>
                      </div>
                      <DifficultyBadge difficulty={item.problem.difficulty} />
                    </div>
                    <div className="chip-row">
                      {item.problem.patterns.length ? (
                        item.problem.patterns.map((pattern) => (
                          <span
                            className="tag"
                            key={pattern.slug}
                            title={`${pattern.source.replaceAll('_', ' ')} · confidence ${pattern.confidence ?? 'unknown'}`}
                          >
                            {patternNames.find((item) => item.slug === pattern.slug)?.name ?? pattern.slug}
                          </span>
                        ))
                      ) : (
                        <span className="muted small">Unlabelled</span>
                      )}
                    </div>
                    {item.reason_problem ? (
                      <p className="because">
                        Because you solved <strong>{item.reason_problem.title}</strong>
                      </p>
                    ) : (
                      <p className="because muted">Selected from your recent solve concepts.</p>
                    )}
                  </div>
                  <div className="result-actions">
                    <a
                      className="text-button"
                      href={`https://leetcode.com/problems/${item.problem.slug}/`}
                      target="_blank"
                      rel="noreferrer"
                    >
                      Open
                    </a>
                    <button
                      className="text-button"
                      type="button"
                      disabled={workingId !== null}
                      onClick={() => void onReplace(item.id)}
                    >
                      Replace
                    </button>
                    <button
                      className="text-button"
                      type="button"
                      disabled={workingId !== null}
                      onClick={() => void onDismiss(item.id)}
                    >
                      Dismiss
                    </button>
                    <label className="feedback-select">
                      <span className="visually-hidden">Rate this recommendation</span>
                      <select
                        value={item.feedback ?? ''}
                        disabled={workingId !== null}
                        onChange={(event) => {
                          if (event.target.value) void onFeedback(item.id, event.target.value)
                        }}
                      >
                        <option value="">Feedback</option>
                        <option value="too_easy">Too easy</option>
                        <option value="too_hard">Too hard</option>
                        <option value="not_relevant">Not relevant</option>
                      </select>
                    </label>
                  </div>
                </article>
              ))}
            </div>
          </section>
        ))
      )}
    </div>
  )
}

function HistoryPage({
  targets,
  concepts,
  onOpen,
}: {
  targets: PracticeTarget[]
  concepts: Concept[]
  onOpen: (target: PracticeTarget) => void
}) {
  if (targets.length === 0) {
    return <section className="section-block"><EmptyState>No saved practice targets yet.</EmptyState></section>
  }
  return (
    <section className="section-block">
      <h2>Past targets</h2>
      <div className="table-scroll">
        <table className="data-table">
          <thead>
            <tr><th>Created</th><th>Concepts</th><th>Target</th><th>Progress</th><th>Completion</th><th /></tr>
          </thead>
          <tbody>
            {targets.map((target) => (
              <tr key={target.id}>
                <td>{formatTimestamp(target.created_at_utc)}</td>
                <td>
                  {target.concepts.map((slug) => concepts.find((item) => item.slug === slug)?.name ?? slug).join(', ') || 'Recent solves'}
                </td>
                <td>Easy {target.easy_count} · Medium {target.medium_count} · Hard {target.hard_count}</td>
                <td>{target.progress.solved} / {target.progress.total}</td>
                <td>{target.completion_rate}%</td>
                <td><button className="text-button" type="button" onClick={() => onOpen(target)}>Open</button></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  )
}

function ImportPanel({ onImported }: { onImported: () => Promise<void> }) {
  const [file, setFile] = useState<File | null>(null)
  const [historyComplete, setHistoryComplete] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')

  const submit = async () => {
    if (!file) return
    setBusy(true)
    setError('')
    setMessage('')
    try {
      const content = await file.text()
      const result = await api.importHistory(
        content,
        file.name.toLowerCase().endsWith('.csv'),
        historyComplete,
      )
      setMessage(
        `Imported ${result.inserted_submissions} new submissions. Database now has ${result.total_submissions}.`,
      )
      await onImported()
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not import this file.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="section-block">
      <h2>Import submission history</h2>
      <p className="muted">
        Import JSON or CSV when cookie-based sync is unavailable. Duplicate submission IDs are ignored.
      </p>
      <div className="import-controls">
        <input
          type="file"
          accept=".json,.csv,application/json,text/csv"
          aria-label="Choose a JSON or CSV submission export"
          onChange={(event) => setFile(event.target.files?.[0] ?? null)}
        />
        <label className="check-option">
          <input
            type="checkbox"
            checked={historyComplete}
            onChange={(event) => setHistoryComplete(event.target.checked)}
          />
          This file contains my full submission history
        </label>
        <button
          className="button button-secondary"
          type="button"
          disabled={!file || busy}
          onClick={() => void submit()}
        >
          {busy ? 'Importing' : 'Import file'}
        </button>
      </div>
      <p className="muted small">
        Confirm full history only when export is complete. Unknown problems need title, difficulty,
        and premium status in JSON metadata.
      </p>
      {message && <p className="status-good" role="status">{message}</p>}
      {error && <p className="inline-error" role="alert">{error}</p>}
    </section>
  )
}

function App() {
  const [page, setPage] = useState<Page>('dashboard')
  const [profile, setProfile] = useState<Profile | null>(null)
  const [stats, setStats] = useState<Statistics | null>(null)
  const [history, setHistory] = useState<HistoryStrip | null>(null)
  const [concepts, setConcepts] = useState<Concept[]>([])
  const [patterns, setPatterns] = useState<PatternSummary[]>([])
  const [unlabelledCount, setUnlabelledCount] = useState(0)
  const [targets, setTargets] = useState<PracticeTarget[]>([])
  const [selectedTarget, setSelectedTarget] = useState<PracticeTarget | null>(null)
  const [syncStatus, setSyncStatus] = useState<SyncStatus>({ status: 'not_started' })
  const [timeline, setTimeline] = useState<Timeline | null>(null)
  const [year, setYear] = useState(CURRENT_YEAR)
  const [selectedDay, setSelectedDay] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)
  const [globalError, setGlobalError] = useState('')
  const [working, setWorking] = useState(false)
  const [workingId, setWorkingId] = useState<number | null>(null)
  const [practiceConcept, setPracticeConcept] = useState<string | undefined>()
  const [theme, setTheme] = useState<'light' | 'dark'>(() => {
    try {
      return window.localStorage.getItem('theme') === 'dark' ? 'dark' : 'light'
    } catch {
      return 'light'
    }
  })
  const refreshSequence = useRef(0)
  const actionRunning = useRef(false)
  const closeDayPanel = useCallback(() => setSelectedDay(null), [])

  const fetchTrackerData = useCallback(async () => {
    const entries = await Promise.allSettled([
      api.profile(),
      api.syncStatus(),
      api.statistics(),
      api.historyStrip(),
      api.concepts(),
      api.patterns(),
      api.targets(),
    ])
    const names = ['profile', 'sync status', 'statistics', 'history', 'concepts', 'patterns', 'targets']
    const failures = entries
      .map((entry, index) => entry.status === 'rejected'
        ? `${names[index]}: ${entry.reason instanceof Error ? entry.reason.message : 'request failed'}`
        : null)
      .filter((message): message is string => message !== null)
    const data = entries.map((entry) =>
      entry.status === 'fulfilled' ? entry.value : null,
    ) as [
      Profile | null,
      SyncStatus | null,
      Statistics | null,
      HistoryStrip | null,
      Concept[] | null,
      { patterns: PatternSummary[]; unlabelled_count: number } | null,
      PracticeTarget[] | null,
    ]
    return { data, error: failures.length ? `Could not load ${failures.join('; ')}.` : '' }
  }, [])

  const applyTrackerData = useCallback((
    result: Awaited<ReturnType<typeof fetchTrackerData>>,
    targetId?: number,
  ) => {
    const [nextProfile, nextStatus, nextStats, nextHistory, nextConcepts, nextPatterns, nextTargets] =
      result.data
    setGlobalError(result.error)
    if (nextProfile) setProfile(nextProfile)
    if (nextStatus) setSyncStatus(nextStatus)
    if (nextStats) setStats(nextStats)
    if (nextHistory) setHistory(nextHistory)
    if (nextConcepts) setConcepts(nextConcepts)
    if (nextPatterns) {
      setPatterns(nextPatterns.patterns)
      setUnlabelledCount(nextPatterns.unlabelled_count)
    }
    if (nextTargets) {
      setTargets(nextTargets)
      setSelectedTarget(
        (targetId ? nextTargets.find((target) => target.id === targetId) : undefined) ??
          nextTargets.find((target) => target.status === 'active') ??
          nextTargets[0] ??
          null,
      )
    }
  }, [])

  const refresh = useCallback(async (targetId?: number) => {
    const sequence = ++refreshSequence.current
    const result = await fetchTrackerData()
    if (sequence === refreshSequence.current) applyTrackerData(result, targetId)
  }, [applyTrackerData, fetchTrackerData])

  useEffect(() => {
    let active = true
    fetchTrackerData()
        .then((result) => {
          if (active) applyTrackerData(result)
        })
        .finally(() => {
          if (active) setLoading(false)
        })
    return () => {
        active = false
    }
  }, [applyTrackerData, fetchTrackerData])

  useEffect(() => {
    document.documentElement.dataset.theme = theme
    try {
      window.localStorage.setItem('theme', theme)
    } catch {
      // Storage can be unavailable in private or restricted browser contexts.
    }
  }, [theme])

  const syncRunning = ['queued', 'catalog', 'submissions', 'incremental'].includes(syncStatus.status)
  useEffect(() => {
    if (!syncRunning) return
    let pollCount = 0
    let consecutiveFailures = 0
    let active = true
    const timer = window.setInterval(() => {
      if (!active) return
      pollCount += 1
      void api.syncStatus()
        .then((status) => {
          if (!active) return
          setSyncStatus(status)
          if (!['queued', 'catalog', 'submissions', 'incremental'].includes(status.status)) {
            active = false
            window.clearInterval(timer)
            void refresh()
          }
          consecutiveFailures = 0
        })
        .catch((reason: unknown) => {
          if (!active) return
          consecutiveFailures += 1
          if (consecutiveFailures >= 3) {
            active = false
            window.clearInterval(timer)
            setSyncStatus({ status: 'error', error: 'Could not read sync status after repeated retries.' })
            setGlobalError(reason instanceof Error ? reason.message : 'Could not read sync status.')
          } else {
            setGlobalError('Could not read sync status. Retrying...')
          }
        })
      if (pollCount >= 500) {
        active = false
        window.clearInterval(timer)
        setSyncStatus({ status: 'error', error: 'Sync status polling timed out.' })
        setGlobalError('Sync status polling timed out. Check sync status before retrying.')
      }
    }, 1200)
    return () => {
      active = false
      window.clearInterval(timer)
    }
  }, [refresh, syncRunning])

  useEffect(() => {
    if (page !== 'timeline') return
    let active = true
    void api.timeline(year)
      .then((nextTimeline) => {
        if (active) setTimeline(nextTimeline)
      })
      .catch((reason: unknown) => {
        if (active) {
          setGlobalError(reason instanceof Error ? reason.message : 'Could not load timeline.')
        }
      })
    return () => {
      active = false
    }
  }, [page, year])

  const handleSaveProfile = async (value: {
    username: string
    account_start_date: string | null
    timezone_name: string
  }) => {
    const saved = await api.saveProfile(value)
    setProfile(saved)
    setPage('dashboard')
    await refresh()
  }

  const startSync = async () => {
    setGlobalError('')
    try {
      await api.startSync()
      setSyncStatus({ ...syncStatus, status: 'queued', error: null })
    } catch (reason) {
      const message = reason instanceof Error ? reason.message : 'Could not start sync.'
      setGlobalError(message)
    }
  }

  const goPractice = (concept?: string) => {
    setPracticeConcept(concept)
    setPage('practice')
  }

  const generate = async (value: {
    easy_count: number
    medium_count: number
    hard_count: number
    concepts: string[]
    include_premium: boolean
  }) => {
    if (actionRunning.current) return
    actionRunning.current = true
    setWorking(true)
    setGlobalError('')
    try {
      const target = await api.createTarget(value)
      setSelectedTarget(target)
      setPage('results')
      try {
        await refresh(target.id)
      } catch (refreshReason) {
        setGlobalError(
          refreshReason instanceof Error
            ? `Target created, but tracker refresh failed: ${refreshReason.message}`
            : 'Target created, but tracker refresh failed.',
        )
      }
    } catch (reason) {
      setGlobalError(reason instanceof Error ? reason.message : 'Could not generate recommendations.')
    } finally {
      actionRunning.current = false
      setWorking(false)
    }
  }

  const updateTargetAction = async (
    recommendationId: number,
    action: 'replace' | 'dismiss' | 'feedback',
    feedback?: string,
  ) => {
    if (!selectedTarget) return
    if (actionRunning.current) return
    actionRunning.current = true
    setWorkingId(recommendationId)
    setGlobalError('')
    try {
      if (action === 'replace') {
        const target = await api.replace(selectedTarget.id, recommendationId)
        setSelectedTarget(target)
      } else if (action === 'dismiss') {
        await api.dismiss(selectedTarget.id, recommendationId)
      } else {
        await api.feedback(selectedTarget.id, recommendationId, feedback ?? '')
      }
      await refresh(selectedTarget.id)
    } catch (reason) {
      setGlobalError(reason instanceof Error ? reason.message : 'Could not update recommendation.')
    } finally {
      actionRunning.current = false
      setWorkingId(null)
    }
  }

  if (loading) {
    return <main className="boot-loading"><LoadingState label="Opening your logbook" /></main>
  }

  if (!profile?.configured) {
    return (
      <main className="setup-shell">
        {globalError && <p className="inline-error" role="alert">{globalError}</p>}
        <SetupForm
          profile={
            profile ?? {
              configured: false,
              username: null,
              cookies_configured: false,
              account_start_date: null,
              timezone_name: 'Asia/Kolkata',
            }
          }
          onSave={handleSaveProfile}
          onSync={startSync}
          syncStatus={syncStatus}
        />
      </main>
    )
  }

  return (
    <div className="app-shell" inert={selectedDay !== null}>
      <aside className="sidebar">
        <div className="brand-mark" aria-label="LeetCode practice logbook">LC</div>
        <nav aria-label="Main navigation">
          {navigation.map(({ id, label, icon: Icon }) => (
            <button
              className={`nav-link ${page === id ? 'active' : ''}`}
              key={id}
              type="button"
              aria-current={page === id ? 'page' : undefined}
              onClick={() => setPage(id)}
            >
              <Icon size={17} strokeWidth={1.8} />
              <span>{label}</span>
            </button>
          ))}
        </nav>
        <div className="sidebar-bottom">
          <span className="status-indicator" />
          <span>{profile.username}</span>
        </div>
      </aside>

      <div className="app-main">
        <header className="topbar">
          <div className="mobile-brand">LC <span>Practice logbook</span></div>
          <h1>{pageTitle(page)}</h1>
          <div className="topbar-actions">
            <button
              className="icon-button"
              type="button"
              aria-label={`Switch to ${theme === 'light' ? 'dark' : 'light'} theme`}
              onClick={() => setTheme((value) => (value === 'light' ? 'dark' : 'light'))}
            >
              {theme === 'light' ? <Moon size={17} /> : <Sun size={17} />}
            </button>
            <button
              className="button button-secondary sync-button"
              type="button"
              disabled={syncRunning}
              onClick={() => void startSync()}
            >
              <RefreshCw size={15} className={syncRunning ? 'spin' : ''} />
              {syncRunning ? 'Syncing' : 'Sync now'}
            </button>
          </div>
        </header>

        <main className="content">
          {globalError && (
            <div className="error-banner" role="alert">
              <span>{globalError}</span>
              <button className="text-button" type="button" onClick={() => void refresh()}>Retry</button>
            </div>
          )}
          {page === 'dashboard' && stats && history && (
            <Dashboard
              profile={profile}
              stats={stats}
              history={history}
              syncStatus={syncStatus}
              onSelectDay={setSelectedDay}
              onGoPractice={goPractice}
              onSync={startSync}
              syncing={syncRunning}
            />
          )}
          {page === 'timeline' && (
            <TimelinePage
              timeline={timeline}
              loading={timeline === null || timeline.year !== year}
              year={year}
              onYear={setYear}
              onSelectDay={setSelectedDay}
            />
          )}
          {page === 'skills' && (
            <SkillsPage
              concepts={concepts}
              patterns={patterns}
              loading={false}
              onPractice={(concept) => goPractice(concept)}
            />
          )}
          {page === 'practice' && (
            <PracticePage
              concepts={concepts}
              initialConcept={practiceConcept}
              onGenerate={generate}
              working={working}
            />
          )}
          {page === 'results' && (
            <ResultsPage
              target={selectedTarget}
              concepts={concepts}
              patternNames={patterns}
              workingId={workingId}
              onReplace={(id) => updateTargetAction(id, 'replace')}
              onDismiss={(id) => updateTargetAction(id, 'dismiss')}
              onFeedback={(id, feedback) => updateTargetAction(id, 'feedback', feedback)}
            />
          )}
          {page === 'history' && (
            <HistoryPage
              targets={targets}
              concepts={concepts}
              onOpen={(target) => {
                setSelectedTarget(target)
                setPage('results')
              }}
            />
          )}
          {page === 'settings' && (
            <div className="settings-layout">
              <div className="page-stack">
                <SetupForm
                  profile={profile}
                  onSave={handleSaveProfile}
                  onSync={startSync}
                  syncStatus={syncStatus}
                />
                <ImportPanel onImported={refresh} />
              </div>
              <div className="page-stack">
                <section className="section-block">
                  <h2>Pattern labels</h2>
                  <p className="muted">
                    Labels come from the editable taxonomy and LeetCode topic tags.
                    Unlabelled problems stay unlabelled.
                  </p>
                  <p>{unlabelledCount} problems are unlabelled.</p>
                  <button className="button button-secondary" type="button" onClick={() => setPage('timeline')}>
                    Review labels from timeline
                  </button>
                </section>
              </div>
            </div>
          )}
        </main>
      </div>
      {selectedDay && (
        <DayPanel
          key={selectedDay}
          day={selectedDay}
          patterns={patterns}
          timezone={profile.timezone_name ?? 'Asia/Kolkata'}
          onClose={closeDayPanel}
          onRefresh={refresh}
        />
      )}
    </div>
  )
}

export default App
