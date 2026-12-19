/**
 * Weather Intelligence page — integrates real V1 + V2 weather & M6 water endpoints:
 * - GET /weather                    (observed 2025 IMD 0.25° rainfall summary)
 * - GET /weather/historical         (NASA POWER / Open-Meteo / IMD fallback with include_records=true)
 * - GET /weather/forecast           (Open-Meteo live short-range forecast)
 * - GET /dry-spells                 (observed 2025 Kharif dry spells)
 * - GET /api/v2/weather/monsoon-onset (M2 16-year heuristic onset vs baseline)
 * - GET /api/v2/water/stations*, /sensors, /telemetry (M6 historical snapshot, mandatory data_type)
 */

import { useEffect, useMemo, useState } from 'react'
import { addDays, dateKey, formatDay, parseDay, type Context } from '../demo'
import { apiBase, v1Api, v2Api } from '../lib/api'
import type { WeatherRecord } from '../lib/api'
import { formatNum, riskBandTone, useLiveQuery, useResolvedCoords } from '../lib/liveData'
import { Badge, Empty, ErrorCard, Icon, LoadingCard, Notice, Panel, Select, Title, field, quiet } from '../components/ui'
import { LiveWeatherChart, type ChartPoint, type LiveChartMode } from './LiveWeatherChart'

function toChartPoints(records: WeatherRecord[] | undefined, isForecast: boolean): ChartPoint[] {
  if (!records) return []
  return records.map(r => ({
    date: r.date,
    forecast: isForecast,
    max: typeof r.temp_max_c === 'number' ? r.temp_max_c : null,
    min: typeof r.temp_min_c === 'number' ? r.temp_min_c : null,
    rain: typeof r.precipitation_mm === 'number' ? r.precipitation_mm : null,
    humidity: typeof r.relative_humidity_pct === 'number' ? r.relative_humidity_pct : null,
  }))
}

function WaterTelemetrySection({ district }: { district: string }) {
  const [selectedStation, setSelectedStation] = useState('')
  const [selectedDataType, setSelectedDataType] = useState('')
  const [canonicalUnit, setCanonicalUnit] = useState(true)

  const stationsQ = useLiveQuery(
    `water-stations-all`,
    sig => v2Api.water.stations(undefined, sig),
    !!apiBase,
  )

  const districtMatches = useMemo(() => {
    if (!stationsQ.data) return []
    return stationsQ.data.stations.filter(s => s.district.toUpperCase() === district.toUpperCase())
  }, [stationsQ.data, district])

  useEffect(() => {
    if (!stationsQ.data?.stations.length) return
    if (districtMatches.length > 0) {
      setSelectedStation(prev =>
        districtMatches.some(s => s.station_code === prev) ? prev : districtMatches[0].station_code,
      )
    } else {
      setSelectedStation(prev =>
        prev && stationsQ.data!.stations.some(s => s.station_code === prev)
          ? prev
          : stationsQ.data!.stations[0].station_code,
      )
    }
  }, [stationsQ.data, districtMatches])

  const sensorsQ = useLiveQuery(
    `water-sensors:${selectedStation}`,
    sig => v2Api.water.sensors(selectedStation, { active_only: true, include_redundant: false }, sig),
    !!apiBase && !!selectedStation,
  )

  const sensorList = useMemo(() => {
    const raw = sensorsQ.data?.sensors
    return Array.isArray(raw) ? (raw as Array<Record<string, unknown>>) : []
  }, [sensorsQ.data])

  useEffect(() => {
    if (!sensorList.length) {
      setSelectedDataType('')
      return
    }
    const codes = sensorList.map(s => String(s.data_type ?? ''))
    setSelectedDataType(prev => (prev && codes.includes(prev) ? prev : codes[0]))
  }, [sensorList])

  const telemetryQ = useLiveQuery(
    `water-telemetry:${selectedStation}:${selectedDataType}:${canonicalUnit}`,
    sig =>
      v2Api.water.telemetry(
        selectedStation,
        { data_type: selectedDataType, canonical_unit: canonicalUnit, trend_days: 14, limit: 180 },
        sig,
      ),
    !!apiBase && !!selectedStation && !!selectedDataType,
  )

  const trend = (telemetryQ.data?.trend_summary as Record<string, unknown> | null | undefined) ?? null
  const series = Array.isArray(telemetryQ.data?.series)
    ? (telemetryQ.data!.series as Array<Record<string, unknown>>)
    : []

  return (
    <Panel className="p-4 sm:p-5">
      <Title
        title="Surface-water telemetry (NHP historical snapshot)"
        description="Static 2026 SCADA snapshot across 5 stations in 3 districts (KARIMNAGAR, NIRMAL, NIZAMABAD). Not live telemetry."
        action={<Badge tone="neutral">Non-live snapshot</Badge>}
      />
      {stationsQ.loading && <div className="mt-3"><LoadingCard label="Loading water stations…" /></div>}
      {stationsQ.error && <div className="mt-3"><ErrorCard title="Water stations unavailable" error={stationsQ.error} onRetry={stationsQ.refresh} /></div>}
      {stationsQ.data && (
        <div className="mt-3 grid gap-3">
          {districtMatches.length === 0 && (
            <Notice>
              <strong>Data unavailable for {district}:</strong> No NHP surface-water station exists in {district} (only 3/33 Telangana districts are covered: KARIMNAGAR, NIRMAL, NIZAMABAD). Groundwater dataset has 0 records. The dropdown below lets you inspect <em>external district</em> historical records only — not water availability for {district}.
            </Notice>
          )}
          <div className="grid gap-3 sm:grid-cols-3">
            <label className="grid min-w-0 gap-1.5 text-sm font-semibold">
              Station
              <select className={field} value={selectedStation} onChange={e => setSelectedStation(e.target.value)}>
                {stationsQ.data.stations.map(s => (
                  <option key={s.station_code} value={s.station_code}>
                    {s.station_name} ({s.district})
                  </option>
                ))}
              </select>
            </label>
            <label className="grid min-w-0 gap-1.5 text-sm font-semibold">
              Sensor data_type (required)
              <select className={field} value={selectedDataType} onChange={e => setSelectedDataType(e.target.value)} disabled={!sensorList.length}>
                {sensorList.length === 0 && <option value="">No active sensors</option>}
                {sensorList.map(s => {
                  const code = String(s.data_type ?? '')
                  return (
                    <option key={code} value={code}>
                      {code} — {String(s.description ?? code)} ({String(s.canonical_unit ?? '')})
                    </option>
                  )
                })}
              </select>
            </label>
            <label className="flex min-h-11 items-end gap-2 pb-2.5 text-sm font-semibold">
              <input type="checkbox" checked={canonicalUnit} onChange={e => setCanonicalUnit(e.target.checked)} className="size-5 accent-[#285c49]" />
              Canonical SI unit
            </label>
          </div>
          {telemetryQ.loading && <LoadingCard label="Loading sensor telemetry…" />}
          {telemetryQ.error && <ErrorCard title="Telemetry unavailable" error={telemetryQ.error} onRetry={telemetryQ.refresh} />}
          {telemetryQ.data && !telemetryQ.loading && (
            <div className="grid gap-3 rounded-xl border border-line bg-subtle p-4 text-sm">
              <div className="flex flex-wrap items-center gap-2">
                <Badge tone="blue">{String(telemetryQ.data.sensor_data_type ?? selectedDataType)}</Badge>
                <Badge tone="neutral">Unit: {String(telemetryQ.data.unit_shown ?? '—')}</Badge>
                <Badge tone="neutral">{series.length} daily rows</Badge>
                {trend && <Badge tone={trend.direction === 'RISING' ? 'green' : trend.direction === 'FALLING' ? 'amber' : 'neutral'}>Trend: {String(trend.direction)}</Badge>}
              </div>
              {trend ? (
                <p className="text-muted">
                  {String(trend.first_date)} → {String(trend.last_date)} ({String(trend.sample_days_count)} obs days):{' '}
                  <strong className="text-ink">{String(trend.first_value)} → {String(trend.last_value)} {String(trend.unit)}</strong>{' '}
                  (delta {String(trend.delta)}, slope {String(trend.slope_per_day)}/day).
                </p>
              ) : (
                <p className="text-muted">Trend unavailable: {String(telemetryQ.data.trend_unavailable_reason ?? 'Insufficient data')}.</p>
              )}
              {series.length > 0 && (
                <div className="max-h-52 overflow-x-auto overflow-y-auto rounded-lg border border-line bg-panel">
                  <table className="w-full text-left text-xs">
                    <thead className="sticky top-0 bg-subtle">
                      <tr>
                        <th className="p-2">Date</th>
                        <th className="p-2">Min</th>
                        <th className="p-2">Avg</th>
                        <th className="p-2">Max</th>
                        <th className="p-2">Obs</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-line">
                      {series.slice(-14).reverse().map(row => (
                        <tr key={String(row.obs_date)}>
                          <td className="p-2 font-medium">{String(row.obs_date)}</td>
                          <td className="p-2">{formatNum(row.min as number, 3)}</td>
                          <td className="p-2 font-semibold">{formatNum(row.avg as number, 3)}</td>
                          <td className="p-2">{formatNum(row.max as number, 3)}</td>
                          <td className="p-2">{String(row.obs_count)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </Panel>
  )
}

export function WeatherIntelligencePage({
  context,
  imperial,
  inspector,
}: {
  context: Context
  imperial: boolean
  inspector: React.ReactNode
}) {
  const [metric, setMetric] = useState<LiveChartMode>('rainfall')
  const [forecastDays, setForecastDays] = useState('7 days')
  const [histRange, setHistRange] = useState('30 days')
  const [onsetYear, setOnsetYear] = useState('2025')
  const { coords, resolving, error: coordError } = useResolvedCoords(context)

  const fDays = Number.parseInt(forecastDays, 10) || 7
  const hDays = Number.parseInt(histRange, 10) || 30
  const endDate = useMemo(() => {
    const yesterday = addDays(new Date(), -1)
    const maxNasa = parseDay('2025-12-31')
    return dateKey(yesterday > maxNasa ? maxNasa : yesterday)
  }, [])
  const startDate = useMemo(() => dateKey(addDays(parseDay(endDate), -(hDays - 1))), [endDate, hDays])

  const enabled = !!apiBase && !!coords
  const lat = coords?.latitude ?? 0
  const lon = coords?.longitude ?? 0

  const imdQ = useLiveQuery(`weather:${lat}:${lon}`, sig => v1Api.weather(lat, lon, sig), enabled)
  const dryQ = useLiveQuery(`dry-spells:${lat}:${lon}`, sig => v1Api.drySpells(lat, lon, sig), enabled)
  const fcstQ = useLiveQuery(
    `forecast:${lat}:${lon}:${fDays}`,
    sig => v1Api.weatherForecast({ latitude: lat, longitude: lon, forecast_days: fDays }, sig),
    enabled,
  )
  const histQ = useLiveQuery(
    `hist:${lat}:${lon}:${startDate}:${endDate}`,
    sig =>
      v1Api.weatherHistorical(
        { latitude: lat, longitude: lon, start_date: startDate, end_date: endDate, include_records: true },
        sig,
      ),
    enabled,
  )
  const onsetQ = useLiveQuery(
    `onset:${lat}:${lon}:${onsetYear}`,
    sig => v2Api.planning.monsoonOnset({ latitude: lat, longitude: lon, year: Number(onsetYear) }, sig),
    enabled,
  )

  const rainStats = (imdQ.data?.rainfall_statistics as Record<string, unknown> | undefined) ?? undefined
  const gridLoc = (imdQ.data?.grid_location as Record<string, unknown> | undefined) ?? undefined
  const drySpells = Array.isArray(dryQ.data?.dry_spells)
    ? (dryQ.data!.dry_spells as Array<Record<string, unknown>>)
    : []

  const forecastPoints = useMemo(() => toChartPoints(fcstQ.data?.records, true), [fcstQ.data])
  const histPoints = useMemo(() => toChartPoints(histQ.data?.records, false), [histQ.data])

  const temp = (v: number | null | undefined) => {
    if (typeof v !== 'number' || !Number.isFinite(v)) return '—'
    return imperial ? `${Math.round(v * 1.8 + 32)}°F` : `${v.toFixed(1)}°C`
  }
  const rain = (v: number | null | undefined) => {
    if (typeof v !== 'number' || !Number.isFinite(v)) return '—'
    return imperial ? `${(v / 25.4).toFixed(2)} in` : `${v.toFixed(1)} mm`
  }

  const nextDay = fcstQ.data?.records?.[0]

  if (!apiBase) {
    return <Empty icon="cloud" title="Backend URL not configured" text="Set VITE_API_BASE_URL in frontend/.env.local to view live IMD, NASA POWER, Open-Meteo, monsoon onset, and water telemetry data." />
  }
  if (resolving) return <LoadingCard label={`Resolving coordinates for ${context.district}…`} />
  if (coordError || !coords) return <ErrorCard title="Coordinates unavailable" error={coordError ?? 'Select a district or enter coordinates in Farm Analysis.'} />

  return (
    <>
      <Panel className="p-4 sm:p-5">
        <Title
          title={`${context.district} conditions`}
          description={`${lat.toFixed(4)}° N · ${lon.toFixed(4)}° E (${coords.source === 'explicit' ? 'farm point' : coords.source === 'lgd' ? 'LGD village reference' : 'district reference'})`}
          action={<Badge tone={imdQ.data ? 'green' : 'neutral'}>{imdQ.data ? String(imdQ.data.data_type ?? 'OBSERVED_2025') : imdQ.loading ? 'Loading…' : 'Unavailable'}</Badge>}
        />
        {imdQ.error && <div className="mt-3"><ErrorCard title="Observed 2025 IMD summary failed" error={imdQ.error} onRetry={imdQ.refresh} /></div>}
        <div className="mt-4 grid grid-cols-2 gap-2.5 sm:grid-cols-5">
          {[
            ['rain', '2025 total rain', rain(rainStats?.total_rainfall_mm as number | undefined)],
            ['clock', 'Rainy / dry days', rainStats ? `${String(rainStats.rainy_days)} / ${String(rainStats.dry_days)}` : '—'],
            ['sun', 'Forecast max', temp(nextDay?.temp_max_c)],
            ['cloud', 'Forecast rain', rain(nextDay?.precipitation_mm)],
            ['layers', 'Grid distance', gridLoc ? `${formatNum(gridLoc.distance_from_farm_km as number, 1)} km` : '—'],
          ].map(([icon, label, value]) => (
            <div key={String(label)} className="rounded-xl border border-line bg-subtle p-3">
              <Icon name={String(icon)} size={18} className="text-brand" />
              <p className="mt-2 text-sm text-muted">{label}</p>
              <strong className="font-heading text-lg">{value}</strong>
            </div>
          ))}
        </div>
        <p className="mt-3 text-xs text-muted">
          Note: Open-Meteo forecast does not include relative humidity or an issue timestamp; IMD 2025 is full-year observed gridded rainfall (0.25°).
        </p>
      </Panel>

      <Panel className="p-4 sm:p-5">
        <Title
          title="Short-range live forecast"
          description={fcstQ.data ? `${fcstQ.data.data_source} · cache: ${fcstQ.data.cache_status ?? 'unknown'}` : 'Open-Meteo daily forecast'}
          action={
            <div className="flex flex-wrap items-center gap-2">
              <Select label="Horizon" value={forecastDays} options={['3 days', '7 days', '14 days', '16 days']} onChange={setForecastDays} />
              <button type="button" className={quiet} onClick={fcstQ.refresh} disabled={fcstQ.loading}>Refresh</button>
            </div>
          }
        />
        <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
          <div className="inline-flex rounded-lg bg-subtle p-0.5" aria-label="Forecast metric">
            {(['temperature', 'rainfall', 'humidity'] as const).map(m => (
              <button key={m} type="button" aria-pressed={metric === m} onClick={() => setMetric(m)} className={`min-h-11 rounded-md px-3 text-sm font-semibold capitalize ${metric === m ? 'bg-panel text-brand shadow-panel' : 'text-muted hover:text-ink'}`}>
                {m}
              </button>
            ))}
          </div>
          <Badge tone="blue">LIVE_FORECAST_OPEN_METEO</Badge>
        </div>
        {fcstQ.loading && <div className="mt-3"><LoadingCard label="Fetching Open-Meteo forecast…" /></div>}
        {fcstQ.error && <div className="mt-3"><ErrorCard title="Forecast unavailable" error={fcstQ.error} onRetry={fcstQ.refresh} /></div>}
        {fcstQ.data && !fcstQ.loading && (
          <>
            <LiveWeatherChart data={forecastPoints} mode={metric} imperial={imperial} label={`Open-Meteo ${metric} forecast chart`} />
            <div className="mt-3 flex snap-x gap-2 overflow-x-auto pb-2">
              {fcstQ.data.records.map(row => (
                <div key={row.date} className="min-w-32 snap-start rounded-xl border border-line bg-subtle p-3 text-sm">
                  <strong>{formatDay(parseDay(row.date))}</strong>
                  <Icon name={(row.precipitation_mm ?? 0) > 9 ? 'rain' : 'cloud'} className="my-2 text-brand" />
                  <p>{temp(row.temp_max_c)} / {temp(row.temp_min_c)}</p>
                  <p className="mt-1 text-muted">{rain(row.precipitation_mm)}</p>
                </div>
              ))}
            </div>
          </>
        )}
      </Panel>

      <Panel className="p-4 sm:p-5">
        <Title
          title="Historical weather series"
          description={histQ.data ? `${histQ.data.data_source} (${histQ.data.data_type}) · ${startDate} to ${endDate}${histQ.data.fallback_used ? ' · fallback used' : ''}` : 'NASA POWER primary with Open-Meteo / IMD fallback'}
          action={<Select label="Window" value={histRange} options={['14 days', '30 days', '90 days']} onChange={setHistRange} />}
        />
        {histQ.loading && <div className="mt-3"><LoadingCard label="Fetching historical weather series…" /></div>}
        {histQ.error && <div className="mt-3"><ErrorCard title="Historical weather unavailable" error={histQ.error} onRetry={histQ.refresh} /></div>}
        {histQ.data && !histQ.loading && (
          <>
            <div className="mt-2 flex flex-wrap gap-2">
              <Badge tone={histQ.data.fallback_used ? 'amber' : 'green'}>{histQ.data.data_type}</Badge>
              <Badge tone="neutral">Cache: {histQ.data.cache_status ?? 'unknown'}</Badge>
              <Badge tone="neutral">{histPoints.length} daily records</Badge>
            </div>
            <LiveWeatherChart data={histPoints} mode={metric} imperial={imperial} label={`Historical ${metric} series chart`} />
          </>
        )}
      </Panel>

      <div className="grid gap-4 lg:grid-cols-2">
        <Panel className="p-4 sm:p-5">
          <Title
            title="Monsoon onset heuristic (M2)"
            description="16-year NASA POWER rainfall heuristic (NOT official IMD declaration)."
            action={<Select label="Year" value={onsetYear} options={['2025', '2024', '2023', '2022', '2021', '2020']} onChange={setOnsetYear} />}
          />
          {onsetQ.loading && <div className="mt-3"><LoadingCard label="Analyzing monsoon onset…" /></div>}
          {onsetQ.error && <div className="mt-3"><ErrorCard title="Monsoon onset unavailable" error={onsetQ.error} onRetry={onsetQ.refresh} /></div>}
          {onsetQ.data && !onsetQ.loading && (
            <dl className="mt-3 divide-y divide-line text-sm">
              {[
                ['Status', <Badge key="st" tone={riskBandTone(String(onsetQ.data.status))}>{String(onsetQ.data.status ?? '—')}</Badge>],
                ['Sustained onset', String(onsetQ.data.sustained_onset_date ?? 'Not detected')],
                ['Median baseline onset', String(onsetQ.data.median_onset_date ?? '—')],
                ['Delay vs median', onsetQ.data.delay_days !== null && onsetQ.data.delay_days !== undefined ? `${String(onsetQ.data.delay_days)} days` : '—'],
                ['False onset flagged', onsetQ.data.is_false_onset ? 'Yes' : 'No'],
                ['Reference district', `${String((onsetQ.data.reference_point as Record<string, unknown> | undefined)?.reference_district ?? '—')} (${formatNum((onsetQ.data.reference_point as Record<string, unknown> | undefined)?.reference_distance_km as number, 1)} km)`],
              ].map(([k, v]) => (
                <div key={String(k)} className="flex items-center justify-between gap-3 py-2">
                  <dt className="text-muted">{k}</dt>
                  <dd className="text-right font-semibold">{v}</dd>
                </div>
              ))}
            </dl>
          )}
        </Panel>

        <Panel className="p-4 sm:p-5">
          <Title
            title="Observed 2025 dry spells (Kharif)"
            description="Consecutive dry days (< 2.5 mm) in Jun–Oct 2025 IMD grid data."
            action={dryQ.data && <Badge tone="amber">{String(dryQ.data.dry_spell_count ?? drySpells.length)} events</Badge>}
          />
          {dryQ.loading && <div className="mt-3"><LoadingCard label="Loading dry spells…" /></div>}
          {dryQ.error && <div className="mt-3"><ErrorCard title="Dry spell lookup failed" error={dryQ.error} onRetry={dryQ.refresh} /></div>}
          {dryQ.data && !dryQ.loading && (
            drySpells.length ? (
              <div className="mt-3 max-h-64 overflow-y-auto rounded-lg border border-line">
                <table className="w-full text-left text-sm">
                  <thead className="sticky top-0 bg-subtle">
                    <tr>
                      <th className="p-2.5">Start</th>
                      <th className="p-2.5">End</th>
                      <th className="p-2.5">Days</th>
                      <th className="p-2.5">Rain</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-line">
                    {drySpells.map((sp, i) => (
                      <tr key={`${String(sp.start_date)}-${i}`}>
                        <td className="p-2.5">{String(sp.start_date)}</td>
                        <td className="p-2.5">{String(sp.end_date)}</td>
                        <td className="p-2.5 font-semibold">{String(sp.duration_days)}</td>
                        <td className="p-2.5">{rain(sp.total_rainfall_mm as number | undefined)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <p className="mt-3 text-sm text-muted">No qualifying dry spells recorded in Jun–Oct 2025 for this grid cell.</p>
            )
          )}
        </Panel>
      </div>

      <WaterTelemetrySection district={context.district} />
      {inspector}
    </>
  )
}
