/**
 * Typed client wrappers for SeasonShield V2 (/api/v2/*) routes (Milestones 1–6).
 *
 * Intentionally excludes:
 * - Any non-existent /api/v2/auth/me route.
 * - Admin X-Admin-Key endpoints (/jobs/*, /push/dispatch) — never expose admin keys in browsers.
 */

import { apiRequest, EXTENDED_TIMEOUT_MS } from './client'
import type {
  CostBenefitRequest,
  FarmCreateRequest,
  FarmListResponse,
  FarmOut,
  FarmWaterContextResponse,
  LoginRequest,
  NotificationPreferences,
  OptimizeRequest,
  PlanHistoryResponse,
  PreferencesUpdateRequest,
  PushSubscriptionCreateRequest,
  PushSubscriptionOut,
  ReassessRequest,
  RegisterRequest,
  SimulateScenarioRequest,
  TaskStatusUpdateRequest,
  TokenResponse,
  V2AlertItem,
  V2AlertListResponse,
  V2NotificationListResponse,
  VapidPublicKeyResponse,
  VillageDetailResponse,
  VillageListResponse,
  WaterCoverageResponse,
  WaterStationOut,
} from './types'

export const v2Api = {
  // M1 Auth (no /me endpoint exists on backend)
  auth: {
    register: (body: RegisterRequest, signal?: AbortSignal) =>
      apiRequest<TokenResponse>('/api/v2/auth/register', { method: 'POST', body, signal }),
    login: (body: LoginRequest, signal?: AbortSignal) =>
      apiRequest<TokenResponse>('/api/v2/auth/token', { method: 'POST', body, signal }),
  },

  // M1 Geo (10,455 LGD villages)
  geo: {
    villages: (
      query?: {
        district?: string
        mandal?: string
        q?: string
        category?: string
        limit?: number
        offset?: number
      },
      signal?: AbortSignal,
    ) => apiRequest<VillageListResponse>('/api/v2/geo/villages', { query, signal }),
    villageDetail: (lgdCode: string, objectId?: number, signal?: AbortSignal) =>
      apiRequest<VillageDetailResponse>(`/api/v2/geo/villages/${encodeURIComponent(lgdCode)}`, {
        query: { object_id: objectId },
        signal,
      }),
  },

  // M1 Farms (Bearer JWT, owner-scoped)
  farms: {
    list: (includeArchived = false, signal?: AbortSignal) =>
      apiRequest<FarmListResponse>('/api/v2/farms', {
        query: { include_archived: includeArchived },
        auth: true,
        signal,
      }),
    get: (farmId: string, signal?: AbortSignal) =>
      apiRequest<FarmOut>(`/api/v2/farms/${encodeURIComponent(farmId)}`, { auth: true, signal }),
    create: (body: FarmCreateRequest, signal?: AbortSignal) =>
      apiRequest<FarmOut>('/api/v2/farms', { method: 'POST', body, auth: true, signal }),
  },

  // M2 Monsoon Onset, Season Planning & Decision Optimizer
  planning: {
    monsoonOnset: (
      query: {
        latitude: number
        longitude: number
        year?: number
        as_of_date?: string
        baseline_start?: number
        baseline_end?: number
      },
      signal?: AbortSignal,
    ) =>
      apiRequest<Record<string, unknown>>('/api/v2/weather/monsoon-onset', {
        query,
        signal,
        timeoutMs: EXTENDED_TIMEOUT_MS,
      }),
    getSeasonPlan: (farmId: string, version?: number, signal?: AbortSignal) =>
      apiRequest<Record<string, unknown>>(
        `/api/v2/farms/${encodeURIComponent(farmId)}/season-plan`,
        { query: { version }, auth: true, signal },
      ),
    reassess: (farmId: string, body: ReassessRequest, signal?: AbortSignal) =>
      apiRequest<Record<string, unknown>>(
        `/api/v2/farms/${encodeURIComponent(farmId)}/season-plan/reassess`,
        { method: 'POST', body, auth: true, signal, timeoutMs: EXTENDED_TIMEOUT_MS },
      ),
    history: (farmId: string, query?: { limit?: number; offset?: number }, signal?: AbortSignal) =>
      apiRequest<PlanHistoryResponse>(
        `/api/v2/farms/${encodeURIComponent(farmId)}/season-plan/history`,
        { query, auth: true, signal },
      ),
    updateTask: (
      farmId: string,
      taskId: string,
      body: TaskStatusUpdateRequest,
      signal?: AbortSignal,
    ) =>
      apiRequest<Record<string, unknown>>(
        `/api/v2/farms/${encodeURIComponent(farmId)}/season-plan/tasks/${encodeURIComponent(taskId)}`,
        { method: 'PATCH', body, auth: true, signal },
      ),
    optimize: (farmId: string, body: OptimizeRequest, signal?: AbortSignal) =>
      apiRequest<Record<string, unknown>>(
        `/api/v2/farms/${encodeURIComponent(farmId)}/optimize`,
        { method: 'POST', body, auth: true, signal, timeoutMs: EXTENDED_TIMEOUT_MS },
      ),
  },

  // M3 Scenario Simulator & Cost-Benefit
  scenarios: {
    analogs: (
      farmId: string,
      query?: { analog_regime?: string; baseline_start?: number; baseline_end?: number },
      signal?: AbortSignal,
    ) =>
      apiRequest<Record<string, unknown>>(
        `/api/v2/farms/${encodeURIComponent(farmId)}/scenarios/analogs`,
        { query, auth: true, signal, timeoutMs: EXTENDED_TIMEOUT_MS },
      ),
    simulate: (farmId: string, body: SimulateScenarioRequest, signal?: AbortSignal) =>
      apiRequest<Record<string, unknown>>(
        `/api/v2/farms/${encodeURIComponent(farmId)}/scenarios/simulate`,
        { method: 'POST', body, auth: true, signal, timeoutMs: EXTENDED_TIMEOUT_MS },
      ),
    costBenefit: (farmId: string, body: CostBenefitRequest, signal?: AbortSignal) =>
      apiRequest<Record<string, unknown>>(
        `/api/v2/farms/${encodeURIComponent(farmId)}/cost-benefit`,
        { method: 'POST', body, auth: true, signal },
      ),
    marketSnapshotInfo: (commodity?: string, signal?: AbortSignal) =>
      apiRequest<Record<string, unknown>>('/api/v2/economics/market-snapshot-info', {
        query: { commodity },
        signal,
      }),
  },

  // M4 Alerts, Notifications & Preferences (owner-scoped JWT)
  alerts: {
    list: (
      query?: {
        farm_id?: string
        hazard_type?: string
        severity?: string
        status?: string
        limit?: number
        offset?: number
      },
      signal?: AbortSignal,
    ) => apiRequest<V2AlertListResponse>('/api/v2/alerts', { query, auth: true, signal }),
    get: (alertId: string, signal?: AbortSignal) =>
      apiRequest<V2AlertItem>(`/api/v2/alerts/${encodeURIComponent(alertId)}`, {
        auth: true,
        signal,
      }),
    acknowledge: (alertId: string, action: 'acknowledge' | 'dismiss', signal?: AbortSignal) =>
      apiRequest<V2AlertItem>(`/api/v2/alerts/${encodeURIComponent(alertId)}/acknowledge`, {
        method: 'POST',
        body: { action },
        auth: true,
        signal,
      }),
    notifications: (
      query?: {
        unread_only?: boolean
        severity?: string
        farm_id?: string
        limit?: number
        offset?: number
      },
      signal?: AbortSignal,
    ) =>
      apiRequest<V2NotificationListResponse>('/api/v2/notifications', {
        query,
        auth: true,
        signal,
      }),
    markNotificationRead: (notificationId: string, signal?: AbortSignal) =>
      apiRequest<{ notification_id: string; is_read: boolean; read_at_utc: string | null }>(
        `/api/v2/notifications/${encodeURIComponent(notificationId)}/read`,
        { method: 'POST', auth: true, signal },
      ),
    markAllRead: (farmId?: string, signal?: AbortSignal) =>
      apiRequest<{ marked_read_count: number }>('/api/v2/notifications/read-all', {
        method: 'POST',
        query: { farm_id: farmId },
        auth: true,
        signal,
      }),
    getPreferences: (signal?: AbortSignal) =>
      apiRequest<NotificationPreferences>('/api/v2/notifications/preferences', {
        auth: true,
        signal,
      }),
    updatePreferences: (body: PreferencesUpdateRequest, signal?: AbortSignal) =>
      apiRequest<NotificationPreferences>('/api/v2/notifications/preferences', {
        method: 'PUT',
        body,
        auth: true,
        signal,
      }),
  },

  // M5 Browser Web Push (user endpoints only; dispatch requires admin key server-side)
  push: {
    vapidPublicKey: (signal?: AbortSignal) =>
      apiRequest<VapidPublicKeyResponse>('/api/v2/push/vapid-public-key', { signal }),
    listSubscriptions: (signal?: AbortSignal) =>
      apiRequest<{ total: number; subscriptions: PushSubscriptionOut[] }>(
        '/api/v2/push/subscriptions',
        { auth: true, signal },
      ),
    createSubscription: (body: PushSubscriptionCreateRequest, signal?: AbortSignal) =>
      apiRequest<PushSubscriptionOut>('/api/v2/push/subscriptions', {
        method: 'POST',
        body,
        auth: true,
        signal,
      }),
    deleteSubscription: (subscriptionId: string, signal?: AbortSignal) =>
      apiRequest<{ deleted: boolean; subscription_id: string }>(
        `/api/v2/push/subscriptions/${encodeURIComponent(subscriptionId)}`,
        { method: 'DELETE', auth: true, signal },
      ),
    deliveries: (
      query?: { status?: string; notification_id?: string; limit?: number; offset?: number },
      signal?: AbortSignal,
    ) =>
      apiRequest<{ total: number; limit: number; offset: number; deliveries: Array<Record<string, unknown>> }>(
        '/api/v2/push/deliveries',
        { query, auth: true, signal },
      ),
  },

  // M6 Water Intelligence
  water: {
    coverage: (signal?: AbortSignal) =>
      apiRequest<WaterCoverageResponse>('/api/v2/water/coverage', { signal }),
    stations: (district?: string, signal?: AbortSignal) =>
      apiRequest<{ total: number; coverage_available: boolean; stations: WaterStationOut[] }>(
        '/api/v2/water/stations',
        { query: { district }, signal },
      ),
    sensors: (
      stationCode: string,
      query?: { active_only?: boolean; include_redundant?: boolean },
      signal?: AbortSignal,
    ) =>
      apiRequest<Record<string, unknown>>(
        `/api/v2/water/stations/${encodeURIComponent(stationCode)}/sensors`,
        { query, signal },
      ),
    telemetry: (
      stationCode: string,
      query: {
        data_type: string
        start_date?: string
        end_date?: string
        canonical_unit?: boolean
        trend_days?: number
        limit?: number
      },
      signal?: AbortSignal,
    ) =>
      apiRequest<Record<string, unknown>>(
        `/api/v2/water/stations/${encodeURIComponent(stationCode)}/telemetry`,
        { query, signal },
      ),
    farmWaterContext: (farmId: string, signal?: AbortSignal) =>
      apiRequest<FarmWaterContextResponse>(
        `/api/v2/farms/${encodeURIComponent(farmId)}/water-context`,
        { auth: true, signal },
      ),
  },
}
