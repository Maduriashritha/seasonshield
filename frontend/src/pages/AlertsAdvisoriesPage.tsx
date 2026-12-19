/**
 * Alerts & Advisories page — dual-mode real backend integration:
 * - Signed-in (V2 M4): GET /api/v2/alerts, POST /api/v2/alerts/{id}/acknowledge,
 *                      GET /api/v2/notifications, POST /api/v2/notifications/{id}/read,
 *                      POST /api/v2/notifications/read-all
 * - Guest (V1):        GET /alerts (historical dry-spell overlaps) via shared feed state
 */

import { useState } from 'react'
import { useAuth } from '../contexts/AuthContext'
import { useWorkspace } from '../contexts/WorkspaceContext'
import { dateKey, type Context } from '../demo'
import { apiBase, v2Api, type V2AlertItem } from '../lib/api'
import { riskBandTone, useLiveQuery } from '../lib/liveData'
import { severities, timeLabel, type InboxItem } from '../feeds'
import { Badge, Empty, ErrorCard, Icon, LoadingCard, Notice, Panel, Select, Title, field, primary, quiet } from '../components/ui'

type GuestFeed = {
  items: InboxItem[]
  loading: boolean
  error?: string
  refresh: () => void
}

export function AlertsAdvisoriesPage({
  context,
  guestFeed,
  isRead,
  markRead,
  notify,
  openAuth,
  inspector,
}: {
  context: Context
  guestFeed: GuestFeed
  isRead: (id: string) => boolean
  markRead: (ids: string[]) => void
  notify: (msg: string) => void
  openAuth: () => void
  inspector: React.ReactNode
}) {
  const { isAuthenticated } = useAuth()
  const { farm } = useWorkspace()
  const [severity, setSeverity] = useState('All severities')
  const [dateFilter, setDateFilter] = useState('')
  const [busyId, setBusyId] = useState<string | null>(null)

  const v2AlertsQ = useLiveQuery(
    `v2-alerts:${farm?.id ?? 'all'}:${severity}`,
    sig =>
      v2Api.alerts.list(
        {
          farm_id: farm?.id,
          severity: severity === 'All severities' ? undefined : severity.toUpperCase(),
          limit: 50,
        },
        sig,
      ),
    !!apiBase && isAuthenticated,
  )

  const v2NotifQ = useLiveQuery(
    `v2-notifs:${farm?.id ?? 'all'}`,
    sig => v2Api.alerts.notifications({ farm_id: farm?.id, limit: 50 }, sig),
    !!apiBase && isAuthenticated,
  )

  async function actOnAlert(alert: V2AlertItem, action: 'acknowledge' | 'dismiss') {
    setBusyId(alert.alert_id)
    try {
      await v2Api.alerts.acknowledge(alert.alert_id, action)
      notify(`Alert ${action}d`)
      v2AlertsQ.refresh()
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Unable to update alert.')
    } finally {
      setBusyId(null)
    }
  }

  async function readAllV2() {
    try {
      const res = await v2Api.alerts.markAllRead(farm?.id)
      notify(`Marked ${res.marked_read_count} notification(s) read`)
      v2NotifQ.refresh()
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Unable to mark notifications read.')
    }
  }

  async function readOneV2(id: string) {
    setBusyId(id)
    try {
      await v2Api.alerts.markNotificationRead(id)
      v2NotifQ.refresh()
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Unable to mark notification read.')
    } finally {
      setBusyId(null)
    }
  }

  const shownGuest = guestFeed.items.filter(
    a => (severity === 'All severities' || a.severity === severity) && (!dateFilter || (a.at && dateKey(new Date(a.at)) === dateFilter)),
  )

  const v2Alerts = (v2AlertsQ.data?.alerts ?? []).filter(
    a => !dateFilter || dateKey(new Date(a.assessed_at_utc)) === dateFilter,
  )

  return (
    <>
      <Panel className="p-4 sm:p-5">
        <Title
          title={isAuthenticated ? 'Persistent alerts & inbox (V2)' : 'Historical dry-spell alerts (V1)'}
          description={
            isAuthenticated
              ? `Owner-scoped Milestone 4 alerts${farm ? ` for ${farm.name}` : ' across your saved farms'}.`
              : `${context.district} · ${context.crop} · Sowing ${context.sowing}. Only real records returned by FastAPI are shown.`
          }
          action={
            <div className="flex flex-wrap gap-2">
              {isAuthenticated ? (
                <>
                  <button type="button" className={quiet} onClick={() => { v2AlertsQ.refresh(); v2NotifQ.refresh() }}>Refresh</button>
                  <button type="button" className={quiet} onClick={readAllV2}>Mark all read</button>
                </>
              ) : (
                <>
                  <button type="button" className={quiet} onClick={guestFeed.refresh}>Refresh</button>
                  {apiBase && <button type="button" className={primary} onClick={openAuth}>Sign in for V2 alerts</button>}
                </>
              )}
            </div>
          }
        />
        <div className="mt-4 grid gap-2 sm:grid-cols-2 lg:max-w-md">
          <Select label="Severity" value={severity} options={['All severities', ...severities]} onChange={setSeverity} />
          <label className="grid min-w-0 gap-1.5 text-sm font-semibold">
            Date
            <input className={field} type="date" value={dateFilter} onChange={e => setDateFilter(e.target.value)} />
          </label>
        </div>
      </Panel>

      {isAuthenticated ? (
        <>
          {v2AlertsQ.loading && <LoadingCard label="Loading persistent V2 alerts…" />}
          {v2AlertsQ.error && <ErrorCard title="Could not load V2 alerts" error={v2AlertsQ.error} onRetry={v2AlertsQ.refresh} />}
          {!v2AlertsQ.loading && !v2AlertsQ.error && !v2Alerts.length && (
            <Empty icon="bell" title="No persistent V2 alerts" text="Reassessment jobs generate alerts when risk meaningfully changes or escalates." />
          )}
          <div className="grid gap-3">
            {v2Alerts.map(a => (
              <article key={a.alert_id} className="min-w-0 rounded-2xl border border-line bg-panel p-4 shadow-panel">
                <div className="flex flex-wrap items-center gap-2">
                  <Badge tone={riskBandTone(a.severity)}>{a.severity}</Badge>
                  <Badge tone="neutral">{a.hazard_type}</Badge>
                  <Badge tone="blue">{a.status}</Badge>
                  <span className="text-xs text-muted">{timeLabel(a.assessed_at_utc)}</span>
                </div>
                <h3 className="mt-2 font-heading text-base font-extrabold">{a.title}</h3>
                <p className="mt-1 text-sm text-muted"><strong>What changed:</strong> {a.what_changed}</p>
                <p className="mt-1 text-sm text-muted"><strong>Why triggered:</strong> {a.why_triggered}</p>
                <p className="mt-1 text-sm"><strong className="text-ink">Action:</strong> {a.recommended_action}</p>
                <p className="mt-1 text-xs text-muted">Source: {a.data_source} · {a.uncertainty_note}</p>
                {a.status !== 'resolved' && (
                  <div className="mt-3 flex flex-wrap gap-2">
                    <button type="button" className={quiet} disabled={busyId === a.alert_id || a.status === 'acknowledged'} onClick={() => actOnAlert(a, 'acknowledge')}>
                      Acknowledge
                    </button>
                    <button type="button" className={quiet} disabled={busyId === a.alert_id || a.status === 'dismissed'} onClick={() => actOnAlert(a, 'dismiss')}>
                      Dismiss
                    </button>
                  </div>
                )}
              </article>
            ))}
          </div>

          {v2NotifQ.data && v2NotifQ.data.notifications.length > 0 && (
            <Panel className="p-4 sm:p-5">
              <Title title="Notification inbox (V2)" description={`${v2NotifQ.data.total} item(s) persisted in database.`} />
              <ul className="mt-3 divide-y divide-line text-sm">
                {v2NotifQ.data.notifications.map(n => (
                  <li key={n.notification_id} className="flex flex-wrap items-center justify-between gap-2 py-2.5">
                    <div className="min-w-0 flex-1">
                      <strong className={n.is_read ? 'text-muted' : 'text-ink'}>{n.title}</strong>
                      <p className="text-xs text-muted">{n.body}</p>
                    </div>
                    {!n.is_read && (
                      <button type="button" className={quiet} disabled={busyId === n.notification_id} onClick={() => readOneV2(n.notification_id)}>
                        Mark read
                      </button>
                    )}
                  </li>
                ))}
              </ul>
            </Panel>
          )}
        </>
      ) : (
        <>
          {guestFeed.loading && <LoadingCard label="Checking V1 /alerts for historical dry-spell overlaps…" />}
          {guestFeed.error && <ErrorCard title="Could not load V1 alerts" error={guestFeed.error} onRetry={guestFeed.refresh} />}
          {!guestFeed.loading && !guestFeed.error && !shownGuest.length && (
            <Empty icon="bell" title={apiBase ? 'No matching alerts' : 'Backend URL not configured'} text={apiBase ? 'No historical dry-spell overlap alerts matched this filter.' : 'Configure VITE_API_BASE_URL to fetch backend alerts.'} />
          )}
          <div className="grid gap-3">
            {shownGuest.map(item => {
              const seen = isRead(item.id)
              return (
                <article key={item.id} className={`min-w-0 rounded-2xl border border-line p-4 ${seen ? 'bg-panel' : 'bg-subtle'}`}>
                  <div className="flex flex-wrap items-center gap-2">
                    <Badge tone={riskBandTone(item.severity)}>{item.severity}</Badge>
                    <span className="text-xs font-semibold text-muted">{item.type}</span>
                    {!seen && <Badge tone="green">Unread</Badge>}
                  </div>
                  <h3 className="mt-1.5 font-heading text-base font-extrabold">{item.title}</h3>
                  <p className="mt-1 text-xs text-muted">{item.place}{item.crop ? ` · ${item.crop}` : ''} · {timeLabel(item.at)}</p>
                  <p className="mt-2 text-sm leading-6">{item.description}</p>
                  <p className="mt-1 text-sm text-muted"><strong className="text-ink">Action: </strong>{item.action ?? 'No recommended action included.'}</p>
                  {!seen && (
                    <div className="mt-2">
                      <button type="button" className={quiet} onClick={() => markRead([item.id])}>
                        <Icon name="check" size={15} /> Mark as read
                      </button>
                    </div>
                  )}
                </article>
              )
            })}
          </div>
          <Notice>Guest mode reads V1 historical dry-spell alerts. Sign in to view persistent V2 automated alerts, acknowledge/dismiss actions, and database-backed notification read state.</Notice>
        </>
      )}
      {inspector}
    </>
  )
}
