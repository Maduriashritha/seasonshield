import { useEffect, useState } from 'react'
import { apiBase, v1Api } from './lib/api'

export const severities = ['Critical', 'High', 'Moderate', 'Informational'] as const
export type Severity = (typeof severities)[number]
export const types = [
  'Delayed monsoon',
  'Dry spell',
  'Excess rain',
  'Crop-stage reminder',
  'Forecast update',
  'Risk assessment',
  'Plan revision',
  'General advisory',
] as const
export type NotificationType = (typeof types)[number]
export type InboxItem = {
  id: string
  title: string
  description: string
  action?: string
  at?: string
  place: string
  district: string
  crop?: string
  severity: Severity
  type: NotificationType
  source: 'FastAPI' | 'Workspace'
}

const record = (value: unknown): Record<string, unknown> =>
  value !== null && typeof value === 'object' && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : {}
const text = (...values: unknown[]) =>
  values.find(v => typeof v === 'string' && v.trim()) as string | undefined
const timestamp = (value: unknown) =>
  typeof value === 'string' && Number.isFinite(Date.parse(value)) ? value : undefined

const list = (data: unknown, key: string): unknown[] | undefined => {
  if (Array.isArray(data)) return data
  const root = record(data)
  for (const container of [root, record(root.data)]) {
    if (Array.isArray(container[key])) return container[key] as unknown[]
    if (Array.isArray(container.items)) return container.items as unknown[]
  }
  if (Array.isArray(root.data)) return root.data
  return undefined
}

function mapSeverity(raw: unknown): Severity | undefined {
  const s = typeof raw === 'string' ? raw.trim().toLowerCase() : ''
  if (s === 'critical') return 'Critical'
  if (s === 'high') return 'High'
  if (s === 'moderate' || s === 'medium') return 'Moderate'
  if (s === 'informational' || s === 'info' || s === 'low') return 'Informational'
  return undefined
}

function mapAlertType(rawKind: string): NotificationType {
  const kind = rawKind.toLowerCase().replace(/[_-]+/g, ' ')
  if (kind.includes('monsoon') && kind.includes('delay')) return types[0]
  if (kind.includes('dry spell')) return types[1]
  if (/excess.*rain|heavy rain/.test(kind)) return types[2]
  if (/crop stage|growth stage/.test(kind)) return types[3]
  if (kind.includes('forecast')) return types[4]
  if (kind.includes('risk')) return types[5]
  if (kind.includes('plan')) return types[6]
  return types[7]
}

function extractAiAction(aiExplanation: unknown): string | undefined {
  if (typeof aiExplanation === 'string' && aiExplanation.trim()) return aiExplanation.trim()
  const obj = record(aiExplanation)
  return text(obj.recommended_action, obj.action, obj.summary, obj.explanation)
}

export function readVillages(data: unknown): string[] {
  const rows = list(data, 'villages')
  if (!rows) {
    throw new Error('The village list response format is not recognized. You can still enter a name.')
  }
  return [
    ...new Set(
      rows.flatMap(row => {
        const name = text(row, record(row).name, record(row).village, record(row).village_name)
        return name ? [name.trim()] : []
      }),
    ),
  ].sort()
}

/**
 * Parses BOTH real backend alert schemas honestly:
 * - Frozen V1 `/alerts`: { severity, risk_type, crop, critical_crop_day, historical_event, message, ai_explanation }
 * - V2 `/api/v2/alerts`: { alert_id, hazard_type, severity, title, what_changed, why_triggered, recommended_action, created_at_utc }
 */
export function readAlertFeed(data: unknown, district: string): InboxItem[] {
  const rows = list(data, 'alerts')
  if (!rows) throw new Error('The alert feed response format is not recognized.')
  const items = rows.flatMap((row): InboxItem[] => {
    const r = record(row)
    const severity = mapSeverity(r.severity ?? r.level)
    if (!severity) return []

    const rawKind = text(r.hazard_type, r.risk_type, r.type, r.alert_type, r.event_type, r.event) ?? ''
    const type = mapAlertType(rawKind)
    const isV1DrySpell = typeof r.risk_type === 'string' && typeof r.message === 'string'

    const title =
      text(r.title, r.alert_title, r.name) ??
      (isV1DrySpell
        ? `${type} overlap · Crop day ${String(r.critical_crop_day ?? '—')}`
        : undefined)
    const description =
      text(r.description, r.what_changed, r.why_triggered, r.message, r.explanation) ?? undefined
    if (!title || !description) return []

    const hist = record(r.historical_event)
    const area = text(r.district) ?? district
    const place = [text(r.village), text(r.location) ?? area].filter(Boolean).join(', ')
    const at =
      timestamp(r.assessed_at_utc) ??
      timestamp(r.created_at_utc) ??
      timestamp(r.timestamp) ??
      timestamp(r.issued_at) ??
      timestamp(r.created_at) ??
      timestamp(hist.start_date) ??
      timestamp(r.date)

    const backendId =
      typeof r.id === 'number'
        ? String(r.id)
        : text(r.alert_id, r.id)

    const action =
      text(r.action, r.recommended_action, r.suggested_action, r.recommendation) ??
      extractAiAction(r.ai_explanation)

    return [
      {
        id: `api:${area}:${backendId ?? `${type}:${title}:${at ?? description}`}`,
        title,
        description,
        severity,
        type,
        place,
        district: area,
        at,
        action,
        crop: text(r.crop),
        source: 'FastAPI',
      },
    ]
  })

  if (rows.length && !items.length) {
    throw new Error('The feed returned records without recognizable severity, title, or message.')
  }
  return [...new Map(items.map(item => [item.id, item])).values()]
}

export type ForecastIssueInfo = {
  issued?: string
  dataType?: string
  cacheStatus?: string
  forecastDays?: number
  summary: string
  risk?: string
  action?: string
}

/**
 * Honest adapter for V1 `GET /weather/forecast`.
 * Open-Meteo responses do NOT include `issued_at`; returns metadata cleanly instead of throwing.
 */
export function readForecastIssue(data: unknown): ForecastIssueInfo {
  const root = record(data)
  const nested = record(root.data)
  let issued: string | undefined
  let risk: string | undefined
  let action: string | undefined
  let summary: string | undefined

  for (const part of [root, record(root.metadata), nested, record(nested.metadata)]) {
    issued = issued ?? timestamp(part.issued_at) ?? timestamp(part.forecast_issued_at)
    const r = record(part.risk_assessment)
    risk = risk ?? text(r.band, r.risk_level)
    action = action ?? text(r.recommended_action)
    summary = summary ?? text(part.summary, part.forecast_summary)
  }

  const dataType = text(root.data_type)
  const cacheStatus = text(root.cache_status)
  const forecastDays = typeof root.forecast_days === 'number' ? root.forecast_days : undefined
  const recordsArr = Array.isArray(root.records) ? root.records : []

  if (!summary) {
    summary = issued
      ? 'FastAPI returned a forecast issue timestamp.'
      : `Open-Meteo returned ${recordsArr.length || forecastDays || 0} forecast day(s) (no issue timestamp provided by upstream API; cache: ${cacheStatus ?? 'unknown'}).`
  }

  return { issued, dataType, cacheStatus, forecastDays, summary, risk, action }
}

export const timeLabel = (at?: string) =>
  at
    ? new Date(at).toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short' })
    : 'Timestamp unavailable'

type Feed = { key: string; items: InboxItem[]; loading: boolean; error?: string }

/**
 * Polls V1 `GET /alerts` using the actual required contract:
 * `latitude`, `longitude`, `crop`, `sowing_date`.
 */
export function useAlertFeed(params: {
  district: string
  crop: string
  sowingDate: string
  latitude?: number
  longitude?: number
}) {
  const { district, crop, sowingDate, latitude, longitude } = params
  const hasCoords =
    typeof latitude === 'number' &&
    Number.isFinite(latitude) &&
    typeof longitude === 'number' &&
    Number.isFinite(longitude)
  const key = `${district}|${crop}|${sowingDate}|${latitude ?? ''}|${longitude ?? ''}`
  const [version, setVersion] = useState(0)
  const [feed, setFeed] = useState<Feed>({ key: '', items: [], loading: false })

  useEffect(() => {
    if (!apiBase || !hasCoords || !sowingDate) return
    const controller = new AbortController()
    async function load() {
      setFeed(prev => ({ key, items: prev.key === key ? prev.items : [], loading: true }))
      try {
        const res = await v1Api.alerts(
          { latitude: latitude!, longitude: longitude!, crop, sowing_date: sowingDate },
          controller.signal,
        )
        const items = readAlertFeed(res, district)
        if (!controller.signal.aborted) setFeed({ key, items, loading: false })
      } catch (e) {
        if (!controller.signal.aborted) {
          setFeed(prev => ({
            key,
            items: prev.key === key ? prev.items : [],
            loading: false,
            error: e instanceof Error ? e.message : 'Unable to load alerts.',
          }))
        }
      }
    }
    void load()
    const interval = window.setInterval(load, 300_000)
    return () => {
      controller.abort()
      window.clearInterval(interval)
    }
  }, [district, crop, sowingDate, latitude, longitude, hasCoords, key, version])

  return {
    ...(feed.key === key ? feed : { key, items: [], loading: !!apiBase && hasCoords && !!sowingDate }),
    refresh: () => setVersion(v => v + 1),
  }
}
