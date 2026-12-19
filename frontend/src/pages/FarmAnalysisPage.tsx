/**
 * Farm Analysis page — integrates real V1 + V2 endpoints:
 * - GET  /api/v2/geo/villages                   (10,455 LGD villages autocomplete + object_id/lgd_code)
 * - GET  /analyze                               (V1 full historical analysis using `place`, `crop`, `sowing_date`)
 * - POST /api/v2/farms                          (M1 save owner-scoped farm when authenticated)
 * - GET  /api/v2/farms/{farm_id}/water-context  (M6 farm water context — strictly separating 3 coverage flags!)
 */

import { useEffect, useState, type FormEvent } from 'react'
import { useAuth } from '../contexts/AuthContext'
import { useWorkspace } from '../contexts/WorkspaceContext'
import { districts as demoDistricts, type Context } from '../demo'
import {
  SUPPORTED_CROPS,
  VALID_WATER_SOURCES,
  apiBase,
  v1Api,
  v2Api,
  type AnalyzeResponse,
  type VillageSummaryOut,
} from '../lib/api'
import { formatNum, useLiveQuery } from '../lib/liveData'
import { toLgdDistrictName } from '../lib/locations'
import { farmPlace } from '../planning'
import { Badge, Empty, ErrorCard, Icon, LoadingCard, Notice, Panel, Select, Title, button, field, primary, quiet } from '../components/ui'

export function FarmAnalysisPage({
  context,
  update,
  notify,
  openAuth,
  onSavePlan,
}: {
  context: Context
  update: (v: Partial<Context>) => void
  notify: (msg: string) => void
  openAuth: () => void
  onSavePlan: (farm: Context) => void
}) {
  const { isAuthenticated } = useAuth()
  const workspace = useWorkspace()
  const [draft, setDraft] = useState<Context>(context)
  useEffect(() => {
    setDraft(context)
    setLat(context.latitude ?? '')
    setLon(context.longitude ?? '')
    setAcreage(context.acreage ?? '')
    setWater(context.water ?? workspace.waterSource ?? 'Borewell')
  }, [context.district, context.village, context.latitude, context.longitude]) // eslint-disable-line react-hooks/exhaustive-deps
  const [farmName, setFarmName] = useState(`${context.district} ${context.crop} Plot`)
  const [step, setStep] = useState(0)
  const [acreage, setAcreage] = useState(context.acreage ?? '')
  const [water, setWater] = useState(context.water ?? workspace.waterSource ?? 'Borewell')
  const [lat, setLat] = useState(context.latitude ?? '')
  const [lon, setLon] = useState(context.longitude ?? '')
  const [villageRows, setVillageRows] = useState<{ district: string; rows: VillageSummaryOut[]; message: string }>({
    district: '',
    rows: [],
    message: '',
  })
  const [selectedVillage, setSelectedVillage] = useState<VillageSummaryOut | null>(workspace.village)
  const [geoMsg, setGeoMsg] = useState('')
  const [result, setResult] = useState<AnalyzeResponse | null>(null)
  const [loading, setLoading] = useState(false)
  const [savingFarm, setSavingFarm] = useState(false)
  const [error, setError] = useState('')

  const steps = ['Location', 'Crop & sowing', 'Farm details', 'Review']
  const isKnownDistrict = workspace.districtOptions.some(d => d.toLowerCase() === draft.district.toLowerCase())
  const villageFeed = villageRows.district === draft.district ? villageRows : null
  const refCoords = demoDistricts.find(d => d.name.toLowerCase() === draft.district.toLowerCase())

  useEffect(() => {
    if (!apiBase || !isKnownDistrict) return
    const controller = new AbortController()
    const lgdDistrict = toLgdDistrictName(draft.district)
    v2Api.geo
      .villages({ district: lgdDistrict, category: 'ALL', limit: 100 }, controller.signal)
      .then(res => {
        if (controller.signal.aborted) return
        setVillageRows({
          district: draft.district,
          rows: res.villages,
          message: res.villages.length
            ? `${res.total} LGD villages/wards in ${lgdDistrict} (showing first ${res.villages.length}).`
            : `Data unavailable: no LGD villages/wards returned for ${lgdDistrict}.`,
        })
      })
      .catch(() => {
        if (!controller.signal.aborted) {
          setVillageRows({
            district: draft.district,
            rows: [],
            message: 'Village lookup unavailable. You can still analyze by district.',
          })
        }
      })
    return () => controller.abort()
  }, [draft.district, isKnownDistrict])

  const waterCtxQ = useLiveQuery(
    `farm-water-ctx:${workspace.farm?.id ?? ''}`,
    sig => v2Api.water.farmWaterContext(workspace.farm!.id, sig),
    !!apiBase && isAuthenticated && !!workspace.farm,
  )

  function setLocation(value: string) {
    setDraft(v => ({ ...v, district: value, village: '' }))
    setSelectedVillage(null)
    setLat('')
    setLon('')
    setGeoMsg('')
  }

  function handleVillageInput(name: string) {
    setDraft(v => ({ ...v, village: name }))
    const match = villageFeed?.rows.find(r => r.name.toLowerCase() === name.trim().toLowerCase()) ?? null
    setSelectedVillage(match)
    if (match) {
      setLat(match.lat.toFixed(6))
      setLon(match.lon.toFixed(6))
    }
  }

  function locate() {
    if (!navigator.geolocation) {
      setGeoMsg('Location is unavailable in this browser. Enter coordinates manually.')
      return
    }
    setGeoMsg('Finding your device location…')
    navigator.geolocation.getCurrentPosition(
      ({ coords }) => {
        setLat(coords.latitude.toFixed(6))
        setLon(coords.longitude.toFixed(6))
        setGeoMsg(`Device location added (accuracy ~${Math.round(coords.accuracy)} m).`)
      },
      () => setGeoMsg('Could not access device location. Enter coordinates manually.'),
      { enableHighAccuracy: true, timeout: 10_000 },
    )
  }

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const mobile = window.matchMedia('(max-width: 639px)').matches
    if ((!mobile || step === 0 || step === 3) && (!isKnownDistrict || ((lat || lon) && (!lat || !lon || !Number.isFinite(Number(lat)) || !Number.isFinite(Number(lon)) || Math.abs(Number(lat)) > 90 || Math.abs(Number(lon)) > 180)))) {
      setError('Choose a supported district. For a precise location, enter both valid coordinates.')
      setStep(0)
      return
    }
    if ((!mobile || step === 1 || step === 3) && !draft.sowing) {
      setError('Enter the sowing date.')
      setStep(1)
      return
    }
    if ((!mobile || step === 2 || step === 3) && acreage && (!Number.isFinite(Number(acreage)) || Number(acreage) < 0.01)) {
      setError('Enter acreage of at least 0.01, or leave it blank.')
      setStep(2)
      return
    }
    if (mobile && step < 3) {
      setError('')
      setStep(step + 1)
      return
    }

    const farmCtx: Context = {
      ...draft,
      village: draft.village?.trim() || undefined,
      latitude: lat || undefined,
      longitude: lon || undefined,
      acreage,
      water,
    }
    update(farmCtx)
    workspace.setVillage(selectedVillage)
    workspace.setWaterSource(water)
    onSavePlan(farmCtx)

    if (!apiBase) {
      setError('Configure VITE_API_BASE_URL in frontend/.env.local to run live analysis.')
      return
    }

    setLoading(true)
    setError('')
    setResult(null)
    try {
      const parsedAcreage = acreage.trim() ? Number(acreage) : undefined
      const waterSource = water !== 'Not specified' ? water : undefined
      const res = await v1Api.analyze({
        place: farmCtx.district,
        crop: farmCtx.crop,
        sowing_date: farmCtx.sowing,
        acreage: parsedAcreage,
        water_source: waterSource,
      })
      setResult(res)
      notify('FastAPI farm analysis complete')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not run analysis.')
    } finally {
      setLoading(false)
    }
  }

  async function saveToAccount() {
    if (!isAuthenticated) {
      openAuth()
      return
    }
    if (!selectedVillage) {
      setError('Select a verified LGD village from the dropdown before saving a farm to your account.')
      return
    }
    const parsedAcreage = Number(acreage)
    if (!acreage.trim() || !Number.isFinite(parsedAcreage) || parsedAcreage <= 0) {
      setError('Enter a valid acreage greater than 0 to save a farm.')
      return
    }
    const waterVal = water !== 'Not specified' ? water : 'Borewell'
    const effLat = lat ? Number(lat) : selectedVillage.lat
    const effLon = lon ? Number(lon) : selectedVillage.lon

    setSavingFarm(true)
    setError('')
    try {
      const created = await v2Api.farms.create({
        name: farmName.trim() || `${selectedVillage.name} ${draft.crop}`,
        village_lgd_code: selectedVillage.lgd_code,
        village_object_id: selectedVillage.object_id,
        latitude: effLat,
        longitude: effLon,
        acreage: parsedAcreage,
        crop: draft.crop,
        sowing_date: draft.sowing,
        water_source: waterVal,
      })
      await workspace.refreshFarms()
      workspace.setFarm(created)
      notify(`Saved farm "${created.name}"`)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not save farm.')
    } finally {
      setSavingFarm(false)
    }
  }

  return (
    <>
      {isAuthenticated && workspace.farms.length > 0 && (
        <Panel className="p-4 sm:p-5">
          <Title title="Your saved farms (V2)" description="Select a persisted farm to sync context across all pages." />
          <div className="mt-3 flex flex-wrap gap-2">
            {workspace.farms.map(f => (
              <button
                key={f.id}
                type="button"
                aria-pressed={workspace.farm?.id === f.id}
                onClick={() => {
                  workspace.setFarm(f)
                  setDraft({
                    district: f.district,
                    village: f.village_name,
                    crop: f.crop,
                    season: context.season,
                    sowing: f.sowing_date,
                    latitude: String(f.latitude),
                    longitude: String(f.longitude),
                    acreage: String(f.acreage),
                    water: f.water_source,
                  })
                  setLat(String(f.latitude))
                  setLon(String(f.longitude))
                  setAcreage(String(f.acreage))
                  setWater(f.water_source)
                  update({
                    district: f.district,
                    village: f.village_name,
                    crop: f.crop,
                    sowing: f.sowing_date,
                    latitude: String(f.latitude),
                    longitude: String(f.longitude),
                    acreage: String(f.acreage),
                    water: f.water_source,
                  })
                  notify(`Active farm: ${f.name}`)
                }}
                className={`${button} border ${workspace.farm?.id === f.id ? 'border-brand bg-sage text-brand' : 'border-line bg-panel hover:bg-subtle'}`}
              >
                <Icon name="sprout" size={16} />
                {f.name} · {f.district}
              </button>
            ))}
          </div>
        </Panel>
      )}

      <div className="grid min-w-0 items-start gap-4 md:grid-cols-[minmax(0,1.35fr)_minmax(0,.65fr)]">
        <Panel className="p-4 sm:p-6">
          <div className="mb-4 grid grid-cols-2 gap-1.5 sm:hidden" aria-label="Form progress">
            {steps.map((s, i) => (
              <button key={s} type="button" disabled={i > step} onClick={() => setStep(i)} aria-current={i === step ? 'step' : undefined} className={`${button} justify-start px-2 ${i === step ? 'bg-sage text-brand' : 'bg-subtle text-muted'}`}>
                {i + 1}. {s}
              </button>
            ))}
          </div>
          <form noValidate onSubmit={submit} className="grid gap-5 sm:gap-6">
            <div className={`${step === 0 ? 'grid' : 'hidden'} gap-4 sm:grid`}>
              <Title title="1. Farm location" description="Choose one of 33 verified Telangana districts and optionally an LGD village." />
              <label className="grid gap-1.5 text-sm font-semibold">
                Search district
                <input id="district-search" className={field} list="district-list" value={draft.district} onChange={e => setLocation(e.target.value)} placeholder="Search Telangana districts" required />
              </label>
              <datalist id="district-list">{workspace.districtOptions.map(d => <option key={d} value={d} />)}</datalist>
              <Select label="Supported district" options={workspace.districtOptions} value={isKnownDistrict ? draft.district : workspace.districtOptions[0] ?? ''} onChange={setLocation} />
              <label className="grid gap-1.5 text-sm font-semibold">
                Village (LGD lookup)
                <input className={field} maxLength={100} list={villageFeed?.rows.length ? 'village-list' : undefined} value={draft.village ?? ''} onChange={e => handleVillageInput(e.target.value)} placeholder="Enter or choose an LGD village" />
                <span className="font-normal text-muted">{villageFeed?.message ?? 'Village suggestions load from /api/v2/geo/villages.'}</span>
              </label>
              <datalist id="village-list">{villageFeed?.rows.map(r => <option value={r.name} key={`${r.lgd_code}-${r.object_id}`} />)}</datalist>
              <div className="grid grid-cols-2 gap-2">
                {([['Latitude', lat, setLat], ['Longitude', lon, setLon]] as const).map(([label, value, setter]) => (
                  <label key={label} className="grid min-w-0 gap-1.5 text-sm font-semibold">
                    {label}
                    <input type="number" step="any" value={value} onChange={e => setter(e.target.value)} className={field} />
                  </label>
                ))}
              </div>
              <div>
                <button type="button" className={quiet} onClick={locate}><Icon name="pin" size={17} /> Use device location</button>
                {geoMsg && <p role="status" className="mt-2 text-sm text-muted">{geoMsg}</p>}
              </div>
            </div>

            <div className={`${step === 1 ? 'grid' : 'hidden'} gap-4 sm:grid`}>
              <Title title="2. Crop and sowing date" />
              <div className="grid gap-3 sm:grid-cols-2">
                <Select label="Crop" value={draft.crop} options={[...SUPPORTED_CROPS]} onChange={crop => setDraft({ ...draft, crop })} />
                <label className="grid min-w-0 gap-1.5 text-sm font-semibold">
                  Sowing date
                  <input className={field} type="date" value={draft.sowing} required onChange={e => setDraft({ ...draft, sowing: e.target.value })} />
                </label>
              </div>
            </div>

            <div className={`${step === 2 ? 'grid' : 'hidden'} gap-4 sm:grid`}>
              <Title title="3. Farm details" description="Uses exact backend VALID_WATER_SOURCES." />
              <div className="grid gap-3 sm:grid-cols-2">
                <label className="grid gap-1.5 text-sm font-semibold">
                  Acreage
                  <input className={field} type="number" min="0.01" step="0.01" value={acreage} onChange={e => setAcreage(e.target.value)} placeholder="e.g. 4.5" />
                </label>
                <Select label="Water source" value={water} options={['Not specified', ...VALID_WATER_SOURCES]} onChange={setWater} />
              </div>
              <label className="grid gap-1.5 text-sm font-semibold">
                Farm label (for saving to account)
                <input className={field} value={farmName} onChange={e => setFarmName(e.target.value)} maxLength={120} />
              </label>
            </div>

            <div className={`${step === 3 ? 'grid' : 'hidden'} gap-4 sm:grid`}>
              <Title title="4. Review and analyze" />
              <Notice>
                {draft.crop} · {farmPlace(draft) || 'Select a district'} · Sowing: {draft.sowing || 'Not set'}
                {acreage && ` · ${acreage} acres`} · {water}
              </Notice>
            </div>

            {error && <p role="alert" className="rounded-lg bg-[#fbe8e4] p-3 text-sm font-semibold text-[#8b382e]">{error}</p>}
            <div className="flex flex-wrap gap-2">
              {step > 0 && <button className={`${quiet} sm:hidden`} type="button" onClick={() => setStep(step - 1)}>Back</button>}
              <button className={`${primary} w-fit`} disabled={loading}>
                {loading ? 'Analyzing…' : <><span className="sm:hidden">{step === 3 ? 'Analyze my farm' : 'Continue'}</span><span className="hidden sm:inline">Analyze my farm</span><Icon name="arrow" size={17} /></>}
              </button>
              <button type="button" className={quiet} disabled={savingFarm} onClick={saveToAccount}>
                {savingFarm ? 'Saving…' : isAuthenticated ? 'Save farm (V2)' : 'Sign in to save farm'}
              </button>
            </div>
          </form>
        </Panel>

        <Panel className="p-4 sm:p-5">
          <Title title="Selected location" description="Farm location and data coverage are separate." />
          <div className="mt-4 grid min-h-48 place-content-center rounded-xl border border-line bg-subtle p-4 text-center">
            <span className="mx-auto mb-3 grid size-12 place-items-center rounded-full bg-sage text-brand"><Icon name="pin" size={24} /></span>
            <strong className="break-words">{farmPlace(draft) || 'No district selected'}</strong>
            <span className="mt-1 text-sm text-muted">
              {lat && lon ? `Point: ${Number(lat).toFixed(4)}°, ${Number(lon).toFixed(4)}°` : refCoords ? `Ref: ${refCoords.lat}°, ${refCoords.lon}°` : 'LGD centroid resolves automatically'}
            </span>
            <span className="mt-3 text-sm font-semibold text-brand">
              {selectedVillage ? `LGD ${selectedVillage.lgd_code} · soil: ${selectedVillage.soil_status}` : lat && lon ? 'User-selected coordinates' : 'District selection'}
            </span>
          </div>
          <p className="mt-3 text-xs leading-5 text-muted">
            All spatial responses keep <code>field_level_calibrated: false</code>. Weather grids are ~25 km (IMD) / ~50 km (NASA POWER).
          </p>
        </Panel>
      </div>

      {isAuthenticated && workspace.farm && (
        <Panel className="p-4 sm:p-5">
          <Title
            title={`Water context · ${workspace.farm.name}`}
            description="Milestone 6 strictly separates district coverage from straight-line proximity."
            action={<Badge tone="neutral">Non-live snapshot</Badge>}
          />
          {waterCtxQ.loading && <div className="mt-3"><LoadingCard label="Loading farm water context…" /></div>}
          {waterCtxQ.error && <div className="mt-3"><ErrorCard title="Water context unavailable" error={waterCtxQ.error} onRetry={waterCtxQ.refresh} /></div>}
          {waterCtxQ.data && !waterCtxQ.loading && (
            <div className="mt-3 grid gap-3 text-sm">
              <div className="flex flex-wrap gap-2">
                <Badge tone={waterCtxQ.data.district_station_coverage_available ? 'green' : 'neutral'}>
                  District station coverage: {waterCtxQ.data.district_station_coverage_available ? 'Yes' : 'No'}
                </Badge>
                <Badge tone={waterCtxQ.data.nearby_station_available ? 'blue' : 'neutral'}>
                  Nearby station: {waterCtxQ.data.nearby_station_available ? 'Yes' : 'No'}
                </Badge>
                <Badge tone={waterCtxQ.data.within_coverage_radius ? 'blue' : 'neutral'}>
                  Within 50 km radius: {waterCtxQ.data.within_coverage_radius ? 'Yes' : 'No'}
                </Badge>
                <Badge tone="neutral">Groundwater: unavailable</Badge>
              </div>
              {waterCtxQ.data.nearest_station && (
                <p className="text-muted">
                  Nearest historical station: <strong className="text-ink">{waterCtxQ.data.nearest_station.station_name}</strong> ({waterCtxQ.data.nearest_station.district}) · {formatNum(waterCtxQ.data.distance_km, 1)} km straight-line.
                </p>
              )}
              {waterCtxQ.data.advisories.map(adv => <Notice key={adv}>{adv}</Notice>)}
            </div>
          )}
        </Panel>
      )}

      {result && (
        <Panel className="p-4 sm:p-6">
          <Title
            title="Live analysis summary"
            description={`${result.location.place ?? context.district} · ${result.analysis_type}`}
            action={<Badge tone="green">FastAPI V1 response</Badge>}
          />
          <div className="mt-4 grid grid-cols-2 gap-2.5 sm:grid-cols-4">
            <div className="rounded-xl border border-line bg-subtle p-3">
              <p className="text-xs text-muted">2025 Rainfall</p>
              <strong className="font-heading text-xl">
                {formatNum((result.weather_analysis.rainfall_statistics as Record<string, unknown> | undefined)?.total_rainfall_mm as number | undefined, 1)} mm
              </strong>
            </div>
            <div className="rounded-xl border border-line bg-subtle p-3">
              <p className="text-xs text-muted">Dry spells</p>
              <strong className="font-heading text-xl">{String(result.dry_spell_analysis.dry_spell_count ?? '—')}</strong>
            </div>
            <div className="rounded-xl border border-line bg-subtle p-3">
              <p className="text-xs text-muted">Stage alerts</p>
              <strong className="font-heading text-xl">{result.risk_alerts.alert_count}</strong>
            </div>
            <div className="rounded-xl border border-line bg-subtle p-3">
              <p className="text-xs text-muted">Recommendations</p>
              <strong className="font-heading text-xl">{result.farming_recommendations.recommendations.length}</strong>
            </div>
          </div>
          <details className="mt-3">
            <summary className="min-h-11 content-center text-sm font-semibold text-brand">Inspect full /analyze JSON</summary>
            <pre className="max-h-64 overflow-auto whitespace-pre-wrap break-all rounded-xl bg-subtle p-4 text-xs">{JSON.stringify(result, null, 2)}</pre>
          </details>
          <div className="mt-4 flex flex-wrap gap-2">
            <a href="#dashboard" className={primary}>View dashboard <Icon name="arrow" size={16} /></a>
            <a href="#risk" className={quiet}>Review risk assessment</a>
            <a href="#alerts" className={quiet}>View alerts</a>
          </div>
        </Panel>
      )}
      {!result && !apiBase && <Empty icon="sprout" title="Backend URL not configured" text="Set VITE_API_BASE_URL in frontend/.env.local to run live /analyze requests." />}
    </>
  )
}
