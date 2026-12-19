/**
 * Data & Sources page — integrates live backend transparency endpoints:
 * - GET /health
 * - GET /districts
 * - GET /ml/models
 * - GET /api/v2/water/coverage
 * - GET /api/v2/economics/market-snapshot-info
 */

import { apiBase, v1Api, v2Api } from '../lib/api'
import { useLiveQuery } from '../lib/liveData'
import { Badge, ErrorCard, Icon, LoadingCard, Notice, Panel, Title, quiet } from '../components/ui'

export function DataSourcesPage({ inspector }: { inspector: React.ReactNode }) {
  const healthQ = useLiveQuery('src-health', sig => v1Api.health(sig), !!apiBase)
  const distQ = useLiveQuery('src-districts', sig => v1Api.districts(sig), !!apiBase)
  const mlQ = useLiveQuery('src-ml', sig => v1Api.mlModels(sig), !!apiBase)
  const waterQ = useLiveQuery('src-water-cov', sig => v2Api.water.coverage(sig), !!apiBase)
  const marketQ = useLiveQuery('src-market', sig => v2Api.scenarios.marketSnapshotInfo(undefined, sig), !!apiBase)

  const cards = [
    {
      name: 'IMD Gridded Rainfall',
      type: 'Observed 2025',
      resolution: '~0.25° (~25 km)',
      detail: 'Full-year 2025 observed daily rainfall across Telangana. Drives /weather, /dry-spells, /crop-stages, and /risk.',
      status: healthQ.data?.dataset_available === true ? 'Available' : healthQ.data ? 'Missing' : 'Unchecked',
    },
    {
      name: 'NASA POWER',
      type: 'Historical / reanalysis',
      resolution: '~50 km',
      detail: '2010–2025 daily precipitation, temperatures, humidity, and solar radiation across 12 district reference points.',
      status: 'District points (12)',
    },
    {
      name: 'Open-Meteo (ERA5 / Forecast)',
      type: 'Reanalysis & live forecast',
      resolution: '~9–11 km (ERA5-Land)',
      detail: 'Short-range 1–16 day forecast (no humidity or issue timestamp) plus 2010–2025 ET0 features for ML.',
      status: 'Live when online',
    },
    {
      name: 'LGD Telangana Shapefile',
      type: 'Administrative geometry',
      resolution: '10,455 village polygons',
      detail: 'Geographic boundaries only (LCC_WGS84 → EPSG:4326). Does NOT imply village-level weather calibration.',
      status: distQ.data ? `${distQ.data.district_count} districts` : 'Unchecked',
    },
    {
      name: 'NHP Surface-Water SCADA',
      type: 'Historical snapshot',
      resolution: '5 stations / 3 districts',
      detail: 'Static 2026-03-25 to 2026-08-19 snapshot (KARIMNAGAR, NIRMAL, NIZAMABAD). Non-live telemetry.',
      status: waterQ.data ? `${waterQ.data.covered_districts_count}/${waterQ.data.total_telangana_districts} districts` : 'Unchecked',
    },
    {
      name: 'Groundwater (GWL)',
      type: 'Unavailable',
      resolution: '0 data rows',
      detail: 'Source CSV gwl_manual_quarterly_telangana_gw_ts_2026_2030.csv is header-only (0 records).',
      status: waterQ.data ? (waterQ.data.groundwater_available ? 'Available' : '0 records') : 'Unavailable',
    },
    {
      name: 'SoilGrids v2',
      type: 'Estimated soil',
      resolution: 'Gridded (non-lab)',
      detail: 'Not equivalent to lab-tested farm soil. 0 SoilGrids features are active in production ML models.',
      status: 'Not in prod ML',
    },
    {
      name: 'Agmarknet Prices',
      type: 'Snapshot only',
      resolution: 'Single-day snapshot',
      detail: 'Static reference metadata only — never guaranteed future harvest prices or auto-injected into budgets.',
      status: marketQ.data ? 'Snapshot metadata' : 'Unchecked',
    },
  ]

  const refreshAll = () => {
    healthQ.refresh()
    distQ.refresh()
    mlQ.refresh()
    waterQ.refresh()
    marketQ.refresh()
  }

  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-sm text-muted">Live transparency matrix pulled from <code>/health</code>, <code>/districts</code>, <code>/ml/models</code>, <code>/api/v2/water/coverage</code>, and <code>/api/v2/economics/market-snapshot-info</code>.</p>
        {apiBase && <button type="button" className={quiet} onClick={refreshAll}>Refresh status</button>}
      </div>

      {healthQ.error && <ErrorCard title="Health endpoint unreachable" error={healthQ.error} onRetry={healthQ.refresh} />}
      {(healthQ.loading || waterQ.loading) && <LoadingCard label="Querying live dataset & coverage metadata…" />}

      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        {cards.map(c => (
          <Panel className="p-4 sm:p-5" key={c.name}>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="grid size-9 place-items-center rounded-lg bg-sage text-brand">
                <Icon name="database" size={18} />
              </span>
              <Badge tone={c.status === '0 records' || c.status === 'Missing' || c.status === 'Unavailable' ? 'amber' : 'blue'}>{c.status}</Badge>
            </div>
            <h2 className="mt-3 font-heading text-base font-extrabold">{c.name}</h2>
            <p className="mt-0.5 text-xs font-semibold text-brand">{c.type} · {c.resolution}</p>
            <p className="mt-1.5 text-xs leading-5 text-muted">{c.detail}</p>
          </Panel>
        ))}
      </div>

      <Panel className="p-4 sm:p-5">
        <Title title="Verified runtime & data quality checks" />
        <div className="mt-3 overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="bg-subtle">
              <tr>
                <th className="p-3" scope="col">Check</th>
                <th className="p-3" scope="col">Live status</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              <tr>
                <td className="p-3">Verified Telangana districts</td>
                <td className="p-3">{distQ.data ? `${distQ.data.district_count} districts (${distQ.data.state})` : 'Unchecked'}</td>
              </tr>
              <tr>
                <td className="p-3">ML runtime (.venv-ml)</td>
                <td className="p-3">{mlQ.data ? (mlQ.data.ml_runtime_available ? 'Ready' : 'Unavailable') : 'Unchecked'}</td>
              </tr>
              <tr>
                <td className="p-3">Active production model versions</td>
                <td className="p-3">
                  {mlQ.data?.active_target_versions
                    ? Object.entries(mlQ.data.active_target_versions as Record<string, string>).map(([k, v]) => `${k}: v${v}`).join(' · ')
                    : 'Unchecked'}
                </td>
              </tr>
              <tr>
                <td className="p-3">Water telemetry coverage</td>
                <td className="p-3">
                  {waterQ.data
                    ? `${waterQ.data.stations_count} stations in ${waterQ.data.covered_districts_count}/${waterQ.data.total_telangana_districts} districts · is_live_telemetry: ${String(waterQ.data.is_live_telemetry)} · groundwater_available: ${String(waterQ.data.groundwater_available)}`
                    : 'Unchecked'}
                </td>
              </tr>
              <tr>
                <td className="p-3">Gemini explanation service</td>
                <td className="p-3">{healthQ.data ? (healthQ.data.gemini_configured ? 'Configured (backend env)' : 'Not configured') : 'Unchecked'}</td>
              </tr>
              <tr>
                <td className="p-3">Field-level calibration &amp; yield ground truth</td>
                <td className="p-3 text-muted"><code>field_level_calibrated: false</code> · No farm-level yield ground-truth dataset</td>
              </tr>
            </tbody>
          </table>
        </div>
      </Panel>

      <Notice>
        <strong>Accuracy notice:</strong> Observations, forecasts, ML predictions, historical analogues, and simulations are never merged into fake ground truth. No guaranteed farm-level water availability, reservoir capacity, canal schedules, or allocation data exist.
      </Notice>
      {inspector}
    </>
  )
}
