/**
 * Risk Assessment page — integrates real V1 + M3 endpoints keeping evidence strictly separated:
 * - GET /hybrid-risk                          (observed, live forecast, heuristic sim, ML 14d predictions, synthesis)
 * - GET /risk                                 (fallback single-year heuristic simulation)
 * - GET /api/v2/farms/{id}/scenarios/analogs  (M3 16-year analogues when signed in with saved farm)
 * - POST /api/v2/farms/{id}/scenarios/simulate (M3 what-if scenario simulator, dry_run=true)
 */

import { useState } from 'react'
import { useAuth } from '../contexts/AuthContext'
import { useWorkspace } from '../contexts/WorkspaceContext'
import { formatDay, type Context } from '../demo'
import { apiBase, v1Api, v2Api, type ScenarioPreset } from '../lib/api'
import { formatNum, formatPct, riskBandTone, useLiveQuery, useResolvedCoords } from '../lib/liveData'
import { Badge, Empty, ErrorCard, Icon, LoadingCard, Notice, Panel, Select, Title, button, field, primary, quiet } from '../components/ui'

const PRESET_OPTIONS: Array<{ value: ScenarioPreset; label: string; icon: string }> = [
  { value: 'normal_monsoon', label: 'Normal monsoon', icon: 'cloud' },
  { value: 'delayed_monsoon', label: 'Delayed monsoon', icon: 'clock' },
  { value: 'dry_spell_stress', label: 'Dry spell stress', icon: 'sun' },
  { value: 'excess_rainfall_stress', label: 'Excess rainfall', icon: 'rain' },
]

export function RiskAssessmentPage({
  context,
  now,
  notify,
  inspector,
}: {
  context: Context
  now: Date
  notify: (msg: string) => void
  inspector: React.ReactNode
}) {
  const { isAuthenticated } = useAuth()
  const { farm } = useWorkspace()
  const { coords, resolving, error: coordError } = useResolvedCoords(context)

  const [preset, setPreset] = useState<ScenarioPreset>('delayed_monsoon')
  const [weightPreset, setWeightPreset] = useState<'balanced' | 'drought_focused' | 'waterlog_focused' | 'heat_focused'>('balanced')
  const [simResult, setSimResult] = useState<Record<string, unknown> | null>(null)
  const [simLoading, setSimLoading] = useState(false)
  const [simError, setSimError] = useState('')

  const acreageNum = context.acreage && Number(context.acreage) > 0 ? Number(context.acreage) : 1
  const enabled = !!apiBase && !!coords && !!context.sowing
  const lat = coords?.latitude ?? 0
  const lon = coords?.longitude ?? 0

  const hybridQ = useLiveQuery(
    `hybrid:${lat}:${lon}:${context.crop}:${context.sowing}:${acreageNum}`,
    sig =>
      v1Api.hybridRisk(
        { latitude: lat, longitude: lon, crop: context.crop, sowing_date: context.sowing, acreage: acreageNum },
        sig,
      ),
    enabled,
  )

  const analogsQ = useLiveQuery(
    `analogs:${farm?.id ?? ''}`,
    sig => v2Api.scenarios.analogs(farm!.id, { analog_regime: 'all' }, sig),
    !!apiBase && isAuthenticated && !!farm,
  )

  async function runSimulation() {
    if (!farm) return
    setSimLoading(true)
    setSimError('')
    try {
      const res = await v2Api.scenarios.simulate(farm.id, {
        scenario_preset: preset,
        weight_preset: weightPreset,
        compare_varieties: false,
        dry_run: true,
      })
      setSimResult(res)
      notify('Scenario simulation complete (dry run)')
    } catch (err) {
      setSimError(err instanceof Error ? err.message : 'Simulation failed.')
    } finally {
      setSimLoading(false)
    }
  }

  const mlDry = hybridQ.data?.ml_predictions.dry_spell_14d
  const mlWet = hybridQ.data?.ml_predictions.excess_rain_14d
  const heur = hybridQ.data?.heuristic_simulation
  const synth = hybridQ.data?.hybrid_synthesis

  return (
    <>
      <Panel className="p-4 sm:p-6">
        <Title
          title="Risk overview (evidence separated)"
          description={`${context.crop} · ${context.district} · Sown ${context.sowing} · Reviewed ${formatDay(now)}`}
          action={hybridQ.data && <button type="button" className={quiet} onClick={hybridQ.refresh}>Refresh</button>}
        />
        {!apiBase && <div className="mt-4"><Empty icon="shield" title="Backend URL not configured" text="Configure VITE_API_BASE_URL to fetch real hybrid risk, heuristic simulation, and ML probabilities." /></div>}
        {resolving && <div className="mt-4"><LoadingCard label={`Resolving coordinates for ${context.district}…`} /></div>}
        {coordError && <div className="mt-4"><ErrorCard title="Coordinates unavailable" error={coordError} /></div>}
        {hybridQ.loading && <div className="mt-4"><LoadingCard label="Computing hybrid risk (IMD + forecast + heuristic + ML)…" /></div>}
        {hybridQ.error && <div className="mt-4"><ErrorCard title="Hybrid risk request failed" error={hybridQ.error} onRetry={hybridQ.refresh} /></div>}

        {hybridQ.data && !hybridQ.loading && (
          <div className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <div className="rounded-xl border border-line bg-subtle p-3.5">
              <Badge tone="blue">ML · 14-day</Badge>
              <h3 className="mt-2 font-heading font-extrabold">Dry spell risk</h3>
              <p className="mt-2 font-heading text-2xl font-extrabold">{mlDry?.available ? formatPct(mlDry.probability) : '—'}</p>
              <p className="mt-1 text-xs text-muted">
                {mlDry?.available
                  ? `${mlDry.risk_band ?? '—'} · v${mlDry.model_version ?? '?'} · ${mlDry.effective_as_of_date ?? ''}`
                  : mlDry?.reason ?? 'ML runtime unavailable'}
              </p>
            </div>

            <div className="rounded-xl border border-line bg-subtle p-3.5">
              <Badge tone="blue">ML · 14-day</Badge>
              <h3 className="mt-2 font-heading font-extrabold">Excess rainfall risk</h3>
              <p className="mt-2 font-heading text-2xl font-extrabold">{mlWet?.available ? formatPct(mlWet.probability) : '—'}</p>
              <p className="mt-1 text-xs text-muted">
                {mlWet?.available
                  ? `${mlWet.risk_band ?? '—'} · v${mlWet.model_version ?? '?'} · low-res 4-tree P2 model`
                  : mlWet?.reason ?? 'ML runtime unavailable'}
              </p>
            </div>

            <div className="rounded-xl border border-line bg-subtle p-3.5">
              <Badge tone="amber">Heuristic · 2025</Badge>
              <h3 className="mt-2 font-heading font-extrabold">Simulated dry spell</h3>
              <p className="mt-2 font-heading text-2xl font-extrabold">{formatPct(heur?.risks.dry_spell_probability)}</p>
              <p className="mt-1 text-xs text-muted">
                {heur ? `${heur.simulation_runs} runs · ${heur.available_window_count} overlapping windows` : '—'}
              </p>
            </div>

            <div className="rounded-xl border border-line bg-subtle p-3.5">
              <Badge tone={riskBandTone(synth?.stress_band)}>Hybrid index</Badge>
              <h3 className="mt-2 font-heading font-extrabold">Combined stress</h3>
              <p className="mt-2 font-heading text-2xl font-extrabold">
                {synth?.combined_weather_stress_index !== null && synth?.combined_weather_stress_index !== undefined
                  ? synth.combined_weather_stress_index.toFixed(2)
                  : '—'}
              </p>
              <p className="mt-1 text-xs text-muted">{synth?.stress_band ?? '—'} · NOT yield-loss %</p>
            </div>
          </div>
        )}
      </Panel>

      {hybridQ.data && !hybridQ.loading && (
        <Panel className="p-4 sm:p-5">
          <Title title="Evidence breakdown" description="Observed, forecast, heuristic, ML, and synthesis sections kept strictly separate." />
          <div className="mt-3 divide-y divide-line text-sm">
            <details className="py-1" open>
              <summary className="min-h-11 content-center font-semibold">Single-year heuristic simulation ({heur?.data_type})</summary>
              {heur && (
                <div className="space-y-2 pb-3 text-muted">
                  <p>
                    Heavy rain prob: <strong className="text-ink">{formatPct(heur.risks.heavy_rain_probability)}</strong> ·
                    Severe drought prob: <strong className="text-ink">{formatPct(heur.risks.severe_drought_probability)}</strong> ·
                    Period: {heur.historical_period_used}
                  </p>
                  <p>
                    Illustrative expected revenue: <strong className="text-ink">₹{formatNum(heur.financial_analysis.normal_expected_revenue, 0)}</strong> ·
                    Heuristic loss %: <strong className="text-ink">{heur.financial_analysis.expected_yield_loss_percentage}%</strong>
                  </p>
                  <ul className="list-disc pl-5 text-xs">
                    {heur.limitations.map(lim => <li key={lim}>{lim}</li>)}
                  </ul>
                </div>
              )}
            </details>
            <details className="py-1">
              <summary className="min-h-11 content-center font-semibold">ML 14-day predictions (raw data)</summary>
              <pre className="mb-3 max-h-56 overflow-auto rounded-lg bg-subtle p-3 text-xs">{JSON.stringify(hybridQ.data.ml_predictions, null, 2)}</pre>
            </details>
            <details className="py-1">
              <summary className="min-h-11 content-center font-semibold">Hybrid synthesis assumptions</summary>
              <p className="pb-3 text-muted">{synth?.basis}</p>
            </details>
          </div>
        </Panel>
      )}

      <Panel className="p-4 sm:p-5">
        <Title
          title="Weather scenario simulator (Milestone 3)"
          description="Runs deterministic multi-year analogue perturbations for your saved farm (dry_run=true)."
          action={<Badge tone="amber"><Icon name="flask" size={14} /> Simulation only</Badge>}
        />
        {!isAuthenticated || !farm ? (
          <div className="mt-3">
            <Notice>
              Sign in and save a farm in <a className="font-semibold text-brand underline" href="#analysis">Farm Analysis</a> to run persistent Milestone 3 weather analogue simulations (`POST /api/v2/farms/&#123;farm_id&#125;/scenarios/simulate`).
            </Notice>
          </div>
        ) : (
          <div className="mt-4 grid gap-3">
            <div className="grid grid-cols-2 gap-2 lg:grid-cols-4">
              {PRESET_OPTIONS.map(opt => (
                <button
                  key={opt.value}
                  type="button"
                  aria-pressed={preset === opt.value}
                  onClick={() => setPreset(opt.value)}
                  className={`${button} justify-start border text-left ${preset === opt.value ? 'border-brand bg-sage text-brand' : 'border-line bg-panel hover:bg-subtle'}`}
                >
                  <Icon name={opt.icon} size={17} />
                  {opt.label}
                </button>
              ))}
            </div>
            <div className="flex flex-wrap items-end gap-3">
              <label className="grid gap-1 text-sm font-semibold">
                Scoring weight preset
                <select className={field} value={weightPreset} onChange={e => setWeightPreset(e.target.value as typeof weightPreset)}>
                  <option value="balanced">Balanced</option>
                  <option value="drought_focused">Drought focused</option>
                  <option value="waterlog_focused">Waterlog focused</option>
                  <option value="heat_focused">Heat focused</option>
                </select>
              </label>
              <button type="button" className={primary} disabled={simLoading} onClick={runSimulation}>
                {simLoading ? 'Simulating…' : `Run simulation for ${farm.name}`}
                <Icon name="arrow" size={16} />
              </button>
            </div>
            {simError && <ErrorCard title="Scenario simulation failed" error={simError} onRetry={runSimulation} />}
            {analogsQ.data && (
              <p className="text-xs text-muted">
                Historical analogues available: {String(analogsQ.data.analog_years_count ?? (Array.isArray(analogsQ.data.analogs) ? analogsQ.data.analogs.length : '—'))} seasons.
              </p>
            )}
            {simResult && (
              <div className="rounded-xl border border-line bg-subtle p-4 text-sm">
                <div className="mb-2 flex flex-wrap items-center gap-2">
                  <Badge tone="amber">{String(simResult.scenario_preset ?? preset)}</Badge>
                  <Badge tone="neutral">dry_run: true</Badge>
                </div>
                <pre className="max-h-72 overflow-auto whitespace-pre-wrap break-all rounded-lg bg-panel p-3 text-xs">
                  {JSON.stringify(simResult, null, 2)}
                </pre>
              </div>
            )}
          </div>
        )}
      </Panel>

      <Notice>
        <strong>Risk limitations:</strong> Weather risk models estimate 14-day weather events learned from 2010–2025 district points. They are not guaranteed outcomes or validated crop-loss predictions.
      </Notice>
      {inspector}
    </>
  )
}
