/**
 * Shared TypeScript interfaces matching actual SeasonShield V1 (frozen 1.4.0)
 * and V2 (Milestones 1–6) FastAPI response and request schemas.
 *
 * No invented endpoints (e.g., no /api/v2/auth/me) and no fabricated fields.
 */

export type HttpMethod = 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE'

export type QueryValue = string | number | boolean | null | undefined
export type QueryParams = Record<string, QueryValue>

export type V1Endpoint =
  | '/'
  | '/health'
  | '/districts'
  | '/villages'
  | '/crop-varieties'
  | '/location'
  | '/weather'
  | '/weather/historical'
  | '/weather/forecast'
  | '/dry-spells'
  | '/crop-stages'
  | '/risk'
  | '/alerts'
  | '/recommendations'
  | '/analyze'
  | '/ml/models'
  | '/ml/predict-risk'
  | '/hybrid-risk'

export type Endpoint = V1Endpoint | `/api/v2/${string}`

/** Exact canonical values accepted by backend/services/recommendation_engine.py */
export const VALID_WATER_SOURCES = [
  'Borewell',
  'Canal',
  'Well',
  'Rainwater harvesting',
  'Farm pond',
  'Other',
] as const
export type WaterSource = (typeof VALID_WATER_SOURCES)[number]

/** Exact crops defined in backend/models/profiles.py */
export const SUPPORTED_CROPS = ['Rice', 'Cotton', 'Maize', 'Groundnut', 'Red gram'] as const
export type SupportedCrop = (typeof SUPPORTED_CROPS)[number]

export type SpatialProvenance = {
  user_entity_level: string
  geometry_source: string
  weather_source_resolution: string
  ml_training_support: string
  soil_source_resolution?: string
  soil_status?: string
  field_level_calibrated: boolean
  water_source_resolution?: string
  is_live_telemetry?: boolean
  nearest_reference_district?: string
  reference_distance_km?: number
}

// ---------------------------------------------------------------------------
// Frozen V1 response shapes
// ---------------------------------------------------------------------------

export type HomeResponse = {
  message: string
  status: string
  version: string
}

export type HealthResponse = {
  status: 'healthy' | 'degraded' | string
  application: string
  dataset_available: boolean
  varieties_available: boolean
  districts_available: boolean
  cache_writable: boolean
  ml_runtime_available: boolean
  ml_artifacts_present: Record<string, boolean>
  gemini_configured: boolean
}

export type DistrictsResponse = {
  data_source: string
  data_type: string
  state: string
  district_count: number
  districts: string[]
  note?: string
}

export type VillagesV1Response = {
  data_type: string
  villages: string[]
  districts: string[]
  district_count: number
  note?: string
}

export type CropVariety = {
  crop: string
  dataset_crop_label: string
  variety: string
  season: string
  duration_days_min: number | null
  duration_days_max: number | null
  duration_note: string
  duration_source_url: string | null
  duration_confidence: string
  sowing_window: string
  cultivation_practice: string
  water_or_weather_note: string
  source_type: string
  source_url: string
  confidence: string
}

export type CropVarietiesResponse = {
  data_source: string
  crop_filter: string | null
  available_crops: string[]
  variety_count: number
  varieties: CropVariety[]
  notes: string[]
}

export type LocationResult = {
  success: boolean
  place?: string
  display_name?: string
  latitude?: number
  longitude?: number
  message?: string
  error_type?: string
}

export type LocationResponse = {
  message: string
  location: LocationResult
}

export type WeatherSummaryResponse = Record<string, unknown>

export type WeatherRecord = {
  date: string
  precipitation_mm: number | null
  temp_max_c: number | null
  temp_min_c: number | null
  relative_humidity_pct?: number | null
  et0_mm?: number | null
  [key: string]: unknown
}

export type HistoricalWeatherResponse = {
  data_source: string
  data_type: string
  location: { latitude: number; longitude: number }
  period?: { start_date: string | null; end_date: string | null }
  duplicate_dates_removed?: number
  summary?: Record<string, unknown>
  cache_status?: string
  fallback_used?: boolean
  fallback_reasons?: string[]
  records?: WeatherRecord[]
}

export type ForecastResponse = {
  data_source: string
  data_type: string
  location: { latitude: number; longitude: number }
  forecast_days: number
  duplicate_dates_removed?: number
  records: WeatherRecord[]
  cache_status?: string
  /** Open-Meteo currently omits issue timestamps; kept optional for honest handling. */
  issued_at?: string
  forecast_issued_at?: string
}

export type DrySpellsResponse = Record<string, unknown>

export type CriticalStageOverlap = {
  crop_day: number
  window_start?: string
  window_end?: string
  coverage_status?: string
  dry_spell_overlap: boolean | null
  overlapping_events: Array<{
    start_date: string
    end_date: string
    duration_days: number
    overlap_days: number
  }>
  [key: string]: unknown
}

export type CropStagesResponse = {
  crop: string
  sowing_date: string
  exposed_critical_stages: number
  covered_critical_stages: number
  total_critical_stages: number
  crop_day_convention: string
  observation_period: Record<string, unknown>
  critical_stages: CriticalStageOverlap[]
  [key: string]: unknown
}

export type RiskResponse = {
  location: { latitude: number; longitude: number }
  crop: string
  sowing_date: string
  acreage: number
  data_source: string
  data_type: string
  simulation_runs: number
  available_window_count: number
  historical_period_used: string
  risks: {
    dry_spell_probability: number
    heavy_rain_probability: number
    severe_drought_probability: number
  }
  financial_analysis: {
    normal_expected_revenue: number
    expected_yield_loss_percentage: number
    expected_financial_loss: number
    expected_revenue_after_loss: number
  }
  limitations: string[]
}

export type V1AlertItem = {
  severity: 'HIGH' | 'MODERATE' | 'LOW' | 'CRITICAL' | 'INFO' | string
  risk_type: string
  crop: string
  critical_crop_day: number
  historical_event: {
    start_date: string
    end_date: string
    duration_days: number
    overlap_days: number
  }
  message: string
  severity_basis: string
  data_type: string
  ai_explanation?: string | Record<string, unknown>
}

export type V1AlertsResponse = {
  crop: string
  sowing_date: string
  alert_count: number
  historical_event_count: number
  exposed_critical_stages: number
  covered_critical_stages: number
  total_critical_stages: number
  crop_day_convention: string
  observation_period: Record<string, unknown>
  critical_stages: CriticalStageOverlap[]
  alerts: V1AlertItem[]
}

export type V1RecommendationsResponse = {
  recommendations: Array<{
    risk: string
    priority: string
    action: string
    affected_crop_stages: number[]
    historical_events: Array<Record<string, unknown>>
    illustrative_planning_cost_inr: number | null
    cost_basis: string
    potential_benefit: string
    downside: string
    data_type: string
  }>
  [key: string]: unknown
}

export type AnalyzeResponse = {
  project: string
  analysis_type: string
  location: LocationResult
  weather_analysis: WeatherSummaryResponse
  dry_spell_analysis: DrySpellsResponse
  risk_alerts: V1AlertsResponse
  farming_recommendations: V1RecommendationsResponse
}

export type MlTarget = 'dry_spell_14d' | 'excess_rain_14d'

export type MlStatusResponse = {
  ml_runtime_available: boolean
  models: Record<
    string,
    {
      artifact_present: boolean
      version?: string
      selected_model_name?: string
      calibrated?: boolean
      [key: string]: unknown
    }
  >
  [key: string]: unknown
}

export type ShapDriver = {
  feature: string
  value?: number | null
  shap_value: number
  contribution?: number
  direction?: string
  [key: string]: unknown
}

export type MlPredictionResponse = {
  available: boolean
  reason?: string
  data_type?: string
  target?: MlTarget
  forecast_horizon_days?: number
  effective_as_of_date?: string
  staleness_days?: number
  input_data_source?: string
  location?: { latitude: number; longitude: number }
  model_version?: string
  selected_model_name?: string
  calibrated?: boolean
  calibration_method?: string
  raw_probability?: number
  probability?: number
  decision_threshold?: number
  predicted_event?: boolean
  risk_band?: string
  risk_bands_oof_quantile?: Record<string, unknown>
  explainer_method?: string
  shap_unit?: string
  shap_base_value?: number
  shap_prob_reconstruction_err?: number
  shap_top_drivers?: ShapDriver[]
  inference_ms?: number
  timing_breakdown_ms?: {
    feature_fetch_ms: number
    predict_ms: number
    explain_ms: number
  }
  disclaimer?: string
}

export type HybridRiskResponse = {
  project: string
  analysis_type: string
  location: { latitude: number; longitude: number }
  crop: string
  sowing_date: string
  acreage: number
  observed_historical: {
    weather_summary: WeatherSummaryResponse
    dry_spell_analysis: DrySpellsResponse
    crop_stage_overlap: CropStagesResponse
  }
  live_forecast: ForecastResponse | { data_type: 'LIVE_FORECAST_UNAVAILABLE'; reason: string }
  heuristic_simulation: RiskResponse
  ml_predictions: {
    dry_spell_14d: MlPredictionResponse
    excess_rain_14d: MlPredictionResponse
  }
  hybrid_synthesis: {
    data_type: string
    crop: string
    drought_sensitivity_assumption: number
    waterlogging_sensitivity_assumption: number
    dry_stress_index?: number
    waterlogging_stress_index?: number
    combined_weather_stress_index: number | null
    stress_band: string
    basis: string
  }
}

// ---------------------------------------------------------------------------
// V2 Auth, Geo & Farms (Milestone 1)
// ---------------------------------------------------------------------------

export type UserOut = {
  id: string
  email: string
  display_name: string
  preferred_lang: string
  is_active: boolean
  created_at: string
}

export type TokenResponse = {
  access_token: string
  token_type: 'bearer' | string
  expires_in: number
  user: UserOut
}

export type RegisterRequest = {
  email: string
  password: string
  display_name: string
  preferred_lang?: string
}

export type LoginRequest = {
  email: string
  password: string
}

export type VillageSummaryOut = {
  object_id: number
  lgd_code: string
  name: string
  mandal: string
  subdis_lgd: string
  district: string
  dist_lgd: string
  category: string
  lat: number
  lon: number
  nearest_grid_cell: { lat: number; lon: number; [key: string]: number }
  soil_status: string
}

export type VillageListResponse = {
  data_type: string
  total: number
  limit: number
  offset: number
  villages: VillageSummaryOut[]
  spatial_provenance: SpatialProvenance
}

export type VillageDetailResponse = {
  data_type: string
  object_id: number
  lgd_code: string
  name: string
  mandal: string
  subdis_lgd: string
  subdis_type: string
  district: string
  dist_lgd: string
  state_lgd: string
  category: string
  lat: number
  lon: number
  bbox: Record<string, number>
  area_sq_km: number | null
  nearest_grid_cell: Record<string, number>
  shared_polygon_count: number
  mandal_matches: Array<Record<string, unknown>>
  soil_available: boolean
  soil_status: string
  soil_profile: Record<string, unknown> | null
  spatial_provenance: SpatialProvenance
}

export type FarmCreateRequest = {
  name: string
  village_lgd_code: string
  village_object_id?: number | null
  latitude: number
  longitude: number
  acreage: number
  crop: string
  variety?: string | null
  sowing_date: string
  water_source: string
  soil_override?: Record<string, unknown> | null
}

export type FarmOut = {
  id: string
  name: string
  village_object_id: number
  village_lgd_code: string
  village_name: string
  mandal: string
  district: string
  latitude: number
  longitude: number
  acreage: number
  crop: string
  variety: string | null
  sowing_date: string
  water_source: string
  nearest_grid_key: string
  soil_override: Record<string, unknown> | null
  active: boolean
  created_at: string
  updated_at: string
  spatial_provenance: SpatialProvenance
}

export type FarmListResponse = {
  total: number
  farms: FarmOut[]
  spatial_provenance: SpatialProvenance
}

// ---------------------------------------------------------------------------
// V2 Milestones 2–6 request/response contracts
// ---------------------------------------------------------------------------

export type ReassessRequest = {
  candidate_sowing_dates?: string[] | null
  as_of_date?: string | null
  include_live_forecast?: boolean
  include_ml_signals?: boolean
  dry_run?: boolean
  reason?: string | null
}

export type OptimizeRequest = {
  candidate_sowing_dates?: string[] | null
  as_of_date?: string | null
  include_live_forecast?: boolean
  include_ml_signals?: boolean
  weight_preset?: string
}

export type TaskStatus = 'pending' | 'due' | 'completed' | 'skipped'

export type TaskStatusUpdateRequest = {
  status: TaskStatus
  note?: string | null
}

export type PlanHistoryResponse = {
  farm_id: string
  total: number
  limit: number
  offset: number
  versions: Array<Record<string, unknown>>
  spatial_provenance: SpatialProvenance
}

export type ScenarioPreset =
  | 'normal_monsoon'
  | 'delayed_monsoon'
  | 'dry_spell_stress'
  | 'excess_rainfall_stress'
  | 'custom'

export type CustomPerturbation = {
  rainfall_scale_pct?: number
  onset_delay_days?: number
  heat_delta_c?: number
  dry_spell_injection_days?: number
  dry_spell_target_das?: number | null
  heavy_rain_spike_mm?: number
  heavy_rain_spike_days?: number
  heavy_rain_target_das?: number | null
}

export type SimulateScenarioRequest = {
  scenario_preset: ScenarioPreset
  custom_perturbation?: CustomPerturbation | null
  analog_years?: number[] | null
  candidate_sowing_dates?: string[] | null
  compare_varieties?: boolean
  irrigation_strategies?: Array<'rainfed_only' | 'life_saving_1' | 'critical_stage_2' | 'full_backup_4'> | null
  weight_preset?: 'balanced' | 'drought_focused' | 'waterlog_focused' | 'heat_focused'
  seed?: number
  dry_run?: boolean
}

export type CostBenefitRequest = {
  acreage?: number | null
  inputs_inr_per_acre: {
    seed: number
    fertilizer: number
    pesticide: number
    labor: number
    land_prep: number
    other?: number
  }
  irrigation_cost_per_event_inr: number
  planned_irrigation_events: number
  price_per_quintal_inr: number
  price_source: 'user_entered' | 'msp_user_entered' | 'mandi_reference_user_entered'
  yield_range_qtl_per_acre: { low: number; base: number; high: number }
  mitigation_actions_inr?: Array<{ name: string; extra_cost_per_acre: number }> | null
  dry_run?: boolean
}

export type V2AlertItem = {
  alert_id: string
  farm_id: string
  hazard_type: string
  severity: 'INFO' | 'MODERATE' | 'HIGH' | 'CRITICAL' | string
  status: 'active' | 'acknowledged' | 'dismissed' | 'resolved' | string
  title: string
  what_changed: string
  why_triggered: string
  data_source: string
  recommended_action: string
  uncertainty_note: string
  escalated_from_alert_id: string | null
  assessed_at_utc: string
  created_at_utc: string
  acked_at_utc: string | null
  resolved_at_utc: string | null
  spatial_provenance: SpatialProvenance
  effective_window?: string
  snapshot_id?: string
  evidence?: Record<string, unknown>
}

export type V2AlertListResponse = {
  total: number
  limit: number
  offset: number
  alerts: V2AlertItem[]
}

export type NotificationPreferences = {
  user_id: string
  enabled_hazards: string[]
  min_severity: 'INFO' | 'MODERATE' | 'HIGH' | 'CRITICAL'
  allow_mute_critical: boolean
  quiet_hours_start_ist: string | null
  quiet_hours_end_ist: string | null
}

export type PreferencesUpdateRequest = Omit<NotificationPreferences, 'user_id'>

export type V2NotificationItem = {
  notification_id: string
  alert_id: string
  farm_id: string
  hazard_type: string
  severity: string
  title: string
  body: string
  recommended_action?: string
  is_read: boolean
  read_at_utc: string | null
  critical_override_applied?: boolean
  created_at_utc: string
}

export type V2NotificationListResponse = {
  total: number
  unread_count?: number
  limit: number
  offset: number
  notifications: V2NotificationItem[]
}

export type VapidPublicKeyResponse = {
  public_key: string
  enabled: boolean
}

export type PushSubscriptionCreateRequest = {
  endpoint: string
  keys: { p256dh: string; auth: string }
  user_agent?: string | null
}

export type PushSubscriptionOut = {
  subscription_id: string
  endpoint_host: string
  key_version: string
  user_agent: string | null
  active: boolean
  deactivated_reason: string | null
  failure_count: number
  last_success_at_utc: string | null
  created_at_utc: string
  updated_at_utc: string
}

export type WaterCoverageResponse = {
  data_type: string
  covered_districts: string[]
  covered_districts_count: number
  total_telangana_districts: number
  uncovered_districts_count: number
  stations_count: number
  groundwater_available: boolean
  groundwater_source_rows: number
  reservoir_capacity_available: boolean
  canal_schedule_available: boolean
  allocation_available: boolean
  is_live_telemetry: boolean
  snapshot_date_range: { first_ts_utc: string | null; last_ts_utc: string | null }
  limitations: string[]
  spatial_provenance: SpatialProvenance
}

export type WaterStationOut = {
  station_code: string
  station_name: string
  station_role: string
  source_reservoir_flag: string
  source_reservoir_flag_note: string
  district: string
  state: string
  lat: number
  lon: number
  agency_name: string
  project_name: string
  telemetric: string
  first_observation_utc: string
  last_observation_utc: string
  unique_timestamps: number
  total_source_rows: number
  active_sensor_count: number
  constant_zero_sensor_count: number
  is_live_telemetry: boolean
  source_file: string
}

export type FarmWaterContextResponse = {
  data_type: string
  farm_id: string
  farm_district: string
  declared_water_source: string
  district_station_coverage_available: boolean
  nearby_station_available: boolean
  within_coverage_radius: boolean
  proximity_radius_km?: number
  nearest_station: WaterStationOut | null
  co_located_stations: WaterStationOut[]
  distance_km: number | null
  distance_limitation_note?: string
  groundwater_available: boolean
  reservoir_capacity_available: boolean
  canal_schedule_available?: boolean
  allocation_available: boolean
  is_live_telemetry: boolean
  snapshot_trends: Array<Record<string, unknown>>
  advisories: string[]
  limitations: string[]
  spatial_provenance: SpatialProvenance
}
