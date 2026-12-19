/**
 * Shared live-data hooks and coordinate resolution helpers for Phase 2 pages.
 * Zero fabricated weather, risk, or farm data.
 */

import { useCallback, useEffect, useState } from 'react'
import { apiBase, v2Api } from './api'
import { toLgdDistrictName } from './locations'
import { districts as demoDistricts, type Context } from '../demo'

const districtCentroidCache = new Map<string, ResolvedCoords>()

export type ResolvedCoords = {
  latitude: number
  longitude: number
  source: 'explicit' | 'lgd' | 'fallback'
  villageName?: string
  lgdCode?: string
  soilStatus?: string
}

export function getExplicitCoords(context: Context): ResolvedCoords | null {
  const lat = Number(context.latitude)
  const lon = Number(context.longitude)
  if (
    context.latitude &&
    context.longitude &&
    Number.isFinite(lat) &&
    Number.isFinite(lon) &&
    Math.abs(lat) <= 90 &&
    Math.abs(lon) <= 180
  ) {
    return { latitude: lat, longitude: lon, source: 'explicit' }
  }
  return null
}

/**
 * Resolves coordinates for ALL 33 Telangana districts cleanly without silently
 * substituting Nalgonda or firing duplicate transient requests:
 *   1. Explicit farm/village lat & lon
 *   2. Real LGD polygon centroid via GET /api/v2/geo/villages?district=<LGD>&category=ALL&limit=1
 *      (handles IMD->LGD name mapping and urban-only districts like HYDERABAD!)
 *   3. Offline demo fallback ONLY when VITE_API_BASE_URL is unset
 */
export function useResolvedCoords(context: Context): {
  coords: ResolvedCoords | null
  resolving: boolean
  error: string | null
} {
  const explicit = getExplicitCoords(context)
  const districtKey = toLgdDistrictName(context.district)
  const [cached, setCached] = useState<{ key: string; coords: ResolvedCoords | null; error: string | null }>({
    key: '',
    coords: null,
    error: null,
  })
  const [resolving, setResolving] = useState(false)

  useEffect(() => {
    if (explicit || !districtKey) return
    const hit = districtCentroidCache.get(districtKey)
    if (hit) {
      setCached({ key: districtKey, coords: hit, error: null })
      setResolving(false)
      return
    }
    if (!apiBase) {
      const fallback = demoDistricts.find(d => toLgdDistrictName(d.name) === districtKey)
      setCached({
        key: districtKey,
        coords: fallback
          ? { latitude: Number(fallback.lat), longitude: Number(fallback.lon), source: 'fallback' }
          : null,
        error: fallback
          ? null
          : `Data unavailable for "${context.district}" in offline demo mode.`,
      })
      setResolving(false)
      return
    }

    const controller = new AbortController()
    setResolving(true)
    setCached({ key: districtKey, coords: null, error: null })
    v2Api.geo
      .villages({ district: districtKey, category: 'ALL', limit: 1 }, controller.signal)
      .then(res => {
        if (controller.signal.aborted) return
        const first = res.villages[0]
        if (first && Number.isFinite(first.lat) && Number.isFinite(first.lon)) {
          const entry: ResolvedCoords = {
            latitude: first.lat,
            longitude: first.lon,
            source: 'lgd',
            villageName: first.name,
            lgdCode: first.lgd_code,
            soilStatus: first.soil_status,
          }
          districtCentroidCache.set(districtKey, entry)
          setCached({ key: districtKey, coords: entry, error: null })
        } else {
          setCached({
            key: districtKey,
            coords: null,
            error: `Data unavailable for "${context.district}": no LGD polygon matched "${districtKey}". Enter latitude & longitude in Farm Analysis.`,
          })
        }
      })
      .catch(() => {
        if (controller.signal.aborted) return
        setCached({
          key: districtKey,
          coords: null,
          error: `Unable to resolve coordinates for "${context.district}". Enter latitude & longitude in Farm Analysis.`,
        })
      })
      .finally(() => {
        if (!controller.signal.aborted) setResolving(false)
      })
    return () => controller.abort()
  }, [explicit?.latitude, explicit?.longitude, districtKey, context.district])

  if (explicit) return { coords: explicit, resolving: false, error: null }
  if (!districtKey) return { coords: null, resolving: false, error: 'Select a Telangana district.' }
  const hit = districtCentroidCache.get(districtKey)
  if (hit) return { coords: hit, resolving: false, error: null }
  if (cached.key === districtKey) return { coords: cached.coords, resolving, error: cached.error }
  return { coords: null, resolving: !!apiBase, error: null }
}

export type AsyncState<T> = {
  data: T | null
  loading: boolean
  error: string | null
  refresh: () => void
}

export function useLiveQuery<T>(
  key: string,
  fetcher: (signal: AbortSignal) => Promise<T>,
  enabled: boolean,
): AsyncState<T> {
  const [nonce, setNonce] = useState(0)
  const [state, setState] = useState<{ key: string; data: T | null; loading: boolean; error: string | null }>({
    key: '',
    data: null,
    loading: false,
    error: null,
  })

  useEffect(() => {
    if (!enabled) {
      setState({ key, data: null, loading: false, error: null })
      return
    }
    const controller = new AbortController()
    setState(prev => ({
      key,
      data: prev.key === key ? prev.data : null,
      loading: true,
      error: null,
    }))
    fetcher(controller.signal)
      .then(data => {
        if (!controller.signal.aborted) {
          setState({ key, data, loading: false, error: null })
        }
      })
      .catch(err => {
        if (!controller.signal.aborted) {
          setState(prev => ({
            key,
            data: prev.key === key ? prev.data : null,
            loading: false,
            error: err instanceof Error ? err.message : 'Request failed.',
          }))
        }
      })
    return () => controller.abort()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, enabled, nonce])

  const refresh = useCallback(() => setNonce(n => n + 1), [])
  if (!enabled) return { data: null, loading: false, error: null, refresh }
  if (state.key !== key) return { data: null, loading: true, error: null, refresh }
  return { data: state.data, loading: state.loading, error: state.error, refresh }
}

export function riskBandTone(band: string | null | undefined): string {
  const b = (band ?? '').toUpperCase()
  if (b === 'CRITICAL' || b === 'HIGH' || b === 'SEVERELY_DELAYED') return 'red'
  if (b === 'MODERATE' || b === 'MEDIUM' || b === 'MODERATELY_DELAYED') return 'amber'
  if (b === 'LOW' || b === 'ON_TIME' || b === 'EARLY' || b === 'AVAILABLE') return 'green'
  if (b === 'INFO' || b === 'INFORMATIONAL') return 'blue'
  return 'neutral'
}

export function formatPct(prob: number | null | undefined): string {
  if (typeof prob !== 'number' || !Number.isFinite(prob)) return '—'
  return `${(prob * 100).toFixed(1)}%`
}

export function formatNum(val: number | null | undefined, digits = 1): string {
  if (typeof val !== 'number' || !Number.isFinite(val)) return '—'
  return val.toLocaleString('en-IN', { maximumFractionDigits: digits })
}
