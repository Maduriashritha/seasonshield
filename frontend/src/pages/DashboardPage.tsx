/**
 * Dashboard page — live integration with:
 * - GET /health                                    (dataset, ML runtime, Gemini status)
 * - GET /hybrid-risk                               (ML 14d probs, heuristic risk, stress index)
 * - GET /weather/forecast                          (Open-Meteo live chart)
 * - GET /crop-stages                               (observed 2025 critical-stage overlap)
 * - GET /api/v2/farms/{id}/season-plan             (M2 persisted plan when signed in)
 * - POST /api/v2/farms/{id}/season-plan/reassess   (M2 create/update immutable plan version)
 */

import { useMemo, useState } from 'react'
import { useAuth } from '../contexts/AuthContext'
import { useWorkspace } from '../contexts/WorkspaceContext'
import { formatDay, parseDay, type Context } from '../demo'
import { apiBase, v1Api, v2Api, type HealthResponse } from '../lib/api'
import { formatPct, riskBandTone, useLiveQuery, useResolvedCoords } from '../lib/liveData'
import type { InboxItem } from '../feeds'
import { Badge, Empty, ErrorCard, Icon, LoadingCard, Panel, Title, button, panel, pillStyles, primary, quiet } from '../components/ui'
import { LiveWeatherChart } from './LiveWeatherChart'

const getGreeting = (now: Date) => (now.getHours() < 12 ? 'Good morning' : now.getHours() < 17 ? 'Good afternoon' : 'Good evening')

export function DashboardPage({
  context,
  now,
  imperial,
  status,
  health,
  alerts,
  farmContextBar,
  notify,
  openAuth,
}: {
  context: Context
  now: Date
  imperial: boolean
  status: string
  health: HealthResponse | null
  alerts: InboxItem[]
  farmContextBar: React.ReactNode
  notify: (msg: string) => void
  openAuth: () => void
}) {
  const { isAuthenticated } = useAuth()
  const { farm } = useWorkspace()
  const { coords, resolving, error: coordError } = useResolvedCoords(context)
  const [reassessBusy, setReassessBusy] = useState(false)

  const enabled = !!apiBase && !!coords && !!context.sowing
  const lat = coords?.latitude ?? 0
  const lon = coords?.longitude ?? 0
  const acreageNum = context.acreage && Number(context.acreage) > 0 ? Number(context.acreage) : 1

  const hybridQ = useLiveQuery(
    `dash-hybrid:${lat}:${lon}:${context.crop}:${context.sowing}:${acreageNum}`,
    sig => v1Api.hybridRisk({ latitude: lat, longitude: lon, crop: context.crop, sowing_date: context.sowing, acreage: acreageNum }, sig),
    enabled,
  )

  const fcstQ = useLiveQuery(
    `dash-fcst:${lat}:${lon}`,
    sig => v1Api.weatherForecast({ latitude: lat, longitude: lon, forecast_days: 7 }, sig),
    enabled,
  )

  const stagesQ = useLiveQuery(
    `dash-stages:${lat}:${lon}:${context.crop}:${context.sowing}`,
    sig => v1Api.cropStages({ latitude: lat, longitude: lon, crop: context.crop, sowing_date: context.sowing }, sig),
    enabled,
  )

  const planQ = useLiveQuery(
    `dash-plan:${farm?.id ?? ''}`,
    sig => v2Api.planning.getSeasonPlan(farm!.id, undefined, sig),
    !!apiBase && isAuthenticated && !!farm,
  )

  const forecastPoints = useMemo(
    () =>
      (fcstQ.data?.records ?? []).map(r => ({
        date: r.date,
        forecast: true,
        max: typeof r.temp_max_c === 'number' ? r.temp_max_c : null,
        min: typeof r.temp_min_c === 'number' ? r.temp_min_c : null,
        rain: typeof r.precipitation_mm === 'number' ? r.precipitation_mm : null,
        humidity: typeof r.relative_humidity_pct === 'number' ? r.relative_humidity_pct : null,
      })),
    [fcstQ.data],
  )

  async function triggerReassess() {
    if (!farm) return
    setReassessBusy(true)
    try {
      await v2Api.planning.reassess(farm.id, {
        include_live_forecast: true,
        include_ml_signals: true,
        dry_run: false,
        reason: 'Manual reassessment from Dashboard',
      })
      notify('New season plan version saved')
      planQ.refresh()
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Reassessment failed.')
    } finally {
      setReassessBusy(false)
    }
  }

  const mlDry = hybridQ.data?.ml_predictions.dry_spell_14d
  const mlWet = hybridQ.data?.ml_predictions.excess_rain_14d
  const synth = hybridQ.data?.hybrid_synthesis

  const cards = [
    {
      title: 'Hybrid weather stress',
      value: synth ? synth.stress_band : hybridQ.loading ? '…' : '—',
      sub: synth?.combined_weather_stress_index !== null && synth?.combined_weather_stress_index !== undefined
        ? `Index ${synth.combined_weather_stress_index.toFixed(2)} (NOT yield loss)`
        : 'Awaiting ML / backend data',
      icon: 'shield',
      tone: riskBandTone(synth?.stress_band),
      tag: synth ? 'Hybrid' : '',
      href: '#risk',
    },
    {
      title: 'Dry spell probability',
      value: mlDry?.available ? formatPct(mlDry.probability) : hybridQ.loading ? '…' : '—',
      sub: mlDry?.available ? `${mlDry.risk_band ?? '—'} · v${mlDry.model_version ?? '?'}` : mlDry?.reason ?? '14-day model horizon',
      icon: 'sun',
      tone: mlDry?.available ? riskBandTone(mlDry.risk_band) : 'neutral',
      tag: mlDry?.available ? 'ML 14d' : 'Unavailable',
      href: '#risk',
    },
    {
      title: 'Excess rain probability',
      value: mlWet?.available ? formatPct(mlWet.probability) : hybridQ.loading ? '…' : '—',
      sub: mlWet?.available ? `${mlWet.risk_band ?? '—'} · v${mlWet.model_version ?? '?'}` : mlWet?.reason ?? '14-day model horizon',
      icon: 'rain',
      tone: mlWet?.available ? 'blue' : 'neutral',
      tag: mlWet?.available ? 'ML 14d' : 'Unavailable',
      href: '#risk',
    },
    {
      title: 'Active alerts',
      value: String(alerts.length).padStart(2, '0'),
      sub: alerts.length ? 'From connected FastAPI feed' : 'No alerts returned for context',
      icon: 'bell',
      tone: alerts.length ? 'amber' : 'green',
      tag: '',
      href: '#alerts',
    },
  ]

  return (
    <div className="grid gap-5">
      <section className="relative isolate flex min-h-[232px] items-center overflow-hidden rounded-2xl bg-[#102b25] px-5 py-6 text-white sm:px-8 xl:px-9">
        <img src="/seasonshield-field.webp" alt="" onError={e => { e.currentTarget.hidden = true }} className="absolute inset-0 -z-20 size-full object-cover object-[center_55%]" />
        <div className="absolute inset-0 -z-10 bg-gradient-to-r from-[#09271f] via-[#102b25]/70 to-[#102b25]/15" />
        <div className="relative">
          <div className="mb-3 inline-flex items-center gap-2 rounded-full border border-[#b6d96c]/35 bg-[#102b25]/70 px-2.5 py-1 text-xs font-semibold tracking-[.12em] text-[#dcf3ae] uppercase">
            <span className="size-1.5 rounded-full bg-lime" /> {getGreeting(now)}
          </div>
          <h1 className="max-w-[520px] font-heading text-[36px] leading-[1.06] font-extrabold tracking-[-.055em] sm:text-[46px] xl:text-[51px]">
            Your season, understood.
          </h1>
          <p className="mt-2 max-w-[455px] text-sm leading-6 text-[#edf3eb]">
            Beat the bad season before it hits. Compare your options and adapt your farm plan as conditions change.
          </p>
          <a href="#analysis" className={`${button} mt-4 bg-lime text-[#14281d] hover:bg-[#c9e691]`}>
            Analyze a farm <Icon name="arrow" size={17} />
          </a>
        </div>
        <div className="absolute right-5 bottom-5 hidden items-center gap-1.5 rounded-lg border border-white/35 bg-[#102b25]/90 px-3 py-2 text-xs font-semibold text-white md:flex">
          <Icon name="pin" size={14} /> Telangana, India
        </div>
      </section>

      {farmContextBar}

      {coordError && <ErrorCard title="Location unavailable" error={coordError} />}
      {resolving && <LoadingCard label={`Resolving coordinates for ${context.district}…`} />}

      <section className="grid gap-2.5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="font-heading text-[22px] font-extrabold tracking-[-.035em]">Season at a glance</h2>
            <p className="mt-0.5 text-sm text-muted">
              Live snapshot for {context.crop.toLowerCase()} in {context.district}{farm ? ` · ${farm.name}` : ''}.
            </p>
          </div>
          <Badge tone={apiBase && health ? 'green' : 'amber'}>
            <Icon name={apiBase && health ? 'database' : 'flask'} size={13} />
            {apiBase && health ? 'FastAPI connected' : status}
          </Badge>
        </div>

        <div className="grid grid-cols-2 gap-2.5 xl:grid-cols-4 xl:gap-4">
          {cards.map(card => (
            <a href={card.href} key={card.title} className={`${panel} group p-3 transition-colors hover:border-brand sm:p-4`}>
              <div className="flex min-h-8 flex-wrap items-center justify-between gap-1.5">
                <span className={`grid size-9 place-items-center rounded-lg ${pillStyles[card.tone] ?? pillStyles.neutral}`}>
                  <Icon name={card.icon} size={18} />
                </span>
                {card.tag && <Badge tone={card.tag === 'Unavailable' ? 'neutral' : 'blue'}>{card.tag}</Badge>}
              </div>
              <h3 className="mt-2.5 text-sm font-semibold text-muted">{card.title}</h3>
              <p className="mt-0.5 font-heading text-[24px] leading-tight font-extrabold tracking-[-.035em]">{card.value}</p>
              <p className="mt-1 text-xs leading-5 text-muted">{card.sub}</p>
            </a>
          ))}
        </div>
      </section>

      <Panel className="p-4 sm:p-5">
        <Title
          title="Your Season Plan (M2)"
          description="Immutable plan versions persisted in the V2 database."
          action={<Badge tone="green"><Icon name="calendar" size={14} /> Decision workspace</Badge>}
        />
        {!isAuthenticated ? (
          <div className="mt-3 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-line bg-subtle p-4 text-sm text-muted">
            <span>Sign in and save a farm to create persistent season-plan versions and track reassessment history.</span>
            <button type="button" className={primary} onClick={openAuth}>Sign in</button>
          </div>
        ) : !farm ? (
          <div className="mt-3 rounded-xl border border-line bg-subtle p-4 text-sm text-muted">
            Save a farm in <a className="font-semibold text-brand underline" href="#analysis">Farm Analysis</a> to enable persistent M2 season planning.
          </div>
        ) : (
          <div className="mt-3 grid gap-3 text-sm">
            {planQ.loading && <LoadingCard label="Loading latest plan version…" />}
            {planQ.data && (
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-line bg-subtle p-3.5">
                <div>
                  <Badge tone="green">Version {String(planQ.data.version_num ?? '—')}</Badge>
                  <strong className="mt-1 block font-heading text-base">{farm.name} · {farm.crop}</strong>
                  <span className="text-xs text-muted">
                    Saved {typeof planQ.data.created_at_utc === 'string' ? new Date(planQ.data.created_at_utc).toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short' }) : '—'} ·{' '}
                    {Array.isArray(planQ.data.change_reasons) && planQ.data.change_reasons.length
                      ? String(planQ.data.change_reasons[0])
                      : String(planQ.data.trigger_type ?? 'Latest persisted assessment')}
                  </span>
                </div>
                <button type="button" className={primary} disabled={reassessBusy} onClick={triggerReassess}>
                  {reassessBusy ? 'Reassessing…' : 'Reassess plan'}
                </button>
              </div>
            )}
            {planQ.error && !planQ.loading && (
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-line bg-subtle p-3.5">
                <span className="text-muted">No plan version saved yet for {farm.name}.</span>
                <button type="button" className={primary} disabled={reassessBusy} onClick={triggerReassess}>
                  {reassessBusy ? 'Creating…' : 'Create version 1'}
                </button>
              </div>
            )}
          </div>
        )}
      </Panel>

      <div className="grid min-w-0 gap-4 md:grid-cols-[minmax(0,1.7fr)_minmax(0,1fr)]">
        <Panel className="p-4 sm:p-5">
          <Title
            title="7-day weather forecast"
            description={fcstQ.data ? `${fcstQ.data.data_source} · ${context.district}` : 'Live short-range Open-Meteo outlook'}
            action={<a href="#weather" className="inline-flex min-h-11 items-center gap-1 px-1 text-sm font-semibold text-brand hover:underline">View weather <Icon name="arrow" size={15} /></a>}
          />
          {!apiBase && <div className="mt-3"><Empty icon="cloud" title="Backend URL not configured" text="Configure VITE_API_BASE_URL to plot live forecast data." /></div>}
          {fcstQ.loading && <div className="mt-3"><LoadingCard label="Loading Open-Meteo forecast…" /></div>}
          {fcstQ.error && <div className="mt-3"><ErrorCard title="Forecast unavailable" error={fcstQ.error} onRetry={fcstQ.refresh} /></div>}
          {fcstQ.data && !fcstQ.loading && (
            <LiveWeatherChart data={forecastPoints} mode="temperature" imperial={imperial} label="7-day live temperature forecast" />
          )}
        </Panel>

        <Panel className="p-4 sm:p-5">
          <Title title="Recent alerts" description="From FastAPI /alerts" action={<a href="#alerts" className="inline-flex min-h-11 items-center text-sm font-semibold text-brand hover:underline">View all</a>} />
          <div className="mt-2 divide-y divide-line">
            {alerts.slice(0, 4).map(alert => (
              <a className="flex min-h-11 items-center gap-2 py-2 text-sm hover:text-brand" key={alert.id} href="#alerts">
                <Icon name="bell" size={17} className="text-brand" />
                <span className="min-w-0 flex-1 font-semibold break-words">{alert.title}</span>
                <Badge tone={riskBandTone(alert.severity)}>{alert.severity}</Badge>
              </a>
            ))}
            {!alerts.length && <p className="py-3 text-sm text-muted">No alerts returned for this context.</p>}
          </div>
        </Panel>

        <Panel className="p-4 sm:p-5">
          <Title
            title="Critical crop stages (2025)"
            description={stagesQ.data ? `${stagesQ.data.exposed_critical_stages}/${stagesQ.data.total_critical_stages} stages overlapped observed dry spells` : 'Observed 2025 dry-spell overlap'}
            action={<a href="#calendar" className="inline-flex min-h-11 items-center gap-1 text-sm font-semibold text-brand hover:underline">Calendar <Icon name="arrow" size={15} /></a>}
          />
          {stagesQ.loading && <div className="mt-3"><LoadingCard label="Loading critical stages…" /></div>}
          {stagesQ.data && !stagesQ.loading && (
            <div className="mt-3 grid grid-cols-2 gap-2 text-sm sm:grid-cols-4">
              {stagesQ.data.critical_stages.map(s => (
                <div key={String(s.crop_day)} className={`rounded-lg border p-2.5 ${s.dry_spell_overlap === true ? 'border-[#d9a251] bg-[#fff8ec]' : 'border-line bg-subtle'}`}>
                  <strong className="block">Day {String(s.crop_day)}</strong>
                  <span className="text-xs text-muted">{typeof s.historical_stage_date === 'string' ? formatDay(parseDay(s.historical_stage_date)) : '—'}</span>
                </div>
              ))}
            </div>
          )}
        </Panel>

        <Panel className="p-4 sm:p-5">
          <Title title="Backend health" description={status} />
          <dl className="mt-2 divide-y divide-line text-sm">
            {[
              ['IMD 2025 dataset', health?.dataset_available],
              ['ML runtime (.venv-ml)', health?.ml_runtime_available],
              ['Gemini explanations', health?.gemini_configured],
            ].map(([label, ok]) => (
              <div key={String(label)} className="flex justify-between gap-2 py-2">
                <dt className="text-muted">{label}</dt>
                <dd>
                  <Badge tone={ok === true ? 'green' : ok === false ? 'amber' : 'neutral'}>
                    {ok === true ? 'Available' : ok === false ? 'Unavailable' : 'Unchecked'}
                  </Badge>
                </dd>
              </div>
            ))}
          </dl>
        </Panel>
      </div>
    </div>
  )
}
