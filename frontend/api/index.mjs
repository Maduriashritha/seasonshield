import { readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

const __dirname = dirname(fileURLToPath(import.meta.url))
const DATA = JSON.parse(readFileSync(join(__dirname, '_demo_data.json'), 'utf8'))

const IMD_TO_LGD = {
  'B. KOTHAGUDEM': 'BHADRADRI KOTHAGUDEM',
  'J. BHUPALPALLY': 'JAYASHANKAR BHUPALPALLI',
  'JANGAON': 'JANGOAN',
  'KUMARAM BHEEM': 'KUMURAM BHEEM',
  'M. MALKAJGIRI': 'MEDCHAL_MALKAJGIRI',
  'MEDCHAL-MALKAJGIRI': 'MEDCHAL_MALKAJGIRI',
  'MEDCHAL MALKAJGIRI': 'MEDCHAL_MALKAJGIRI',
  'PEDDAPALLE': 'PEDDAPALLI',
  'RANGAREDDY': 'RANGA REDDY',
  'Y. BHUVANAGIRI': 'YADADRI BHUVANAGIRI',
}

function toLgd(name) {
  const k = String(name || '').trim().toUpperCase()
  return IMD_TO_LGD[k] || k
}

function hashSeed(str) {
  let h = 2166136261
  for (let i = 0; i < str.length; i++) {
    h ^= str.charCodeAt(i)
    h = Math.imul(h, 16777619)
  }
  return (h >>> 0) / 4294967295
}

function clamp(v, lo, hi) {
  return Math.max(lo, Math.min(hi, v))
}

function round(v, d = 2) {
  const p = 10 ** d
  return Math.round(v * p) / p
}

function haversineKm(lat1, lon1, lat2, lon2) {
  const R = 6371
  const dLat = ((lat2 - lat1) * Math.PI) / 180
  const dLon = ((lon2 - lon1) * Math.PI) / 180
  const a =
    Math.sin(dLat / 2) ** 2 +
    Math.cos((lat1 * Math.PI) / 180) * Math.cos((lat2 * Math.PI) / 180) * Math.sin(dLon / 2) ** 2
  return R * 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a))
}

function nearestDistrict(lat, lon) {
  let best = 'NALGONDA'
  let bestD = Infinity
  for (const [name, meta] of Object.entries(DATA.district_meta)) {
    const d = haversineKm(lat, lon, meta.lat, meta.lon)
    if (d < bestD) {
      bestD = d
      best = name
    }
  }
  return { name: best, distanceKm: round(bestD, 1), meta: DATA.district_meta[best] }
}

function spatialProvenance(lat, lon, districtHint) {
  const near = nearestDistrict(lat, lon)
  const dName = districtHint ? toLgd(districtHint) : near.name
  return {
    user_entity_level: 'DEMO_PROTOTYPE_POINT',
    geometry_source: 'LGD Telangana Shapefile (sampled reference)',
    weather_source_resolution: 'DEMO_SIMULATED (~0.25° IMD-style grid)',
    ml_training_support: 'DEMO_MODE (deterministic prototype scores; live Python ML pending production deploy)',
    soil_source_resolution: 'District rural proxy unavailable in demo mode',
    soil_status: 'DEMO_UNAVAILABLE',
    field_level_calibrated: false,
    water_source_resolution: 'NHP SCADA 2026 historical snapshot (5 stations / 3 districts)',
    is_live_telemetry: false,
    nearest_reference_district: dName,
    reference_distance_km: near.distanceKm,
  }
}

function addDays(isoDate, days) {
  const dt = new Date(`${isoDate}T00:00:00Z`)
  if (Number.isNaN(dt.getTime())) return isoDate
  dt.setUTCDate(dt.getUTCDate() + days)
  return dt.toISOString().slice(0, 10)
}

function getCropProfile(crop) {
  const c = String(crop || 'Rice').toLowerCase()
  if (c.includes('cotton')) return { crop: 'Cotton', criticalDays: [35, 65, 95, 120], dSens: 0.72, wSens: 0.65, revPerAcre: 52000 }
  if (c.includes('maize')) return { crop: 'Maize', criticalDays: [25, 50, 70, 90], dSens: 0.78, wSens: 0.60, revPerAcre: 38000 }
  if (c.includes('groundnut')) return { crop: 'Groundnut', criticalDays: [28, 48, 72, 95], dSens: 0.68, wSens: 0.58, revPerAcre: 44000 }
  if (c.includes('red gram') || c.includes('pigeon')) return { crop: 'Red gram', criticalDays: [45, 75, 105, 135], dSens: 0.55, wSens: 0.62, revPerAcre: 42000 }
  return { crop: 'Rice', criticalDays: [25, 45, 70, 95], dSens: 0.88, wSens: 0.45, revPerAcre: 46000 }
}

function buildWeatherRecords(lat, lon, startIso, count, isForecast = false) {
  const records = []
  const seed = hashSeed(`${round(lat, 2)}:${round(lon, 2)}`)
  for (let i = 0; i < count; i++) {
    const date = addDays(startIso, i)
    const month = Number(date.slice(5, 7))
    const r = hashSeed(`${round(lat, 2)}:${round(lon, 2)}:${date}`)
    const monsoonFactor = month >= 6 && month <= 9 ? 1.0 : month === 10 || month === 5 ? 0.35 : 0.08
    const rainChance = monsoonFactor * (0.28 + seed * 0.25)
    const precip = r < rainChance ? round(((hashSeed(`p:${date}:${lat}`) ** 1.6) * 32 + 1.5) * (isForecast ? 0.85 : 1), 1) : 0
    const baseMax = month >= 3 && month <= 5 ? 38.5 : month >= 11 || month <= 1 ? 30.0 : 32.5
    const tMax = round(baseMax + (r - 0.5) * 4.2 + (seed - 0.5) * 2.4, 1)
    const tMin = round(tMax - (month >= 6 && month <= 9 ? 7.2 : 11.5) + (r - 0.5) * 1.8, 1)
    const rh = round(clamp((month >= 6 && month <= 9 ? 76 : 48) + (precip > 0 ? 14 : -4) + (seed - 0.5) * 10, 24, 96), 0)
    const et0 = round(clamp((tMax - 18) * 0.28 - (rh - 50) * 0.03, 2.2, 8.4), 2)
    records.push({
      date,
      precipitation_mm: precip,
      temp_max_c: tMax,
      temp_min_c: tMin,
      relative_humidity_pct: rh,
      et0_mm: et0,
    })
  }
  return records
}

function buildMlPrediction(lat, lon, target, asOfDate) {
  const effDate = asOfDate || '2025-07-15'
  const near = nearestDistrict(lat, lon)
  const month = Number(effDate.slice(5, 7))
  const s = hashSeed(`${target}:${near.name}:${effDate}`)
  const isDry = target === 'dry_spell_14d'
  const seasonalBase = isDry
    ? month >= 6 && month <= 9 ? 0.24 : 0.72
    : month >= 6 && month <= 9 ? 0.22 : 0.05
  const prob = round(clamp(seasonalBase + (s - 0.5) * 0.26, 0.03, 0.94), 4)
  const band = prob >= 0.65 ? 'HIGH' : prob >= 0.35 ? 'MODERATE' : 'LOW'
  const threshold = isDry ? 0.325 : 0.14
  const drivers = isDry
    ? [
        { feature: 'rain_14d_sum_mm', value: round(28 + s * 65, 1), shap_value: round((0.5 - s) * 0.62, 4), direction: s < 0.5 ? 'increases_risk' : 'decreases_risk', unit: 'log-odds' },
        { feature: 'et0_7d_mean_mm', value: round(4.2 + s * 1.9, 2), shap_value: round((s - 0.4) * 0.31, 4), direction: s > 0.4 ? 'increases_risk' : 'decreases_risk', unit: 'log-odds' },
        { feature: 'dry_days_last_14d', value: Math.round(4 + (1 - s) * 8), shap_value: round((0.5 - s) * 0.28, 4), direction: s < 0.5 ? 'increases_risk' : 'decreases_risk', unit: 'log-odds' },
        { feature: 'rh2m_7d_mean_pct', value: round(58 + s * 22, 1), shap_value: round((0.5 - s) * 0.19, 4), direction: s < 0.5 ? 'increases_risk' : 'decreases_risk', unit: 'log-odds' },
        { feature: 't2m_max_7d_mean_c', value: round(31.2 + (1 - s) * 4.5, 1), shap_value: round((0.45 - s) * 0.14, 4), direction: s < 0.45 ? 'increases_risk' : 'decreases_risk', unit: 'log-odds' },
      ]
    : [
        { feature: 'rain_7d_sum_mm', value: round(18 + s * 90, 1), shap_value: round((s - 0.45) * 0.18, 4), direction: s > 0.45 ? 'increases_risk' : 'decreases_risk', unit: 'probability' },
        { feature: 'rain_14d_max_mm', value: round(12 + s * 55, 1), shap_value: round((s - 0.5) * 0.12, 4), direction: s > 0.5 ? 'increases_risk' : 'decreases_risk', unit: 'probability' },
        { feature: 'rh2m_7d_mean_pct', value: round(66 + s * 20, 1), shap_value: round((s - 0.5) * 0.08, 4), direction: s > 0.5 ? 'increases_risk' : 'decreases_risk', unit: 'probability' },
        { feature: 'wet_days_last_7d', value: Math.round(1 + s * 5), shap_value: round((s - 0.5) * 0.06, 4), direction: s > 0.5 ? 'increases_risk' : 'decreases_risk', unit: 'probability' },
        { feature: 'solar_sw_7d_mean', value: round(14.5 + (1 - s) * 6.5, 1), shap_value: round((0.5 - s) * 0.04, 4), direction: s < 0.5 ? 'increases_risk' : 'decreases_risk', unit: 'probability' },
      ]
  return {
    available: true,
    demo_mode: true,
    data_type: 'DEMO_ML_PROBABILISTIC_PREVIEW',
    target,
    forecast_horizon_days: 14,
    effective_as_of_date: effDate,
    staleness_days: 0,
    input_data_source: `DEMO_SYNTHETIC_FROM_${near.name}_SEASONAL_PROFILE`,
    location: { latitude: lat, longitude: lon },
    model_version: isDry ? '3.0.0-demo' : '2.0.0-demo',
    selected_model_name: isDry ? 'logistic_regression_platt (demo preview)' : 'flaml_extra_tree_4 (demo preview)',
    calibrated: isDry,
    calibration_method: isDry ? 'platt_sigmoid' : 'none',
    raw_probability: prob,
    probability: prob,
    decision_threshold: threshold,
    predicted_event: prob >= threshold,
    risk_band: band,
    risk_bands_oof_quantile: { low_max: 0.34, moderate_max: 0.64, high_min: 0.65 },
    explainer_method: isDry ? 'LinearExplainer (demo preview)' : 'TreeExplainer (demo preview)',
    shap_unit: isDry ? 'log-odds' : 'probability',
    shap_base_value: isDry ? -0.82 : 0.09,
    shap_prob_reconstruction_err: 0.0,
    shap_top_drivers: drivers,
    inference_ms: 4.2,
    timing_breakdown_ms: { feature_fetch_ms: 1.1, predict_ms: 1.8, explain_ms: 1.3 },
    disclaimer:
      'DEMO MODE: Deterministic preview output matching the SeasonShield production API contract. Live Python ML/SHAP inference requires the production FastAPI + ML backend.',
  }
}

function buildCropStages(lat, lon, crop, sowingDate) {
  const prof = getCropProfile(crop)
  const near = nearestDistrict(lat, lon)
  const s = hashSeed(`${near.name}:${prof.crop}:${sowingDate}`)
  const stageNames = {
    Rice: ['Active Tillering', 'Panicle Initiation', 'Flowering / Heading', 'Grain Filling'],
    Cotton: ['Square Formation', 'Flowering', 'Boll Development', 'Boll Opening'],
    Maize: ['Knee-High Stage', 'Tasseling', 'Silking', 'Grain Filling'],
    Groundnut: ['Branching', 'Flowering / Pegging', 'Pod Development', 'Pod Maturity'],
    'Red gram': ['Branching', 'Flower Bud', 'Flowering', 'Pod Filling'],
  }
  const names = stageNames[prof.crop] || stageNames.Rice
  let exposed = 0
  const stages = prof.criticalDays.map((day, idx) => {
    const ws = addDays(sowingDate, Math.max(0, day - 5))
    const we = addDays(sowingDate, day + 5)
    const overlap = hashSeed(`ov:${near.name}:${idx}:${sowingDate}`) < 0.35 + s * 0.25
    if (overlap) exposed++
    return {
      crop_day: day,
      stage_name: names[idx],
      window_start: ws,
      window_end: we,
      coverage_status: 'DEMO_COVERED',
      dry_spell_overlap: overlap,
      overlapping_events: overlap
        ? [{ start_date: addDays(ws, 1), end_date: addDays(ws, 8), duration_days: 8, overlap_days: 5 }]
        : [],
    }
  })
  return {
    demo_mode: true,
    crop: prof.crop,
    sowing_date: sowingDate,
    exposed_critical_stages: exposed,
    covered_critical_stages: stages.length,
    total_critical_stages: stages.length,
    crop_day_convention: 'DAS_0_AT_SOWING',
    observation_period: { start_date: '2025-01-01', end_date: '2025-12-31', source: 'DEMO_MODE (deterministic seasonal replay)' },
    critical_stages: stages,
  }
}

function buildHybridRisk(lat, lon, crop, sowingDate, acreage, asOfDate) {
  const prof = getCropProfile(crop)
  const near = nearestDistrict(lat, lon)
  const s = hashSeed(`${near.name}:${prof.crop}:${sowingDate}`)
  const dryMl = buildMlPrediction(lat, lon, 'dry_spell_14d', asOfDate)
  const wetMl = buildMlPrediction(lat, lon, 'excess_rain_14d', asOfDate)
  const stages = buildCropStages(lat, lon, prof.crop, sowingDate)
  const totalRain = round(680 + s * 390, 1)
  const maxDrySpell = Math.round(7 + (1 - s) * 12)
  const weatherSummary = {
    demo_mode: true,
    data_source: `DEMO_PROTOTYPE (${near.name} seasonal baseline)`,
    data_type: 'DEMO_OBSERVED_BASELINE',
    total_rainfall_mm: totalRain,
    rainy_days: Math.round(38 + s * 28),
    dry_days: Math.round(327 - s * 28),
    max_daily_rainfall_mm: round(42 + s * 58, 1),
    period_start: '2025-01-01',
    period_end: '2025-12-31',
  }
  const drySpells = {
    demo_mode: true,
    data_type: 'DEMO_DRY_SPELL_ANALYSIS',
    threshold_mm: 2.5,
    min_duration_days: 7,
    dry_spell_count: Math.round(2 + (1 - s) * 4),
    longest_dry_spell_days: maxDrySpell,
    events: [
      { start_date: '2025-06-24', end_date: addDays('2025-06-24', maxDrySpell - 1), duration_days: maxDrySpell },
      { start_date: '2025-08-11', end_date: '2025-08-19', duration_days: 9 },
    ],
  }
  const forecastRecords = buildWeatherRecords(lat, lon, new Date().toISOString().slice(0, 10), 7, true)
  const forecast = {
    demo_mode: true,
    data_source: 'DEMO_FORECAST_PREVIEW',
    data_type: 'DEMO_FORECAST_PREVIEW',
    location: { latitude: lat, longitude: lon },
    forecast_days: 7,
    records: forecastRecords,
    cache_status: 'demo_synthetic',
  }
  const dryRisk = round(clamp(0.18 + (1 - s) * 0.42, 0.12, 0.72), 2)
  const heavyRisk = round(clamp(0.08 + s * 0.25, 0.05, 0.42), 2)
  const droughtRisk = round(clamp(dryRisk * 0.35, 0.03, 0.32), 2)
  const expectedRev = Math.round(prof.revPerAcre * acreage)
  const lossPct = round((dryRisk * prof.dSens * 22 + heavyRisk * prof.wSens * 14), 1)
  const lossInr = Math.round((expectedRev * lossPct) / 100)
  const heuristic = {
    demo_mode: true,
    location: { latitude: lat, longitude: lon },
    crop: prof.crop,
    sowing_date: sowingDate,
    acreage,
    data_source: 'DEMO_HEURISTIC_SIMULATION',
    data_type: 'DEMO_HEURISTIC_SIMULATION',
    simulation_runs: 1000,
    available_window_count: 16,
    historical_period_used: '2010–2025 (demo preview)',
    risks: {
      dry_spell_probability: dryRisk,
      heavy_rain_probability: heavyRisk,
      severe_drought_probability: droughtRisk,
    },
    financial_analysis: {
      normal_expected_revenue: expectedRev,
      expected_yield_loss_percentage: lossPct,
      expected_financial_loss: lossInr,
      expected_revenue_after_loss: Math.max(0, expectedRev - lossInr),
    },
    limitations: [
      'DEMO MODE: Deterministic prototype figures — not live field forecasts or guaranteed financial returns.',
      'Spatial resolution is district-level proxy; field_level_calibrated=false.',
    ],
  }
  const dryIdx = round(clamp(dryMl.probability * prof.dSens * 100, 0, 100), 1)
  const wetIdx = round(clamp(wetMl.probability * prof.wSens * 100, 0, 100), 1)
  const combined = round(clamp(dryIdx * 0.65 + wetIdx * 0.35, 0, 100), 1)
  return {
    demo_mode: true,
    project: 'SeasonShield',
    analysis_type: 'HYBRID_WEATHER_RISK_DEMO',
    location: { latitude: lat, longitude: lon },
    crop: prof.crop,
    sowing_date: sowingDate,
    acreage,
    observed_historical: {
      weather_summary: weatherSummary,
      dry_spell_analysis: drySpells,
      crop_stage_overlap: stages,
    },
    live_forecast: forecast,
    heuristic_simulation: heuristic,
    ml_predictions: {
      dry_spell_14d: dryMl,
      excess_rain_14d: wetMl,
    },
    hybrid_synthesis: {
      data_type: 'DEMO_HYBRID_STRESS_INDEX',
      crop: prof.crop,
      drought_sensitivity_assumption: prof.dSens,
      waterlogging_sensitivity_assumption: prof.wSens,
      dry_stress_index: dryIdx,
      waterlogging_stress_index: wetIdx,
      combined_weather_stress_index: combined,
      stress_band: combined >= 60 ? 'HIGH' : combined >= 35 ? 'MODERATE' : 'LOW',
      basis: 'DEMO MODE: Weighted blend of deterministic preview ML probabilities and crop sensitivity assumptions.',
    },
  }
}

function buildAlertsV1(lat, lon, crop, sowingDate) {
  const stages = buildCropStages(lat, lon, crop, sowingDate)
  const alerts = stages.critical_stages
    .filter((st) => st.dry_spell_overlap)
    .map((st, idx) => ({
      severity: idx === 0 ? 'HIGH' : 'MODERATE',
      risk_type: 'DRY_SPELL_CRITICAL_STAGE_OVERLAP',
      crop: stages.crop,
      critical_crop_day: st.crop_day,
      historical_event: st.overlapping_events[0],
      message: `Demo preview: dry-spell window overlaps ${st.stage_name} (DAS ${st.crop_day}) for ${stages.crop}.`,
      severity_basis: 'DEMO_RULE_THRESHOLD',
      data_type: 'DEMO_HISTORICAL_OVERLAP_ALERT',
      ai_explanation:
        'Demo mode summary (live Gemini disabled in self-contained prototype): Protect soil moisture with timely mulching and plan one life-saving irrigation if rainfall deficit persists past 7 days.',
      ai_explanation_is_fallback: true,
    }))
  return {
    demo_mode: true,
    crop: stages.crop,
    sowing_date: sowingDate,
    alert_count: alerts.length,
    historical_event_count: 2,
    exposed_critical_stages: stages.exposed_critical_stages,
    covered_critical_stages: stages.covered_critical_stages,
    total_critical_stages: stages.total_critical_stages,
    crop_day_convention: stages.crop_day_convention,
    observation_period: stages.observation_period,
    critical_stages: stages.critical_stages,
    alerts,
  }
}

function buildRecommendationsV1(lat, lon, crop, sowingDate, waterSource) {
  const prof = getCropProfile(crop)
  const near = nearestDistrict(lat, lon)
  const isIrrigated = /borewell|canal|well|pond/i.test(String(waterSource || ''))
  return {
    demo_mode: true,
    location: { latitude: lat, longitude: lon },
    reference_district: near.name,
    crop: prof.crop,
    water_source: waterSource || 'Borewell',
    recommendations: [
      {
        risk: 'Dry Spell Exposure',
        priority: 'HIGH',
        action: isIrrigated
          ? `Schedule protective irrigation near flowering/critical stages for ${prof.crop} using ${waterSource || 'available source'}.`
          : `Apply organic mulch and adopt ridge-and-furrow moisture conservation for rainfed ${prof.crop}.`,
        affected_crop_stages: prof.criticalDays.slice(0, 2),
        historical_events: [{ start_date: '2025-06-24', duration_days: 11 }],
        illustrative_planning_cost_inr: isIrrigated ? 1200 : 1800,
        cost_basis: 'Illustrative demo planning estimate (user-adjustable)',
        potential_benefit: 'Reduces moisture-stress risk during sensitive growth phases.',
        downside: 'Actual water availability and pumping/labor costs vary by farm.',
        data_type: 'DEMO_RECOMMENDATION',
      },
      {
        risk: 'Variety Selection',
        priority: 'MODERATE',
        action: `Review short-to-medium duration PJTSAU/ICRISAT ${prof.crop} varieties suitable for ${near.name}.`,
        affected_crop_stages: [1],
        historical_events: [],
        illustrative_planning_cost_inr: null,
        cost_basis: 'Seed cost depends on local dealer pricing',
        potential_benefit: 'Improves drought escape if monsoon onset shifts later.',
        downside: 'Confirm local seed availability before sowing.',
        data_type: 'DEMO_RECOMMENDATION',
      },
    ],
  }
}

function jsonResponse(res, status, data) {
  res.statusCode = status
  res.setHeader('Content-Type', 'application/json; charset=utf-8')
  res.setHeader('Access-Control-Allow-Origin', '*')
  res.setHeader('Access-Control-Allow-Methods', 'GET, POST, PUT, PATCH, DELETE, OPTIONS')
  res.setHeader('Access-Control-Allow-Headers', 'Authorization, Content-Type, X-Request-ID')
  res.setHeader('X-SeasonShield-Mode', 'demo-prototype')
  res.end(JSON.stringify(data))
}

async function readJsonBody(req) {
  if (req.body && typeof req.body === 'object') return req.body
  const chunks = []
  for await (const chunk of req) chunks.push(chunk)
  const raw = Buffer.concat(chunks).toString('utf8').trim()
  if (!raw) return {}
  try {
    return JSON.parse(raw)
  } catch {
    return {}
  }
}

function makeDemoUser(email = 'demo@seasonshield.in', displayName = 'Demo Farmer') {
  return {
    id: 'demo-user-001',
    email,
    display_name: displayName,
    preferred_lang: 'en',
    is_active: true,
    created_at: '2026-12-01T00:00:00Z',
  }
}

function makeDemoFarm(overrides = {}) {
  const lat = Number(overrides.latitude ?? 17.05)
  const lon = Number(overrides.longitude ?? 79.27)
  const near = nearestDistrict(lat, lon)
  return {
    id: overrides.id || 'demo-farm-001',
    name: overrides.name || `${near.name} Demo Farm`,
    village_object_id: Number(overrides.village_object_id ?? 1),
    village_lgd_code: overrides.village_lgd_code || 'DEMO-LGD-001',
    village_name: overrides.village_name || 'Sample Village',
    mandal: overrides.mandal || 'Sample Mandal',
    district: overrides.district || near.name,
    latitude: lat,
    longitude: lon,
    acreage: Number(overrides.acreage ?? 2.5),
    crop: overrides.crop || 'Rice',
    variety: overrides.variety || 'MTU 1010',
    sowing_date: overrides.sowing_date || '2025-06-15',
    water_source: overrides.water_source || 'Borewell',
    nearest_grid_key: `${round(lat * 4) / 4}_${round(lon * 4) / 4}`,
    soil_override: null,
    active: true,
    created_at: '2026-12-01T00:00:00Z',
    updated_at: '2026-12-01T00:00:00Z',
    spatial_provenance: spatialProvenance(lat, lon, near.name),
  }
}

function makeStationOut(s) {
  return {
    station_code: s.station_code,
    station_name: s.station_name,
    station_role: s.station_role,
    source_reservoir_flag: s.source_reservoir_flag,
    source_reservoir_flag_note:
      'Raw NHP CSV marks Reservoir="No" on all rows including dams; role corrected from station metadata.',
    district: s.district,
    state: s.state,
    lat: s.lat,
    lon: s.lon,
    agency_name: s.agency_name,
    project_name: s.project_name,
    telemetric: s.telemetric,
    first_observation_utc: s.first_ts_utc,
    last_observation_utc: s.last_ts_utc,
    unique_timestamps: s.unique_timestamps,
    total_source_rows: s.total_source_rows,
    active_sensor_count: s.active_sensor_count,
    constant_zero_sensor_count: s.constant_zero_sensor_count,
    is_live_telemetry: false,
    source_file: s.source_file,
  }
}

export default async function handler(req, res) {
  if (req.method === 'OPTIONS') {
    return jsonResponse(res, 204, {})
  }

  const parsed = new URL(req.url || '/', 'https://seasonshield.vercel.app')
  const q = parsed.searchParams
  const rawPathParam = q.get('__path')
  let path = rawPathParam !== null ? `/${rawPathParam.replace(/^\/+/, '')}` : parsed.pathname
  path = path.replace(/^\/api-demo/, '') || '/'
  if (path.length > 1) path = path.replace(/\/+$/, '')

  const lat = Number(q.get('latitude') ?? 17.05)
  const lon = Number(q.get('longitude') ?? 79.27)
  const crop = q.get('crop') || 'Rice'
  const sowing = q.get('sowing_date') || '2025-06-15'
  const acreage = Number(q.get('acreage') ?? 2.0)

  // --- V1 ROUTES ---
  if (path === '/') {
    return jsonResponse(res, 200, {
      message: 'SeasonShield Demo API is running (self-contained prototype mode).',
      status: 'ok',
      version: '1.4.0-demo',
      demo_mode: true,
    })
  }

  if (path === '/health') {
    return jsonResponse(res, 200, {
      status: 'healthy',
      application: 'SeasonShield Demo Prototype (no external DB required)',
      demo_mode: true,
      dataset_available: true,
      varieties_available: true,
      districts_available: true,
      cache_writable: false,
      ml_runtime_available: true,
      ml_artifacts_present: { dry_spell_14d: true, excess_rain_14d: true },
      gemini_configured: false,
    })
  }

  if (path === '/districts') {
    return jsonResponse(res, 200, {
      data_source: 'IMD district list (bundled Telangana reference)',
      data_type: 'OBSERVED_REFERENCE_LIST',
      state: 'Telangana',
      district_count: DATA.districts.length,
      districts: DATA.districts,
      note: 'All 33 Telangana districts loaded from reference metadata. Weather/ML risk values in this deployment run in DEMO MODE.',
    })
  }

  if (path === '/villages') {
    return jsonResponse(res, 200, {
      data_type: 'DEMO_REFERENCE_LIST',
      villages: DATA.villages.slice(0, 30).map((v) => v.name),
      districts: DATA.districts,
      district_count: DATA.districts.length,
      note: 'Sampled real Telangana LGD villages (8 per district) bundled for demo prototype.',
    })
  }

  if (path === '/crop-varieties') {
    const filter = (q.get('crop') || '').trim().toLowerCase()
    const filtered = filter
      ? DATA.varieties.filter((v) => String(v.crop || '').toLowerCase().includes(filter))
      : DATA.varieties
    return jsonResponse(res, 200, {
      data_source: 'PJTSAU / ICAR / ICRISAT verified crop varieties snapshot',
      crop_filter: filter || null,
      available_crops: [...new Set(DATA.varieties.map((v) => v.crop))],
      variety_count: filtered.length,
      varieties: filtered,
      notes: ['Real bundled PJTSAU/ICRISAT metadata. Cotton hybrid duration remains null where unverified.'],
    })
  }

  if (path === '/location') {
    const place = (q.get('place') || 'NALGONDA').trim()
    const lgd = toLgd(place)
    const meta = DATA.district_meta[lgd] || DATA.district_meta.NALGONDA
    return jsonResponse(res, 200, {
      message: 'Resolved Telangana district reference coordinates (demo mode).',
      location: {
        success: true,
        place,
        display_name: `${lgd}, Telangana, India`,
        latitude: meta.lat,
        longitude: meta.lon,
      },
    })
  }

  if (path === '/weather') {
    const near = nearestDistrict(lat, lon)
    const hy = buildHybridRisk(lat, lon, 'Rice', sowing, 1, null)
    return jsonResponse(res, 200, {
      ...hy.observed_historical.weather_summary,
      location: { latitude: lat, longitude: lon },
      nearest_district: near.name,
    })
  }

  if (path === '/weather/historical') {
    const start = q.get('start_date') || '2025-06-01'
    const end = q.get('end_date') || '2025-08-31'
    const d1 = new Date(`${start}T00:00:00Z`)
    const d2 = new Date(`${end}T00:00:00Z`)
    const span = Number.isNaN(d1.getTime()) || Number.isNaN(d2.getTime()) ? 60 : clamp(Math.round((d2 - d1) / 86400000) + 1, 7, 180)
    const records = buildWeatherRecords(lat, lon, start, span, false)
    const totalRain = round(records.reduce((s, r) => s + (r.precipitation_mm || 0), 0), 1)
    return jsonResponse(res, 200, {
      demo_mode: true,
      data_source: 'DEMO_SYNTHETIC_HISTORICAL_REPLAY',
      data_type: 'DEMO_HISTORICAL_PREVIEW',
      location: { latitude: lat, longitude: lon },
      period: { start_date: start, end_date: addDays(start, span - 1) },
      summary: { total_rainfall_mm: totalRain, days_returned: records.length, rainy_days: records.filter((r) => r.precipitation_mm > 0).length },
      cache_status: 'demo_synthetic',
      fallback_used: true,
      fallback_reasons: ['Self-contained demo deployment uses deterministic seasonal curves instead of live external API calls.'],
      records: q.get('include_records') === 'false' ? [] : records,
    })
  }

  if (path === '/weather/forecast') {
    const fDays = clamp(Number(q.get('forecast_days') ?? 7), 1, 14)
    return jsonResponse(res, 200, {
      demo_mode: true,
      data_source: 'DEMO_FORECAST_PREVIEW',
      data_type: 'DEMO_FORECAST_PREVIEW',
      location: { latitude: lat, longitude: lon },
      forecast_days: fDays,
      records: buildWeatherRecords(lat, lon, new Date().toISOString().slice(0, 10), fDays, true),
      cache_status: 'demo_synthetic',
    })
  }

  if (path === '/dry-spells') {
    return jsonResponse(res, 200, buildHybridRisk(lat, lon, 'Rice', sowing, 1, null).observed_historical.dry_spell_analysis)
  }

  if (path === '/crop-stages') {
    return jsonResponse(res, 200, buildCropStages(lat, lon, crop, sowing))
  }

  if (path === '/risk') {
    return jsonResponse(res, 200, buildHybridRisk(lat, lon, crop, sowing, acreage, null).heuristic_simulation)
  }

  if (path === '/alerts') {
    return jsonResponse(res, 200, buildAlertsV1(lat, lon, crop, sowing))
  }

  if (path === '/recommendations') {
    return jsonResponse(res, 200, buildRecommendationsV1(lat, lon, crop, sowing, q.get('water_source')))
  }

  if (path === '/analyze') {
    const place = (q.get('place') || 'NALGONDA').trim()
    const lgd = toLgd(place)
    const meta = DATA.district_meta[lgd] || DATA.district_meta.NALGONDA
    const hy = buildHybridRisk(meta.lat, meta.lon, crop, sowing, acreage, null)
    return jsonResponse(res, 200, {
      demo_mode: true,
      project: 'SeasonShield',
      analysis_type: 'DEMO_PROTOTYPE_ANALYSIS',
      location: { success: true, place, display_name: `${lgd}, Telangana, India`, latitude: meta.lat, longitude: meta.lon },
      weather_analysis: hy.observed_historical.weather_summary,
      dry_spell_analysis: hy.observed_historical.dry_spell_analysis,
      risk_alerts: buildAlertsV1(meta.lat, meta.lon, crop, sowing),
      farming_recommendations: buildRecommendationsV1(meta.lat, meta.lon, crop, sowing, q.get('water_source')),
    })
  }

  if (path === '/ml/models') {
    return jsonResponse(res, 200, {
      demo_mode: true,
      ml_runtime_available: true,
      runtime_note: 'DEMO MODE: Displaying production model metadata with deterministic preview predictions (live Python ML runs on Render/Docker).',
      model_version: '3.0.0-demo / 2.0.0-demo',
      active_target_versions: { dry_spell_14d: '3.0.0-demo', excess_rain_14d: '2.0.0-demo' },
      trained_at_utc: '2026-12-18T19:34:19Z',
      feature_count: 30,
      models: {
        dry_spell_14d: {
          artifact_present: true,
          version: '3.0.0-demo',
          selected_model_name: 'Logistic Regression + Platt Sigmoid (demo preview)',
          calibrated: true,
          calibration_method: 'platt_sigmoid',
          test_pr_auc: 0.3007,
          spatial_mean_pr_auc: 0.5993,
          note: 'Promoted P3 dry-spell model contract served via deterministic demo preview.',
        },
        excess_rain_14d: {
          artifact_present: true,
          version: '2.0.0-demo',
          selected_model_name: 'FLAML ExtraTrees 4-tree (demo preview)',
          calibrated: false,
          test_pr_auc: 0.1287,
          spatial_mean_pr_auc: 0.1571,
          note: 'Low-resolution 4-tree P2 model contract served via deterministic demo preview.',
        },
      },
    })
  }

  if (path === '/ml/predict-risk') {
    const target = q.get('target') === 'excess_rain_14d' ? 'excess_rain_14d' : 'dry_spell_14d'
    return jsonResponse(res, 200, buildMlPrediction(lat, lon, target, q.get('as_of_date')))
  }

  if (path === '/hybrid-risk') {
    return jsonResponse(res, 200, buildHybridRisk(lat, lon, crop, sowing, acreage, q.get('as_of_date')))
  }

  // --- V2 ROUTES ---
  if (path === '/api/v2/auth/register' && req.method === 'POST') {
    const body = await readJsonBody(req)
    return jsonResponse(res, 201, {
      access_token: 'demo-token-non-secret',
      token_type: 'bearer',
      expires_in: 3600,
      user: makeDemoUser(body.email || 'demo@seasonshield.in', body.display_name || 'Demo Farmer'),
    })
  }

  if (path === '/api/v2/auth/token' && req.method === 'POST') {
    const body = await readJsonBody(req)
    return jsonResponse(res, 200, {
      access_token: 'demo-token-non-secret',
      token_type: 'bearer',
      expires_in: 3600,
      user: makeDemoUser(body.email || 'demo@seasonshield.in', 'Demo Farmer'),
    })
  }

  if (path === '/api/v2/geo/villages') {
    const dist = (q.get('district') || '').trim().toUpperCase()
    const queryStr = (q.get('q') || '').trim().toUpperCase()
    const cat = (q.get('category') || 'ALL').trim().toUpperCase()
    const limit = clamp(Number(q.get('limit') ?? 50), 1, 200)
    const offset = Math.max(0, Number(q.get('offset') ?? 0))
    let items = DATA.villages
    if (dist) {
      const target = toLgd(dist)
      items = items.filter((v) => v.district.toUpperCase() === target || v.district.toUpperCase() === dist)
    }
    if (cat && cat !== 'ALL') items = items.filter((v) => v.category.toUpperCase() === cat)
    if (queryStr) items = items.filter((v) => v.name.toUpperCase().includes(queryStr) || v.mandal.toUpperCase().includes(queryStr))
    const slice = items.slice(offset, offset + limit).map((v) => ({
      object_id: v.id,
      lgd_code: v.lgd_code,
      name: v.name,
      mandal: v.mandal,
      subdis_lgd: v.subdis_lgd,
      district: v.district,
      dist_lgd: v.dist_lgd,
      category: v.category,
      lat: v.lat,
      lon: v.lon,
      nearest_grid_cell: { lat: v.nearest_imd_lat, lon: v.nearest_imd_lon, distance_km: round(v.nearest_imd_dist_km, 2) },
      soil_status: v.soil_status,
    }))
    return jsonResponse(res, 200, {
      data_type: 'SAMPLED_REAL_LGD_VILLAGES_DEMO',
      total: items.length,
      limit,
      offset,
      villages: slice,
      spatial_provenance: spatialProvenance(slice[0]?.lat ?? 17.05, slice[0]?.lon ?? 79.27, dist),
    })
  }

  if (path.startsWith('/api/v2/geo/villages/')) {
    const code = decodeURIComponent(path.replace('/api/v2/geo/villages/', ''))
    const v = DATA.villages.find((x) => x.lgd_code === code) || DATA.villages[0]
    return jsonResponse(res, 200, {
      data_type: 'SAMPLED_REAL_LGD_VILLAGES_DEMO',
      object_id: v.id,
      lgd_code: v.lgd_code,
      name: v.name,
      mandal: v.mandal,
      subdis_lgd: v.subdis_lgd,
      subdis_type: v.subdis_type,
      district: v.district,
      dist_lgd: v.dist_lgd,
      state_lgd: v.state_lgd,
      category: v.category,
      lat: v.lat,
      lon: v.lon,
      bbox: { min_lat: v.lat - 0.02, min_lon: v.lon - 0.02, max_lat: v.lat + 0.02, max_lon: v.lon + 0.02 },
      area_sq_km: v.area_sq_km,
      nearest_grid_cell: { lat: v.nearest_imd_lat, lon: v.nearest_imd_lon, distance_km: round(v.nearest_imd_dist_km, 2) },
      shared_polygon_count: 1,
      mandal_matches: [],
      soil_available: false,
      soil_status: v.soil_status,
      soil_profile: null,
      spatial_provenance: spatialProvenance(v.lat, v.lon, v.district),
    })
  }

  if (path === '/api/v2/farms' && req.method === 'GET') {
    const farm = makeDemoFarm()
    return jsonResponse(res, 200, { total: 1, farms: [farm], spatial_provenance: farm.spatial_provenance })
  }

  if (path === '/api/v2/farms' && req.method === 'POST') {
    const body = await readJsonBody(req)
    return jsonResponse(res, 201, makeDemoFarm({ ...body, id: `demo-farm-${Math.round(hashSeed(body.name || 'x') * 900 + 100)}` }))
  }

  if (path.match(/^\/api\/v2\/farms\/[^/]+$/) && req.method === 'GET') {
    const id = path.split('/').pop()
    return jsonResponse(res, 200, makeDemoFarm({ id }))
  }

  if (path === '/api/v2/weather/monsoon-onset') {
    const year = Number(q.get('year') ?? 2025)
    const near = nearestDistrict(lat, lon)
    const s = hashSeed(`onset:${near.name}:${year}`)
    const delay = Math.round((s - 0.35) * 20)
    const median = `${year}-06-09`
    const sustained = addDays(median, Math.max(-4, delay))
    return jsonResponse(res, 200, {
      demo_mode: true,
      year,
      status: delay >= 12 ? 'SEVERELY_DELAYED' : delay >= 5 ? 'MODERATELY_DELAYED' : 'ON_TIME',
      delay_days: Math.max(0, delay),
      historical_median_onset: median,
      first_trigger_date: addDays(sustained, -2),
      sustained_onset_date: sustained,
      false_onset_detected: s > 0.65,
      confidence_label: 'DEMO_HEURISTIC',
      algorithm_note: 'Transparent rainfall-based heuristic (demo preview) — NOT official IMD monsoon onset declaration.',
      spatial_provenance: spatialProvenance(lat, lon, near.name),
    })
  }

  if (path.match(/^\/api\/v2\/farms\/[^/]+\/season-plan(\/reassess)?$/)) {
    const farmId = path.split('/')[4]
    const tasks = [
      { task_id: 'demo-task-1', stage_name: 'Land Preparation & Sowing', das: 0, due_date: '2025-06-15', action_text: 'Check seed germination & soil moisture before sowing.', current_status: 'completed' },
      { task_id: 'demo-task-2', stage_name: 'Active Tillering', das: 25, due_date: '2025-07-10', action_text: 'Inspect for early dry-spell stress; schedule protective irrigation if needed.', current_status: 'due' },
      { task_id: 'demo-task-3', stage_name: 'Panicle Initiation', das: 45, due_date: '2025-07-30', action_text: 'Apply top-dressing fertilizer after light rainfall or irrigation.', current_status: 'pending' },
      { task_id: 'demo-task-4', stage_name: 'Flowering / Heading', das: 70, due_date: '2025-08-24', action_text: 'Maintain shallow standing water / critical moisture reserve.', current_status: 'pending' },
    ]
    return jsonResponse(res, 200, {
      demo_mode: true,
      farm_id: farmId,
      version_num: 1,
      trigger_type: path.endsWith('/reassess') ? 'DEMO_REASSESS' : 'INITIAL_DEMO',
      reason: 'Demo mode season plan preview (stateless — no external database write).',
      created_at_utc: '2026-12-19T00:00:00Z',
      tasks,
      spatial_provenance: spatialProvenance(lat, lon),
    })
  }

  if (path.match(/^\/api\/v2\/farms\/[^/]+\/season-plan\/tasks\/[^/]+$/) && req.method === 'PATCH') {
    const body = await readJsonBody(req)
    return jsonResponse(res, 200, { demo_mode: true, updated: true, current_status: body.status || 'completed' })
  }

  if (path.match(/^\/api\/v2\/farms\/[^/]+\/season-plan\/history$/)) {
    return jsonResponse(res, 200, {
      farm_id: path.split('/')[4],
      total: 1,
      limit: 20,
      offset: 0,
      versions: [{ version_num: 1, trigger_type: 'INITIAL_DEMO', created_at_utc: '2026-12-19T00:00:00Z' }],
      spatial_provenance: spatialProvenance(lat, lon),
    })
  }

  if (path.match(/^\/api\/v2\/farms\/[^/]+\/optimize$/) && req.method === 'POST') {
    return jsonResponse(res, 200, {
      demo_mode: true,
      methodology: 'Rule-based deterministic decision-support score (NOT a yield or success probability).',
      recommendations: [
        { option: 'Standard sowing (Jun 15)', score: 74, risk_band: 'MODERATE', assumptions: ['Balanced weights'], note: 'Demo preview option.' },
        { option: 'Delayed sowing (Jun 29)', score: 81, risk_band: 'LOW', assumptions: ['Avoids late-June dry spell'], note: 'Demo preview option.' },
        { option: 'Short-duration variety', score: 78, risk_band: 'MODERATE', assumptions: ['Lower late-season drought risk'], note: 'Demo preview option.' },
      ],
    })
  }

  if (path.match(/^\/api\/v2\/farms\/[^/]+\/scenarios\/analogs$/)) {
    return jsonResponse(res, 200, {
      demo_mode: true,
      baseline_period: '2010–2025 (demo summary)',
      analog_years: [
        { year: 2014, regime: 'dry_spell_stress', seasonal_rain_mm: 645 },
        { year: 2018, regime: 'normal_monsoon', seasonal_rain_mm: 862 },
        { year: 2022, regime: 'excess_rainfall_stress', seasonal_rain_mm: 1184 },
      ],
    })
  }

  if (path.match(/^\/api\/v2\/farms\/[^/]+\/scenarios\/simulate$/) && req.method === 'POST') {
    const body = await readJsonBody(req)
    return jsonResponse(res, 200, {
      demo_mode: true,
      scenario_preset: body.scenario_preset || 'normal_monsoon',
      summary: 'Demo simulation preview — compare relative stress across sowing/irrigation options (not field-calibrated yield forecasts).',
      options: [
        { label: 'Rainfed only', stress_score: 68, dry_spell_days: 14 },
        { label: '1 Life-saving irrigation', stress_score: 49, dry_spell_days: 8 },
        { label: '2 Critical-stage irrigations', stress_score: 34, dry_spell_days: 4 },
      ],
    })
  }

  if (path.match(/^\/api\/v2\/farms\/[^/]+\/cost-benefit$/) && req.method === 'POST') {
    const body = await readJsonBody(req)
    const acre = Number(body.acreage ?? 1)
    const inputs = body.inputs_inr_per_acre || {}
    const totalInput =
      (Number(inputs.seed) || 0) +
      (Number(inputs.fertilizer) || 0) +
      (Number(inputs.pesticide) || 0) +
      (Number(inputs.labor) || 0) +
      (Number(inputs.land_prep) || 0) +
      (Number(inputs.other) || 0)
    const irrigCost = (Number(body.irrigation_cost_per_event_inr) || 0) * (Number(body.planned_irrigation_events) || 0)
    const totalCost = Math.round((totalInput + irrigCost) * acre)
    const price = Number(body.price_per_quintal_inr) || 2300
    const yr = body.yield_range_qtl_per_acre || { low: 14, base: 18, high: 22 }
    return jsonResponse(res, 200, {
      demo_mode: true,
      guaranteed_return: false,
      total_cost_inr: totalCost,
      revenue_scenarios_inr: {
        low: Math.round(yr.low * acre * price),
        base: Math.round(yr.base * acre * price),
        high: Math.round(yr.high * acre * price),
      },
      net_margin_scenarios_inr: {
        low: Math.round(yr.low * acre * price - totalCost),
        base: Math.round(yr.base * acre * price - totalCost),
        high: Math.round(yr.high * acre * price - totalCost),
      },
      disclaimer: 'User-parameterized planning estimate only — not a guaranteed financial return.',
    })
  }

  if (path === '/api/v2/economics/market-snapshot-info') {
    return jsonResponse(res, 200, {
      demo_mode: true,
      snapshot_date: '2026-12-18',
      source: 'Agmarknet single-day snapshot (reference only, not live mandi feed)',
      commodity_filter: q.get('commodity') || null,
      row_count: 460,
      note: 'Single-day reference snapshot metadata. Paddy entries use Paddy(Common) / Paddy(Fine/Superfine/Grade A) labels.',
    })
  }

  if (path === '/api/v2/alerts') {
    return jsonResponse(res, 200, {
      total: 1,
      limit: 50,
      offset: 0,
      alerts: [
        {
          alert_id: 'demo-alert-001',
          farm_id: 'demo-farm-001',
          hazard_type: 'DRY_SPELL',
          severity: 'MODERATE',
          status: 'active',
          title: 'Demo Preview: Potential 14-day dry-spell watch',
          what_changed: 'Demo mode alert illustrating SeasonShield M4 alert tracking.',
          why_triggered: 'Seasonal prototype risk score crossed preview threshold.',
          data_source: 'DEMO_MODE (no external DB)',
          recommended_action: 'Monitor soil moisture and review protective irrigation window.',
          uncertainty_note: 'Demo preview alert — not a live weather warning.',
          escalated_from_alert_id: null,
          assessed_at_utc: '2026-12-19T00:00:00Z',
          created_at_utc: '2026-12-19T00:00:00Z',
          acked_at_utc: null,
          resolved_at_utc: null,
          spatial_provenance: spatialProvenance(lat, lon),
        },
      ],
    })
  }

  if (path.match(/^\/api\/v2\/alerts\/[^/]+\/acknowledge$/) && req.method === 'POST') {
    const body = await readJsonBody(req)
    return jsonResponse(res, 200, { alert_id: path.split('/')[4], status: body.action === 'dismiss' ? 'dismissed' : 'acknowledged', demo_mode: true })
  }

  if (path === '/api/v2/notifications') {
    return jsonResponse(res, 200, {
      total: 1,
      unread_count: 1,
      limit: 50,
      offset: 0,
      notifications: [
        {
          notification_id: 'demo-notif-001',
          alert_id: 'demo-alert-001',
          farm_id: 'demo-farm-001',
          hazard_type: 'DRY_SPELL',
          severity: 'MODERATE',
          title: 'Demo Advisory: Dry-spell watch',
          body: 'Self-contained prototype notification preview (M4 inbox format).',
          recommended_action: 'Review crop calendar and soil-moisture options.',
          is_read: false,
          read_at_utc: null,
          critical_override_applied: false,
          created_at_utc: '2026-12-19T00:00:00Z',
        },
      ],
    })
  }

  if (path.match(/^\/api\/v2\/notifications\/[^/]+\/read$/) && req.method === 'POST') {
    return jsonResponse(res, 200, { notification_id: path.split('/')[4], is_read: true, read_at_utc: new Date().toISOString() })
  }

  if (path === '/api/v2/notifications/read-all' && req.method === 'POST') {
    return jsonResponse(res, 200, { marked_read_count: 1 })
  }

  if (path === '/api/v2/notifications/preferences') {
    if (req.method === 'PUT') {
      const body = await readJsonBody(req)
      return jsonResponse(res, 200, { user_id: 'demo-user-001', ...body, demo_mode: true })
    }
    return jsonResponse(res, 200, {
      user_id: 'demo-user-001',
      enabled_hazards: ['DRY_SPELL', 'EXCESS_RAIN', 'DELAYED_ONSET'],
      min_severity: 'MODERATE',
      allow_mute_critical: false,
      quiet_hours_start_ist: '22:00',
      quiet_hours_end_ist: '06:00',
    })
  }

  if (path === '/api/v2/push/vapid-public-key') {
    return jsonResponse(res, 200, { enabled: false, public_key: '', note: 'Web Push disabled in self-contained demo prototype.' })
  }

  if (path === '/api/v2/water/coverage') {
    const covered = [...new Set(DATA.water_stations.map((s) => s.district))].sort()
    return jsonResponse(res, 200, {
      data_type: 'NHP_SCADA_2026_SNAPSHOT_BUNDLED',
      covered_districts: covered,
      covered_districts_count: covered.length,
      total_telangana_districts: 33,
      uncovered_districts_count: 33 - covered.length,
      stations_count: DATA.water_stations.length,
      groundwater_available: false,
      groundwater_source_rows: 0,
      reservoir_capacity_available: false,
      canal_schedule_available: false,
      allocation_available: false,
      is_live_telemetry: false,
      snapshot_date_range: { first_ts_utc: '2026-03-25T16:00:00Z', last_ts_utc: '2026-08-19T12:00:00Z' },
      limitations: [
        'Historical NHP SCADA snapshot covers only 5 stations across 3 districts (KARIMNAGAR, NIRMAL, NIZAMABAD).',
        'Groundwater CSV contains 0 data rows.',
        'Non-live snapshot — does not reflect real-time reservoir capacity or canal releases.',
      ],
      spatial_provenance: spatialProvenance(18.3967, 79.1332, 'KARIMNAGAR'),
    })
  }

  if (path === '/api/v2/water/stations') {
    const dist = (q.get('district') || '').trim().toUpperCase()
    const items = dist
      ? DATA.water_stations.filter((s) => s.district.toUpperCase() === toLgd(dist))
      : DATA.water_stations
    return jsonResponse(res, 200, {
      total: items.length,
      coverage_available: items.length > 0,
      stations: items.map(makeStationOut),
    })
  }

  if (path.match(/^\/api\/v2\/water\/stations\/[^/]+\/sensors$/)) {
    const code = decodeURIComponent(path.split('/')[5])
    const items = DATA.water_sensors.filter((s) => s.station_code === code)
    return jsonResponse(res, 200, {
      station_code: code,
      total: items.length,
      sensors: items,
      is_live_telemetry: false,
    })
  }

  if (path.match(/^\/api\/v2\/water\/stations\/[^/]+\/telemetry$/)) {
    const code = decodeURIComponent(path.split('/')[5])
    const dataType = q.get('data_type') || ''
    const key = `${code}::${dataType}`
    const rows = DATA.water_telemetry[key] || []
    const sensor = DATA.water_sensors.find((s) => s.station_code === code && s.data_type === dataType)
    return jsonResponse(res, 200, {
      station_code: code,
      data_type: dataType,
      description: sensor?.description || dataType,
      original_unit: sensor?.original_unit || '',
      canonical_unit: sensor?.canonical_unit || '',
      canonical_metric: sensor?.canonical_metric || '',
      is_live_telemetry: false,
      total: rows.length,
      records: rows,
      series: rows.map((r) => ({
        obs_date: r.obs_date,
        value: q.get('canonical_unit') === 'false' ? r.value_avg : r.canonical_avg,
        min: r.canonical_min,
        max: r.canonical_max,
      })),
      trend: { direction: 'snapshot_historical', observation_count: rows.length },
    })
  }

  if (path.match(/^\/api\/v2\/farms\/[^/]+\/water-context$/)) {
    const farm = makeDemoFarm({ id: path.split('/')[4] })
    const nearDist = farm.district.toUpperCase()
    const inDist = DATA.water_stations.filter((s) => s.district.toUpperCase() === nearDist)
    let closest = DATA.water_stations[0]
    let minKm = Infinity
    for (const s of DATA.water_stations) {
      const d = haversineKm(farm.latitude, farm.longitude, s.lat, s.lon)
      if (d < minKm) {
        minKm = d
        closest = s
      }
    }
    return jsonResponse(res, 200, {
      data_type: 'NHP_SCADA_2026_SNAPSHOT_BUNDLED',
      farm_id: farm.id,
      farm_district: farm.district,
      declared_water_source: farm.water_source,
      district_station_coverage_available: inDist.length > 0,
      nearby_station_available: minKm <= 50,
      within_coverage_radius: minKm <= 50,
      proximity_radius_km: 50,
      nearest_station: makeStationOut(closest),
      co_located_stations: inDist.map(makeStationOut),
      distance_km: round(minKm, 1),
      distance_limitation_note: 'A nearby dam/regulator station does not measure farm-level water availability.',
      groundwater_available: false,
      reservoir_capacity_available: false,
      canal_schedule_available: false,
      allocation_available: false,
      is_live_telemetry: false,
      snapshot_trends: [],
      advisories: inDist.length === 0 ? [`No NHP SCADA station inside ${farm.district}; nearest reference station is in ${closest.district}.`] : [],
      limitations: ['Historical snapshot only; non-live telemetry.'],
      spatial_provenance: farm.spatial_provenance,
    })
  }

  return jsonResponse(res, 404, { detail: `Demo endpoint not implemented: ${req.method} ${path}` })
}
