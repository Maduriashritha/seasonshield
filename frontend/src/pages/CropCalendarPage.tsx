/**
 * Crop Calendar page — integrates real backend endpoints:
 * - GET /crop-stages                                 (V1 observed 2025 dry-spell overlap with critical stages)
 * - GET /dry-spells                                  (V1 dry-spell summary)
 * - GET /api/v2/farms/{id}/season-plan               (M2 persisted plan tasks when authenticated)
 * - PATCH /api/v2/farms/{id}/season-plan/tasks/{tid} (M2 append-only task event update)
 */

import { useState } from 'react'
import { useAuth } from '../contexts/AuthContext'
import { useWorkspace } from '../contexts/WorkspaceContext'
import { dateKey, formatDay, parseDay, type Context } from '../demo'
import { apiBase, v1Api, v2Api, type TaskStatus } from '../lib/api'
import { useLiveQuery, useResolvedCoords } from '../lib/liveData'
import { Badge, Empty, ErrorCard, Icon, LoadingCard, Notice, Panel, Title, field, quiet } from '../components/ui'

export function CropCalendarPage({
  context,
  update,
  now,
  notify,
  inspector,
}: {
  context: Context
  update: (v: Partial<Context>) => void
  now: Date
  notify: (msg: string) => void
  inspector: React.ReactNode
}) {
  const { isAuthenticated } = useAuth()
  const { farm } = useWorkspace()
  const { coords, resolving, error: coordError } = useResolvedCoords(context)
  const [offset, setOffset] = useState(0)
  const [taskBusy, setTaskBusy] = useState<string | null>(null)

  const month = new Date(now.getFullYear(), now.getMonth() + offset, 1)
  const daysInMonth = new Date(month.getFullYear(), month.getMonth() + 1, 0).getDate()

  const enabled = !!apiBase && !!coords && !!context.sowing
  const lat = coords?.latitude ?? 0
  const lon = coords?.longitude ?? 0

  const stagesQ = useLiveQuery(
    `crop-stages:${lat}:${lon}:${context.crop}:${context.sowing}`,
    sig => v1Api.cropStages({ latitude: lat, longitude: lon, crop: context.crop, sowing_date: context.sowing }, sig),
    enabled,
  )

  const planQ = useLiveQuery(
    `season-plan:${farm?.id ?? ''}`,
    sig => v2Api.planning.getSeasonPlan(farm!.id, undefined, sig),
    !!apiBase && isAuthenticated && !!farm,
  )

  const criticalStages = stagesQ.data?.critical_stages ?? []
  const exposedDates = new Set(
    criticalStages
      .filter(s => s.dry_spell_overlap === true && typeof s.historical_stage_date === 'string')
      .map(s => String(s.historical_stage_date)),
  )
  const planTasks = Array.isArray(planQ.data?.tasks)
    ? (planQ.data!.tasks as Array<Record<string, unknown>>)
    : []

  async function changeTaskStatus(taskId: string, status: TaskStatus) {
    if (!farm) return
    setTaskBusy(taskId)
    try {
      await v2Api.planning.updateTask(farm.id, taskId, { status })
      notify(`Task marked ${status}`)
      planQ.refresh()
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Unable to update task status.')
    } finally {
      setTaskBusy(null)
    }
  }

  return (
    <>
      <Panel className="p-4 sm:p-5">
        <Title
          title="Critical crop-stage overlap (observed 2025)"
          description={
            stagesQ.data
              ? `${stagesQ.data.crop} · convention: ${stagesQ.data.crop_day_convention} · ${String(stagesQ.data.exposed_critical_stages)}/${String(stagesQ.data.total_critical_stages)} critical stages overlapped observed 2025 dry spells`
              : 'Uses real GET /crop-stages response from observed 2025 IMD rainfall.'
          }
          action={stagesQ.data && <Badge tone={stagesQ.data.exposed_critical_stages > 0 ? 'amber' : 'green'}>{String(stagesQ.data.data_type ?? 'HISTORICAL_OVERLAP_ANALYSIS')}</Badge>}
        />
        <label className="mt-4 grid max-w-56 gap-1.5 text-sm font-semibold">
          Sowing date
          <input type="date" className={field} value={context.sowing} onChange={e => e.target.value && update({ sowing: e.target.value })} />
        </label>

        {!apiBase && <div className="mt-4"><Empty icon="calendar" title="Backend URL not configured" text="Configure VITE_API_BASE_URL to fetch verified critical crop-stage overlap data." /></div>}
        {resolving && <div className="mt-4"><LoadingCard label={`Resolving coordinates for ${context.district}…`} /></div>}
        {coordError && <div className="mt-4"><ErrorCard title="Coordinates unavailable" error={coordError} /></div>}
        {stagesQ.loading && <div className="mt-4"><LoadingCard label="Loading critical crop-stage analysis…" /></div>}
        {stagesQ.error && <div className="mt-4"><ErrorCard title="Crop stage analysis failed" error={stagesQ.error} onRetry={stagesQ.refresh} /></div>}

        {stagesQ.data && !stagesQ.loading && (
          <ol className="mt-5 grid gap-2.5 sm:grid-cols-2 lg:grid-cols-4">
            {criticalStages.map(stage => {
              const overlap = stage.dry_spell_overlap === true
              const histDate = typeof stage.historical_stage_date === 'string' ? stage.historical_stage_date : '—'
              const cov = String(stage.coverage_status ?? 'UNKNOWN')
              return (
                <li
                  key={String(stage.crop_day)}
                  className={`rounded-xl border p-3.5 text-sm ${overlap ? 'border-[#d9a251] bg-[#fff8ec]' : 'border-line bg-subtle'}`}
                >
                  <div className="flex flex-wrap items-center justify-between gap-1.5">
                    <strong>Crop day {String(stage.crop_day)}</strong>
                    <Badge tone={overlap ? 'amber' : cov === 'AVAILABLE' ? 'green' : 'neutral'}>
                      {overlap ? 'Dry-spell overlap' : cov === 'AVAILABLE' ? 'No overlap' : cov}
                    </Badge>
                  </div>
                  <p className="mt-1 text-muted">Analogue date: {histDate !== '—' ? formatDay(parseDay(histDate)) : '—'} ({histDate})</p>
                  {stage.overlapping_events.length > 0 && (
                    <ul className="mt-2 space-y-1 text-xs text-muted">
                      {stage.overlapping_events.map((ev, i) => (
                        <li key={i}>
                          {ev.start_date} – {ev.end_date}: <strong>{ev.overlap_days}d overlap</strong> ({ev.duration_days}d spell)
                        </li>
                      ))}
                    </ul>
                  )}
                </li>
              )
            })}
          </ol>
        )}
      </Panel>

      <Panel className="p-4 sm:p-5">
        <Title
          title="Calendar reference"
          description="Today is outlined; 2025 historical analogue dates with dry-spell overlap are shaded when viewing that month."
          action={
            <div className="flex gap-1">
              <button type="button" className={quiet} aria-label="Previous month" onClick={() => setOffset(o => o - 1)}>
                <Icon name="right" className="rotate-180" size={16} />
              </button>
              <button type="button" className={quiet} aria-label="Next month" onClick={() => setOffset(o => o + 1)}>
                <Icon name="right" size={16} />
              </button>
            </div>
          }
        />
        <div className="mt-4 max-w-2xl">
          <h3 className="font-heading text-lg font-extrabold">{month.toLocaleDateString('en-IN', { month: 'long', year: 'numeric' })}</h3>
          <div className="mt-2 grid grid-cols-7 gap-1 text-center text-sm">
            {['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'].map(d => (
              <b className="py-1 text-muted" key={d}>{d}</b>
            ))}
            {Array.from({ length: month.getDay() }, (_, i) => <span key={`pad-${i}`} />)}
            {Array.from({ length: daysInMonth }, (_, i) => {
              const dt = new Date(month.getFullYear(), month.getMonth(), i + 1, 12)
              const dk = dateKey(dt)
              const today = dk === dateKey(now)
              const hasOverlap = exposedDates.has(dk)
              return (
                <span
                  key={dk}
                  aria-current={today ? 'date' : undefined}
                  title={hasOverlap ? 'Historical dry-spell overlap analogue date' : undefined}
                  className={`rounded-lg border py-2 ${today ? 'border-brand font-bold' : 'border-line'} ${hasOverlap ? 'bg-sage text-brand' : 'bg-panel'}`}
                >
                  {i + 1}
                </span>
              )
            })}
          </div>
        </div>
      </Panel>

      {isAuthenticated && farm && (
        <Panel className="p-4 sm:p-5">
          <Title
            title={`Saved plan tasks · ${farm.name}`}
            description="Persisted Milestone 2 task status via append-only audit events."
            action={planQ.data && <Badge tone="green">Version {String(planQ.data.version_num ?? '—')}</Badge>}
          />
          {planQ.loading && <div className="mt-3"><LoadingCard label="Loading saved season plan…" /></div>}
          {planQ.error && (
            <p className="mt-3 text-sm text-muted">
              No saved plan tasks yet ({planQ.error}). Create version 1 from Dashboard → Season Plan.
            </p>
          )}
          {planTasks.length > 0 && (
            <ul className="mt-3 divide-y divide-line text-sm">
              {planTasks.map(t => {
                const id = String(t.task_id ?? t.id ?? '')
                const status = String(t.current_status ?? t.initial_status ?? 'pending') as TaskStatus
                const label = String(t.action_text ?? t.title ?? 'Task')
                const meta = [
                  t.stage_name ? String(t.stage_name) : '',
                  t.das !== undefined ? `DAS ${String(t.das)}` : '',
                  t.due_date ? String(t.due_date) : '',
                ].filter(Boolean).join(' · ')
                return (
                  <li key={id} className="flex flex-wrap items-center justify-between gap-3 py-3">
                    <div className="min-w-0 flex-1">
                      <strong className="block break-words">{label}</strong>
                      <span className="text-xs text-muted">{meta}</span>
                    </div>
                    <select
                      aria-label={`Status for ${label}`}
                      className={`${field} max-w-36`}
                      value={status}
                      disabled={taskBusy === id}
                      onChange={e => void changeTaskStatus(id, e.target.value as TaskStatus)}
                    >
                      {(['pending', 'due', 'completed', 'skipped'] as const).map(st => (
                        <option key={st} value={st}>{st}</option>
                      ))}
                    </select>
                  </li>
                )
              })}
            </ul>
          )}
        </Panel>
      )}

      <Notice>
        <strong>Historical risk overlap:</strong> Evaluated against observed 2025 Kharif IMD rainfall using the Days-After-Sowing (Day 0) convention. Missing coverage is reported explicitly as <code>OUTSIDE_OBSERVATION_PERIOD</code>; overlap is not a prediction of crop damage.
      </Notice>
      {inspector}
    </>
  )
}
