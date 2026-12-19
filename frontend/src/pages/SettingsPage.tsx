/**
 * Settings page — integrates real V2 preferences, auth status, push readiness, and health:
 * - GET /health                                    (live backend health)
 * - GET / PUT /api/v2/notifications/preferences    (M4 owner-scoped JWT notification prefs)
 * - GET /api/v2/push/vapid-public-key              (M5 read-only readiness; SW/HTTPS required)
 */

import { useEffect, useState } from 'react'
import { useAuth } from '../contexts/AuthContext'
import { useWorkspace } from '../contexts/WorkspaceContext'
import type { Context } from '../demo'
import { SUPPORTED_CROPS, apiBase, v2Api, type HealthResponse, type NotificationPreferences } from '../lib/api'
import { useLiveQuery } from '../lib/liveData'
import { types, type NotificationType } from '../feeds'
import { Badge, ErrorCard, Icon, Modal, Notice, Panel, Select, Title, field, primary, quiet } from '../components/ui'

const ALL_V2_HAZARDS = [
  'DELAYED_MONSOON_ONSET',
  'DRY_SPELL_ML_14D',
  'EXCESS_RAIN_ML_14D',
  'FORECAST_HEAVY_RAIN_7D',
  'HEAT_STRESS_FORECAST_7D',
  'SEASON_PLAN_CHANGE',
]

export function SettingsPage({
  context,
  update,
  imperial,
  setImperial,
  dark,
  setDark,
  status,
  health,
  notify,
  notifications,
  setNotifications,
  openAuth,
}: {
  context: Context
  update: (v: Partial<Context>) => void
  imperial: boolean
  setImperial: (v: boolean) => void
  dark: boolean
  setDark: (v: boolean) => void
  status: string
  health: HealthResponse | null
  notify: (v: string) => void
  notifications: NotificationType[]
  setNotifications: (v: NotificationType[]) => void
  openAuth: () => void
}) {
  const { isAuthenticated, user, logout } = useAuth()
  const { districtOptions } = useWorkspace()
  const [confirm, setConfirm] = useState(false)

  const prefsQ = useLiveQuery(
    `v2-prefs:${user?.id ?? ''}`,
    sig => v2Api.alerts.getPreferences(sig),
    !!apiBase && isAuthenticated,
  )
  const vapidQ = useLiveQuery(
    'v2-vapid-check',
    sig => v2Api.push.vapidPublicKey(sig),
    !!apiBase,
  )

  const [v2Prefs, setV2Prefs] = useState<Omit<NotificationPreferences, 'user_id'> | null>(null)
  const [savingPrefs, setSavingPrefs] = useState(false)
  const [prefsError, setPrefsError] = useState('')

  useEffect(() => {
    if (prefsQ.data) {
      setV2Prefs({
        enabled_hazards: prefsQ.data.enabled_hazards,
        min_severity: prefsQ.data.min_severity,
        allow_mute_critical: prefsQ.data.allow_mute_critical,
        quiet_hours_start_ist: prefsQ.data.quiet_hours_start_ist,
        quiet_hours_end_ist: prefsQ.data.quiet_hours_end_ist,
      })
    }
  }, [prefsQ.data])

  async function saveV2Prefs() {
    if (!v2Prefs) return
    setSavingPrefs(true)
    setPrefsError('')
    try {
      await v2Api.alerts.updatePreferences(v2Prefs)
      notify('V2 notification preferences saved to database')
      prefsQ.refresh()
    } catch (err) {
      setPrefsError(err instanceof Error ? err.message : 'Unable to save preferences.')
    } finally {
      setSavingPrefs(false)
    }
  }

  return (
    <>
      <div className="grid gap-4 lg:grid-cols-2">
        <Panel className="p-4 sm:p-5">
          <Title title="General" description="District, crop, and season persist locally in your browser." />
          <div className="mt-4 grid gap-3 sm:grid-cols-2">
            <Select label="Default district" value={context.district} options={districtOptions} onChange={district => update({ district })} />
            <Select label="Default crop" value={context.crop} options={[...SUPPORTED_CROPS]} onChange={crop => update({ crop })} />
            <Select label="Units" value={imperial ? 'Imperial' : 'Metric'} options={['Metric', 'Imperial']} onChange={v => setImperial(v === 'Imperial')} />
            <Select label="Appearance" value={dark ? 'Dark' : 'Light'} options={['Light', 'Dark']} onChange={v => setDark(v === 'Dark')} />
          </div>
        </Panel>

        <Panel className="p-4 sm:p-5">
          <Title title="Account (V2 JWT Auth)" description="Authenticated accounts persist farms, plans, alerts, and preferences." />
          <div className="mt-4 grid gap-3 text-sm">
            {isAuthenticated && user ? (
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-line bg-subtle p-3">
                <div>
                  <strong className="block">{user.display_name}</strong>
                  <span className="text-xs text-muted">{user.email}</span>
                </div>
                <button type="button" className={quiet} onClick={() => { logout(); notify('Signed out') }}>Sign out</button>
              </div>
            ) : (
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-line bg-subtle p-3">
                <span className="text-muted">Viewing as guest. Sign in or register to unlock V2 persistence.</span>
                <button type="button" className={primary} onClick={openAuth}>Sign in / Register</button>
              </div>
            )}
            <p className="text-xs text-muted">
              Note: Profile editing, password change, and <code>GET /api/v2/auth/me</code> are not implemented on the backend yet.
            </p>
          </div>
        </Panel>

        <Panel className="p-4 sm:p-5">
          <Title title="In-app notification filters (local tab)" description="Controls which alert categories display in the notification drawer." />
          <fieldset className="mt-3 grid grid-cols-1 gap-x-2 sm:grid-cols-2">
            <legend className="text-sm font-bold">In-app notification types</legend>
            {types.map(type => (
              <label key={type} className="flex min-h-11 items-center gap-2 text-sm font-medium">
                <input
                  type="checkbox"
                  checked={notifications.includes(type)}
                  onChange={e => {
                    setNotifications(e.target.checked ? [...notifications, type] : notifications.filter(v => v !== type))
                    notify('In-app filters updated')
                  }}
                  className="size-5 shrink-0 accent-[#285c49]"
                />
                {type}
              </label>
            ))}
          </fieldset>
        </Panel>

        <Panel className="p-4 sm:p-5">
          <Title title="Server notification preferences (M4)" description="Persisted per account via PUT /api/v2/notifications/preferences." />
          {!isAuthenticated ? (
            <div className="mt-3"><Notice>Sign in to manage persisted M4 alert categories, severity thresholds, and IST quiet hours.</Notice></div>
          ) : prefsQ.error ? (
            <div className="mt-3"><ErrorCard title="Preferences unavailable" error={prefsQ.error} onRetry={prefsQ.refresh} /></div>
          ) : v2Prefs ? (
            <div className="mt-3 grid gap-3 text-sm">
              <div className="grid grid-cols-1 gap-1 sm:grid-cols-2">
                {ALL_V2_HAZARDS.map(hz => (
                  <label key={hz} className="flex min-h-9 items-center gap-2 text-xs font-semibold">
                    <input
                      type="checkbox"
                      checked={v2Prefs.enabled_hazards.includes(hz)}
                      onChange={e =>
                        setV2Prefs({
                          ...v2Prefs,
                          enabled_hazards: e.target.checked
                            ? [...v2Prefs.enabled_hazards, hz]
                            : v2Prefs.enabled_hazards.filter(x => x !== hz),
                        })
                      }
                      className="size-4 accent-[#285c49]"
                    />
                    {hz}
                  </label>
                ))}
              </div>
              <div className="grid grid-cols-2 gap-2">
                <label className="grid gap-1 text-xs font-semibold">
                  Min severity
                  <select className={field} value={v2Prefs.min_severity} onChange={e => setV2Prefs({ ...v2Prefs, min_severity: e.target.value as NotificationPreferences['min_severity'] })}>
                    {(['INFO', 'MODERATE', 'HIGH', 'CRITICAL'] as const).map(s => <option key={s} value={s}>{s}</option>)}
                  </select>
                </label>
                <label className="flex items-end gap-2 pb-2.5 text-xs font-semibold">
                  <input type="checkbox" checked={v2Prefs.allow_mute_critical} onChange={e => setV2Prefs({ ...v2Prefs, allow_mute_critical: e.target.checked })} className="size-4 accent-[#285c49]" />
                  Allow muting CRITICAL
                </label>
              </div>
              {prefsError && <p role="alert" className="text-xs font-semibold text-[#8b382e]">{prefsError}</p>}
              <button type="button" className={primary} disabled={savingPrefs} onClick={saveV2Prefs}>
                {savingPrefs ? 'Saving…' : 'Save server preferences'}
              </button>
            </div>
          ) : (
            <p className="mt-3 text-sm text-muted">Loading server preferences…</p>
          )}
        </Panel>

        <Panel className="p-4 sm:p-5">
          <Title title="Browser push readiness (M5)" />
          <div className="mt-3 rounded-xl border border-line bg-subtle p-3 text-sm">
            <div className="flex flex-wrap items-center gap-2">
              <strong>Web Push API</strong>
              <Badge tone={vapidQ.data?.enabled ? 'blue' : 'neutral'}>
                {vapidQ.data?.enabled ? 'Backend VAPID configured' : 'Backend unconfigured (503)'}
              </Badge>
            </div>
            <p className="mt-1.5 text-xs leading-5 text-muted">
              Browser push subscription registration is intentionally disabled until served over HTTPS with a deployed Service Worker and explicit user permission. SeasonShield never prompts automatically.
            </p>
          </div>
        </Panel>

        <Panel className="p-4 sm:p-5">
          <Title title="System status" />
          <dl className="mt-3 divide-y divide-line text-sm">
            {[
              ['API connection', status],
              ['Backend status', health?.status ?? 'Unchecked'],
              ['IMD 2025 dataset', health ? (health.dataset_available ? 'Available' : 'Missing') : 'Unchecked'],
              ['ML runtime (.venv-ml)', health ? (health.ml_runtime_available ? 'Ready' : 'Unavailable') : 'Unchecked'],
              ['Gemini configuration', health ? (health.gemini_configured ? 'Configured (backend env)' : 'Not configured') : 'Unchecked'],
            ].map(([label, value]) => (
              <div className="flex justify-between gap-3 py-2" key={label}>
                <dt className="font-semibold">{label}</dt>
                <dd className="text-right text-muted">{value}</dd>
              </div>
            ))}
          </dl>
          <a href="#sources" className="mt-2 inline-flex min-h-11 items-center font-semibold text-brand hover:underline">
            Data transparency <Icon name="arrow" size={16} className="ml-2" />
          </a>
        </Panel>
      </div>

      <div><button type="button" onClick={() => setConfirm(true)} className={quiet}>Reset appearance and units</button></div>
      {confirm && (
        <Modal title="Reset display preferences?" close={() => setConfirm(false)}>
          <p className="mb-4 text-sm text-muted">Return to light mode and metric units. Your farm context will stay unchanged.</p>
          <div className="flex gap-2">
            <button type="button" className={primary} onClick={() => { setDark(false); setImperial(false); setConfirm(false); notify('Display preferences reset') }}>Reset preferences</button>
            <button type="button" className={quiet} onClick={() => setConfirm(false)}>Cancel</button>
          </div>
        </Modal>
      )}
    </>
  )
}
