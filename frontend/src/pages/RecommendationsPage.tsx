/**
 * Recommendations page — integrates real V1 + M2 + M3 endpoints:
 * - GET  /recommendations                    (historical preparedness actions + cost basis)
 * - GET  /crop-varieties                     (verified PJTSAU/ICRISAT varieties; Cotton null duration handled!)
 * - GET  /api/v2/economics/market-snapshot-info (stale single-day Agmarknet metadata)
 * - POST /api/v2/farms/{id}/optimize         (M2 transparent rule-based decision optimizer, JWT)
 * - POST /api/v2/farms/{id}/cost-benefit     (M3 strictly user-entered cost-benefit estimator, JWT)
 */

import { useState, type FormEvent } from 'react'
import { useAuth } from '../contexts/AuthContext'
import { useWorkspace } from '../contexts/WorkspaceContext'
import type { Context } from '../demo'
import { apiBase, v1Api, v2Api } from '../lib/api'
import { formatNum, riskBandTone, useLiveQuery, useResolvedCoords } from '../lib/liveData'
import { Badge, Empty, ErrorCard, Icon, LoadingCard, Notice, Panel, Title, field, primary, quiet } from '../components/ui'

export function RecommendationsPage({
  context,
  notify,
  openAuth,
  inspector,
}: {
  context: Context
  notify: (msg: string) => void
  openAuth: () => void
  inspector: React.ReactNode
}) {
  const { isAuthenticated } = useAuth()
  const { farm, waterSource } = useWorkspace()
  const { coords, resolving, error: coordError } = useResolvedCoords(context)

  const effWater =
    context.water && context.water !== 'Not specified'
      ? context.water
      : waterSource !== 'Not specified'
        ? waterSource
        : 'Borewell'
  const effAcreage = context.acreage && Number(context.acreage) > 0 ? Number(context.acreage) : 1

  const enabled = !!apiBase && !!coords && !!context.sowing
  const lat = coords?.latitude ?? 0
  const lon = coords?.longitude ?? 0

  const recQ = useLiveQuery(
    `recs:${lat}:${lon}:${context.crop}:${context.sowing}:${effAcreage}:${effWater}`,
    sig =>
      v1Api.recommendations(
        { latitude: lat, longitude: lon, crop: context.crop, sowing_date: context.sowing, acreage: effAcreage, water_source: effWater },
        sig,
      ),
    enabled,
  )

  const varietiesQ = useLiveQuery(
    `varieties:${context.crop}`,
    sig => v1Api.cropVarieties(context.crop, sig),
    !!apiBase,
  )

  const marketQ = useLiveQuery(
    `market-meta:${context.crop}`,
    sig => v2Api.scenarios.marketSnapshotInfo(context.crop, sig),
    !!apiBase,
  )

  // M2 Decision Optimizer state
  const [weightPreset, setWeightPreset] = useState('balanced')
  const [optResult, setOptResult] = useState<Record<string, unknown> | null>(null)
  const [optLoading, setOptLoading] = useState(false)
  const [optError, setOptError] = useState('')

  // M3 Cost-benefit user-entered inputs (zero fabricated defaults pretended as forecasts)
  const [seedCost, setSeedCost] = useState('1500')
  const [fertCost, setFertCost] = useState('3500')
  const [pestCost, setPestCost] = useState('1200')
  const [laborCost, setLaborCost] = useState('6000')
  const [prepCost, setPrepCost] = useState('2500')
  const [irrCost, setIrrCost] = useState('800')
  const [irrEvents, setIrrEvents] = useState('2')
  const [priceQtl, setPriceQtl] = useState('2300')
  const [yieldLow, setYieldLow] = useState('15')
  const [yieldBase, setYieldBase] = useState('20')
  const [yieldHigh, setYieldHigh] = useState('25')
  const [cbResult, setCbResult] = useState<Record<string, unknown> | null>(null)
  const [cbLoading, setCbLoading] = useState(false)
  const [cbError, setCbError] = useState('')

  async function runOptimize() {
    if (!farm) return
    setOptLoading(true)
    setOptError('')
    try {
      const res = await v2Api.planning.optimize(farm.id, {
        weight_preset: weightPreset,
        include_live_forecast: false,
        include_ml_signals: true,
      })
      setOptResult(res)
      notify('Decision optimizer complete')
    } catch (err) {
      setOptError(err instanceof Error ? err.message : 'Optimization failed.')
    } finally {
      setOptLoading(false)
    }
  }

  async function runCostBenefit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    if (!farm) return
    const low = Number(yieldLow)
    const base = Number(yieldBase)
    const high = Number(yieldHigh)
    if (!(low <= base && base <= high)) {
      setCbError('Yield range must satisfy low ≤ base ≤ high.')
      return
    }
    setCbLoading(true)
    setCbError('')
    try {
      const res = await v2Api.scenarios.costBenefit(farm.id, {
        acreage: farm.acreage,
        inputs_inr_per_acre: {
          seed: Number(seedCost),
          fertilizer: Number(fertCost),
          pesticide: Number(pestCost),
          labor: Number(laborCost),
          land_prep: Number(prepCost),
          other: 0,
        },
        irrigation_cost_per_event_inr: Number(irrCost),
        planned_irrigation_events: Number.parseInt(irrEvents, 10) || 0,
        price_per_quintal_inr: Number(priceQtl),
        price_source: 'user_entered',
        yield_range_qtl_per_acre: { low, base, high },
        dry_run: true,
      })
      setCbResult(res)
      notify('User-entered cost-benefit estimate calculated')
    } catch (err) {
      setCbError(err instanceof Error ? err.message : 'Cost-benefit calculation failed.')
    } finally {
      setCbLoading(false)
    }
  }

  const recs = recQ.data?.recommendations ?? []
  const varieties = varietiesQ.data?.varieties ?? []

  return (
    <>
      <Panel className="p-4 sm:p-5">
        <Title
          title="Priority recommendations (V1)"
          description={`${context.crop} · ${context.district} · ${effWater} · ${effAcreage} acre(s). Based on observed 2025 dry-spell overlaps.`}
          action={recQ.data && <button type="button" className={quiet} onClick={recQ.refresh}>Refresh</button>}
        />
        {!apiBase && <div className="mt-3"><Empty icon="bulb" title="Backend URL not configured" text="Configure VITE_API_BASE_URL to fetch verified backend recommendations and PJTSAU/ICRISAT varieties." /></div>}
        {resolving && <div className="mt-3"><LoadingCard label={`Resolving coordinates for ${context.district}…`} /></div>}
        {coordError && <div className="mt-3"><ErrorCard title="Coordinates unavailable" error={coordError} /></div>}
        {recQ.loading && <div className="mt-3"><LoadingCard label="Loading recommendations…" /></div>}
        {recQ.error && <div className="mt-3"><ErrorCard title="Recommendations unavailable" error={recQ.error} onRetry={recQ.refresh} /></div>}
        {recQ.data && !recQ.loading && (
          recs.length ? (
            <div className="mt-4 grid gap-3">
              {recs.map((rec, i) => (
                <article key={`${rec.risk}-${i}`} className="rounded-xl border border-line bg-subtle p-4 text-sm">
                  <div className="flex flex-wrap items-center gap-2">
                    <Badge tone={riskBandTone(rec.priority)}>{rec.priority}</Badge>
                    <Badge tone="neutral">{rec.data_type}</Badge>
                    <strong className="font-heading">{rec.risk}</strong>
                  </div>
                  <p className="mt-2 leading-6 text-ink">{rec.action}</p>
                  <p className="mt-1 text-xs text-muted">
                    Affected crop days: {rec.affected_crop_stages.join(', ') || '—'} · Illustrative cost: {rec.illustrative_planning_cost_inr !== null ? `₹${formatNum(rec.illustrative_planning_cost_inr, 0)}` : 'Not estimated'} ({rec.cost_basis})
                  </p>
                  <p className="mt-1 text-xs text-muted"><strong>Trade-off:</strong> {rec.downside}</p>
                </article>
              ))}
            </div>
          ) : (
            <p className="mt-3 text-sm text-muted">No historical dry-spell recommendations triggered for this sowing date and location.</p>
          )
        )}
      </Panel>

      <Panel className="p-4 sm:p-5">
        <Title
          title={`Verified crop varieties · ${context.crop}`}
          description={varietiesQ.data?.data_source ?? 'PJTSAU / ICRISAT dataset'}
          action={varietiesQ.data && <Badge tone="green">{varietiesQ.data.variety_count} varieties</Badge>}
        />
        {varietiesQ.loading && <div className="mt-3"><LoadingCard label="Loading crop varieties…" /></div>}
        {varietiesQ.error && <div className="mt-3"><ErrorCard title="Varieties unavailable" error={varietiesQ.error} onRetry={varietiesQ.refresh} /></div>}
        {varietiesQ.data && !varietiesQ.loading && (
          <>
            <div className="mt-3 overflow-x-auto rounded-lg border border-line">
              <table className="w-full text-left text-sm">
                <thead className="bg-subtle">
                  <tr>
                    <th className="p-2.5">Variety</th>
                    <th className="p-2.5">Season</th>
                    <th className="p-2.5">Duration (days)</th>
                    <th className="p-2.5">Sowing window</th>
                    <th className="p-2.5">Note</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-line">
                  {varieties.map(v => (
                    <tr key={`${v.crop}-${v.variety}`}>
                      <td className="p-2.5 font-semibold">{v.variety}</td>
                      <td className="p-2.5">{v.season || '—'}</td>
                      <td className="p-2.5">
                        {v.duration_days_min !== null && v.duration_days_max !== null
                          ? `${v.duration_days_min}–${v.duration_days_max}`
                          : v.duration_days_min ?? 'Unverified / hybrid'}
                      </td>
                      <td className="p-2.5">{v.sowing_window || '—'}</td>
                      <td className="p-2.5 text-xs text-muted">{v.water_or_weather_note || v.duration_note}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {varietiesQ.data.notes.length > 0 && (
              <ul className="mt-2 list-disc pl-5 text-xs text-muted">
                {varietiesQ.data.notes.map(n => <li key={n}>{n}</li>)}
              </ul>
            )}
          </>
        )}
      </Panel>

      <div className="grid gap-4 lg:grid-cols-2">
        <Panel className="p-4 sm:p-5">
          <Title
            title="Decision optimizer (Milestone 2)"
            description="Deterministic rule-based decision-support score (NOT a yield probability)."
            action={<Badge tone="blue">Rule-based</Badge>}
          />
          {!isAuthenticated || !farm ? (
            <div className="mt-3">
              <Notice>
                Sign in and select a saved farm to run <code>POST /api/v2/farms/&#123;farm_id&#125;/optimize</code>.
                {!isAuthenticated && <button type="button" className={`${quiet} mt-2`} onClick={openAuth}>Sign in</button>}
              </Notice>
            </div>
          ) : (
            <div className="mt-3 grid gap-3">
              <div className="flex flex-wrap items-end gap-2">
                <label className="grid gap-1 text-sm font-semibold">
                  Weight preset
                  <select className={field} value={weightPreset} onChange={e => setWeightPreset(e.target.value)}>
                    <option value="balanced">Balanced</option>
                    <option value="drought_focused">Drought focused</option>
                    <option value="waterlog_focused">Waterlog focused</option>
                    <option value="heat_focused">Heat focused</option>
                  </select>
                </label>
                <button type="button" className={primary} disabled={optLoading} onClick={runOptimize}>
                  {optLoading ? 'Optimizing…' : `Optimize ${farm.name}`}
                  <Icon name="arrow" size={16} />
                </button>
              </div>
              {optError && <ErrorCard title="Optimizer failed" error={optError} onRetry={runOptimize} />}
              {optResult && (
                <pre className="max-h-64 overflow-auto whitespace-pre-wrap break-all rounded-lg bg-subtle p-3 text-xs">
                  {JSON.stringify(optResult, null, 2)}
                </pre>
              )}
            </div>
          )}
        </Panel>

        <Panel className="p-4 sm:p-5">
          <Title
            title="Cost-benefit calculator (Milestone 3)"
            description="All inputs are user-supplied assumptions (NO price or yield forecasts)."
            action={<Badge tone="amber">User inputs only</Badge>}
          />
          {marketQ.data && (
            <p className="mt-2 text-xs text-muted">
              Agmarknet snapshot info: {String(marketQ.data.data_type ?? 'STALE_SNAPSHOT')} — NOT auto-injected into budgets.
            </p>
          )}
          {!isAuthenticated || !farm ? (
            <div className="mt-3">
              <Notice>Sign in and select a saved farm to calculate backend-validated cost-benefit scenarios.</Notice>
            </div>
          ) : (
            <form onSubmit={runCostBenefit} className="mt-3 grid gap-2.5">
              <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
                {([
                  ['Seed ₹/ac', seedCost, setSeedCost],
                  ['Fertilizer ₹/ac', fertCost, setFertCost],
                  ['Pesticide ₹/ac', pestCost, setPestCost],
                  ['Labor ₹/ac', laborCost, setLaborCost],
                  ['Land prep ₹/ac', prepCost, setPrepCost],
                  ['Irrig ₹/event', irrCost, setIrrCost],
                  ['Irrig events', irrEvents, setIrrEvents],
                  ['Price ₹/qtl', priceQtl, setPriceQtl],
                  ['Yield low q/ac', yieldLow, setYieldLow],
                  ['Yield base q/ac', yieldBase, setYieldBase],
                  ['Yield high q/ac', yieldHigh, setYieldHigh],
                ] as const).map(([label, val, setter]) => (
                  <label key={label} className="grid gap-1 text-xs font-semibold">
                    {label}
                    <input className={field} type="number" min="0" step="any" value={val} onChange={e => setter(e.target.value)} required />
                  </label>
                ))}
              </div>
              {cbError && <p role="alert" className="text-xs font-semibold text-[#8b382e]">{cbError}</p>}
              <button type="submit" className={primary} disabled={cbLoading}>
                {cbLoading ? 'Calculating…' : 'Calculate estimate'}
              </button>
              {cbResult && (
                <pre className="max-h-56 overflow-auto whitespace-pre-wrap break-all rounded-lg bg-subtle p-3 text-xs">
                  {JSON.stringify(cbResult, null, 2)}
                </pre>
              )}
            </form>
          )}
        </Panel>
      </div>

      <Notice>
        <strong>Important:</strong> Agmarknet prices are a historical snapshot, not guaranteed future harvest prices. Cost-benefit outputs reflect user-entered assumptions only. Confirm seed varieties and sowing windows with local PJTSAU/KVK advisories.
      </Notice>
      {inspector}
    </>
  )
}
