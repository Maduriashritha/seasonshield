/**
 * Typed client wrappers for all 18 frozen SeasonShield V1 GET routes (version 1.4.0).
 */

import { apiRequest, EXTENDED_TIMEOUT_MS } from './client'
import type {
  AnalyzeResponse,
  CropStagesResponse,
  CropVarietiesResponse,
  DistrictsResponse,
  DrySpellsResponse,
  ForecastResponse,
  HealthResponse,
  HistoricalWeatherResponse,
  HomeResponse,
  HybridRiskResponse,
  LocationResponse,
  MlPredictionResponse,
  MlStatusResponse,
  MlTarget,
  RiskResponse,
  V1AlertsResponse,
  V1RecommendationsResponse,
  VillagesV1Response,
  WeatherSummaryResponse,
} from './types'

export const v1Api = {
  home: (signal?: AbortSignal) => apiRequest<HomeResponse>('/', { signal }),

  health: (signal?: AbortSignal) => apiRequest<HealthResponse>('/health', { signal }),

  districts: (signal?: AbortSignal) => apiRequest<DistrictsResponse>('/districts', { signal }),

  villages: (signal?: AbortSignal) => apiRequest<VillagesV1Response>('/villages', { signal }),

  cropVarieties: (crop?: string, signal?: AbortSignal) =>
    apiRequest<CropVarietiesResponse>('/crop-varieties', {
      query: { crop },
      signal,
    }),

  location: (place: string, signal?: AbortSignal) =>
    apiRequest<LocationResponse>('/location', {
      query: { place },
      signal,
    }),

  weather: (latitude: number, longitude: number, signal?: AbortSignal) =>
    apiRequest<WeatherSummaryResponse>('/weather', {
      query: { latitude, longitude },
      signal,
    }),

  weatherHistorical: (
    params: {
      latitude: number
      longitude: number
      start_date?: string
      end_date?: string
      include_records?: boolean
    },
    signal?: AbortSignal,
  ) =>
    apiRequest<HistoricalWeatherResponse>('/weather/historical', {
      query: params,
      signal,
      timeoutMs: EXTENDED_TIMEOUT_MS,
    }),

  weatherForecast: (
    params: { latitude: number; longitude: number; forecast_days?: number },
    signal?: AbortSignal,
  ) =>
    apiRequest<ForecastResponse>('/weather/forecast', {
      query: params,
      signal,
      timeoutMs: EXTENDED_TIMEOUT_MS,
    }),

  drySpells: (latitude: number, longitude: number, signal?: AbortSignal) =>
    apiRequest<DrySpellsResponse>('/dry-spells', {
      query: { latitude, longitude },
      signal,
    }),

  cropStages: (
    params: { latitude: number; longitude: number; crop: string; sowing_date: string },
    signal?: AbortSignal,
  ) =>
    apiRequest<CropStagesResponse>('/crop-stages', {
      query: params,
      signal,
    }),

  risk: (
    params: {
      latitude: number
      longitude: number
      crop: string
      sowing_date: string
      acreage?: number
    },
    signal?: AbortSignal,
  ) =>
    apiRequest<RiskResponse>('/risk', {
      query: params,
      signal,
    }),

  alerts: (
    params: { latitude: number; longitude: number; crop: string; sowing_date: string },
    signal?: AbortSignal,
  ) =>
    apiRequest<V1AlertsResponse>('/alerts', {
      query: params,
      signal,
      timeoutMs: EXTENDED_TIMEOUT_MS,
    }),

  recommendations: (
    params: {
      latitude: number
      longitude: number
      crop: string
      sowing_date: string
      acreage?: number
      water_source?: string
    },
    signal?: AbortSignal,
  ) =>
    apiRequest<V1RecommendationsResponse>('/recommendations', {
      query: params,
      signal,
      timeoutMs: EXTENDED_TIMEOUT_MS,
    }),

  /** Exact V1 contract: requires `place`, `crop`, `sowing_date` (no lat/lon/district keys). */
  analyze: (
    params: {
      place: string
      crop: string
      sowing_date: string
      acreage?: number
      water_source?: string
    },
    signal?: AbortSignal,
  ) =>
    apiRequest<AnalyzeResponse>('/analyze', {
      query: params,
      signal,
      timeoutMs: EXTENDED_TIMEOUT_MS,
    }),

  mlModels: (signal?: AbortSignal) => apiRequest<MlStatusResponse>('/ml/models', { signal }),

  mlPredictRisk: (
    params: {
      latitude: number
      longitude: number
      target?: MlTarget
      as_of_date?: string
    },
    signal?: AbortSignal,
  ) =>
    apiRequest<MlPredictionResponse>('/ml/predict-risk', {
      query: params,
      signal,
      timeoutMs: EXTENDED_TIMEOUT_MS,
    }),

  hybridRisk: (
    params: {
      latitude: number
      longitude: number
      crop: string
      sowing_date: string
      acreage?: number
      as_of_date?: string
    },
    signal?: AbortSignal,
  ) =>
    apiRequest<HybridRiskResponse>('/hybrid-risk', {
      query: params,
      signal,
      timeoutMs: EXTENDED_TIMEOUT_MS,
    }),
}
