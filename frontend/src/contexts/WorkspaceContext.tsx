/**
 * Shared Workspace Context holding selected district, village, farm, crop,
 * season, sowing date, and water source grounded in real backend values.
 *
 * - Loads verified 33 Telangana districts from GET /districts when reachable.
 * - Loads authenticated user's persisted farms from GET /api/v2/farms when signed in.
 * - Never fabricates backend records when offline.
 */

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from 'react'
import { apiBase, v1Api, v2Api } from '../lib/api'
import type { FarmOut, SupportedCrop, VillageSummaryOut } from '../lib/api'
import { SUPPORTED_CROPS, VALID_WATER_SOURCES } from '../lib/api'
import { districtsEqual, matchDistrictOption } from '../lib/locations'
import { addDays, dateKey, districts as fallbackDistricts, seasons } from '../demo'
import { useAuth } from './AuthContext'

const PREF_KEY = 'seasonshield.workspace.v1'

type StoredPrefs = {
  district?: string
  crop?: string
  season?: string
  waterSource?: string
}

function readPrefs(): StoredPrefs {
  try {
    const raw = window.localStorage.getItem(PREF_KEY)
    return raw ? (JSON.parse(raw) as StoredPrefs) : {}
  } catch {
    return {}
  }
}

export type WorkspaceContextValue = {
  district: string
  districtOptions: string[]
  districtsSource: 'backend' | 'fallback'
  village: VillageSummaryOut | null
  farm: FarmOut | null
  farms: FarmOut[]
  farmsLoading: boolean
  farmsError: string | null
  crop: SupportedCrop | string
  cropOptions: readonly string[]
  season: string
  seasonOptions: readonly string[]
  sowingDate: string
  waterSource: string
  waterSourceOptions: readonly string[]
  setDistrict: (district: string) => void
  setVillage: (village: VillageSummaryOut | null) => void
  setFarm: (farm: FarmOut | null) => void
  setCrop: (crop: string) => void
  setSeason: (season: string) => void
  setSowingDate: (sowingDate: string) => void
  setWaterSource: (waterSource: string) => void
  refreshFarms: () => Promise<void>
}

const WorkspaceContext = createContext<WorkspaceContextValue | null>(null)

export function WorkspaceProvider({ children }: { children: ReactNode }) {
  const { isAuthenticated, token } = useAuth()
  const initialPrefs = useMemo(() => readPrefs(), [])

  const [districtOptions, setDistrictOptions] = useState<string[]>(() =>
    fallbackDistricts.map(d => d.name),
  )
  const [districtsSource, setDistrictsSource] = useState<'backend' | 'fallback'>('fallback')
  const [district, setDistrictState] = useState<string>(initialPrefs.district || 'Nalgonda')
  const [village, setVillage] = useState<VillageSummaryOut | null>(null)
  const [farm, setFarm] = useState<FarmOut | null>(null)
  const [farms, setFarms] = useState<FarmOut[]>([])
  const [farmsLoading, setFarmsLoading] = useState(false)
  const [farmsError, setFarmsError] = useState<string | null>(null)
  const [crop, setCropState] = useState<string>(
    initialPrefs.crop && (SUPPORTED_CROPS as readonly string[]).includes(initialPrefs.crop)
      ? initialPrefs.crop
      : 'Rice',
  )
  const [season, setSeasonState] = useState<string>(
    initialPrefs.season && seasons.includes(initialPrefs.season) ? initialPrefs.season : 'Kharif',
  )
  const [sowingDate, setSowingDate] = useState<string>(() => dateKey(addDays(new Date(), -34)))
  const [waterSource, setWaterSourceState] = useState<string>(
    initialPrefs.waterSource &&
      (initialPrefs.waterSource === 'Not specified' ||
        (VALID_WATER_SOURCES as readonly string[]).includes(initialPrefs.waterSource))
      ? initialPrefs.waterSource
      : 'Not specified',
  )

  useEffect(() => {
    try {
      window.localStorage.setItem(
        PREF_KEY,
        JSON.stringify({ district, crop, season, waterSource }),
      )
    } catch {
      // Ignore storage restrictions.
    }
  }, [district, crop, season, waterSource])

  // Load 33 verified Telangana districts from V1 /districts
  useEffect(() => {
    if (!apiBase) return
    const controller = new AbortController()
    v1Api
      .districts(controller.signal)
      .then(res => {
        if (!controller.signal.aborted && Array.isArray(res.districts) && res.districts.length) {
          setDistrictOptions(res.districts)
          setDistrictsSource('backend')
          setDistrictState(prev => matchDistrictOption(prev, res.districts))
        }
      })
      .catch(() => {
        // Keep honest fallback state without fabricating districts.
      })
    return () => controller.abort()
  }, [])

  const refreshFarms = useCallback(async () => {
    if (!apiBase || !isAuthenticated || !token) {
      setFarms([])
      setFarm(null)
      setFarmsError(null)
      return
    }
    setFarmsLoading(true)
    setFarmsError(null)
    try {
      const res = await v2Api.farms.list(false)
      setFarms(res.farms)
      setFarm(prev =>
        prev ? (res.farms.find(f => f.id === prev.id) ?? res.farms[0] ?? null) : (res.farms[0] ?? null),
      )
    } catch (err) {
      setFarmsError(err instanceof Error ? err.message : 'Unable to load saved farms.')
    } finally {
      setFarmsLoading(false)
    }
  }, [isAuthenticated, token])

  useEffect(() => {
    void refreshFarms()
  }, [refreshFarms])

  const setDistrict = useCallback((next: string) => {
    setDistrictState(next)
    setVillage(prev => (prev && districtsEqual(prev.district, next) ? prev : null))
    setFarm(prev => (prev && districtsEqual(prev.district, next) ? prev : null))
  }, [])

  const value = useMemo<WorkspaceContextValue>(
    () => ({
      district,
      districtOptions,
      districtsSource,
      village,
      farm,
      farms,
      farmsLoading,
      farmsError,
      crop,
      cropOptions: SUPPORTED_CROPS,
      season,
      seasonOptions: seasons,
      sowingDate,
      waterSource,
      waterSourceOptions: VALID_WATER_SOURCES,
      setDistrict,
      setVillage,
      setFarm,
      setCrop: setCropState,
      setSeason: setSeasonState,
      setSowingDate,
      setWaterSource: setWaterSourceState,
      refreshFarms,
    }),
    [
      district,
      districtOptions,
      districtsSource,
      village,
      farm,
      farms,
      farmsLoading,
      farmsError,
      crop,
      season,
      sowingDate,
      waterSource,
      setDistrict,
      refreshFarms,
    ],
  )

  return <WorkspaceContext.Provider value={value}>{children}</WorkspaceContext.Provider>
}

export function useWorkspace(): WorkspaceContextValue {
  const ctx = useContext(WorkspaceContext)
  if (!ctx) throw new Error('useWorkspace must be used inside <WorkspaceProvider>.')
  return ctx
}
