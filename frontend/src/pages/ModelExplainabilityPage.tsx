/**
 * Model Explainability page — integrates real V1 ML endpoints:
 * - GET /ml/models       (versions, artifact status, validation metrics)
 * - GET /ml/predict-risk (14-day probability, calibration, threshold, SHAP drivers & units)
 */

import { useState } from 'react'
import type { Context } from '../demo'
import { apiBase, v1Api, type MlTarget, type ShapDriver } from '../lib/api'
import { formatPct, riskBandTone, useLiveQuery, useResolvedCoords } from '../lib/liveData'
import { Badge, Empty, ErrorCard, LoadingCard, Notice, Panel, Select, Title, quiet } from '../components/ui'

function ShapBarChart({ drivers, unit }: { drivers: ShapDriver[]; unit: string }) {
  if (!drivers.length) {
    return <Empty icon="brain" title="No SHAP drivers returned" text="The backend did not include feature-level drivers in this response." />
  }
  const getVal = (d: ShapDriver) => (typeof d.shap_value === 'number' ? d.shap_value : typeof d.contribution === 'number' ? d.contribution : 0)
  const maxAbs = Math.max(0.0001, ...drivers.map(d => Math.abs(getVal(d))))

  return (
    <div className="mt-3 grid gap-2.5">
      {drivers.map(d => {
        const val = getVal(d)
        const pct = Math.min(100, (Math.abs(val) / maxAbs) * 100)
        const positive = val >= 0
        return (
          <div key={d.feature} className="grid gap-1 rounded-xl border border-line bg-subtle p-3 text-sm">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <strong className="break-all font-mono text-xs sm:text-sm">{d.feature}</strong>
              <span className={`font-semibold ${positive ? 'text-[#8b382e]' : 'text-brand'}`}>
                {positive ? '+' : ''}{val.toFixed(4)} {unit}
              </span>
            </div>
            <div className="grid grid-cols-2 items-center gap-0.5" aria-hidden="true">
              <div className="flex justify-end h-2.5 rounded-l bg-line/70 overflow-hidden">
                {!positive && <div className="h-full rounded-l bg-brand" style={{ width: `${pct}%` }} />}
              </div>
              <div className="flex justify-start h-2.5 rounded-r bg-line/70 overflow-hidden">
                {positive && <div className="h-full rounded-r bg-[#c96a56]" style={{ width: `${pct}%` }} />}
              </div>
            </div>
            {d.value !== undefined && d.value !== null && (
              <span className="text-xs text-muted">Feature value: {String(d.value)}</span>
            )}
          </div>
        )
      })}
      <p className="text-xs text-muted">
        Left (green) lowers predicted risk; right (coral) raises predicted risk. Units: <code>{unit}</code>.
      </p>
    </div>
  )
}

export function ModelExplainabilityPage({
  context,
  inspector,
}: {
  context: Context
  inspector: React.ReactNode
}) {
  const [targetLabel, setTargetLabel] = useState('Dry spell (dry_spell_14d)')
  const target: MlTarget = targetLabel.includes('excess_rain') ? 'excess_rain_14d' : 'dry_spell_14d'
  const { coords, resolving, error: coordError } = useResolvedCoords(context)

  const modelsQ = useLiveQuery('ml-models', sig => v1Api.mlModels(sig), !!apiBase)
  const predQ = useLiveQuery(
    `ml-pred:${target}:${coords?.latitude ?? 0}:${coords?.longitude ?? 0}`,
    sig => v1Api.mlPredictRisk({ latitude: coords!.latitude, longitude: coords!.longitude, target }, sig),
    !!apiBase && !!coords,
  )

  const p = predQ.data
  const activeVersions = (modelsQ.data?.active_target_versions as Record<string, string> | undefined) ?? undefined

  return (
    <>
      <Panel className="p-4 sm:p-5">
        <Title
          title="Prediction summary"
          description={`${context.district} · 14-day forward weather-risk probability`}
          action={
            <div className="flex flex-wrap items-center gap-2">
              <Badge tone={p?.available ? 'green' : 'neutral'}>
                {p?.available ? `v${p.model_version ?? '?'}` : predQ.loading ? 'Loading…' : 'Unavailable'}
              </Badge>
              <button type="button" className={quiet} onClick={() => { modelsQ.refresh(); predQ.refresh() }}>Refresh</button>
            </div>
          }
        />
        <div className="mt-4 max-w-xs">
          <Select
            label="Prediction target"
            value={targetLabel}
            options={['Dry spell (dry_spell_14d)', 'Excess rainfall (excess_rain_14d)']}
            onChange={setTargetLabel}
          />
        </div>

        {!apiBase && <div className="mt-4"><Empty icon="brain" title="Backend URL not configured" text="Configure VITE_API_BASE_URL to fetch live ML probabilities and SHAP drivers." /></div>}
        {resolving && <div className="mt-4"><LoadingCard label={`Resolving coordinates for ${context.district}…`} /></div>}
        {coordError && <div className="mt-4"><ErrorCard title="Coordinates unavailable" error={coordError} /></div>}
        {predQ.loading && <div className="mt-4"><LoadingCard label={`Running ${target} inference & SHAP explanation…`} /></div>}
        {predQ.error && <div className="mt-4"><ErrorCard title="Prediction request failed" error={predQ.error} onRetry={predQ.refresh} /></div>}

        {p && !predQ.loading && (
          p.available ? (
            <>
              <div className="mt-4 grid grid-cols-2 gap-2.5 sm:grid-cols-4">
                {[
                  ['Calibrated probability', formatPct(p.probability)],
                  ['Risk band', <Badge key="rb" tone={riskBandTone(p.risk_band)}>{p.risk_band ?? '—'}</Badge>],
                  ['Decision threshold', p.decision_threshold !== undefined ? p.decision_threshold.toFixed(3) : '—'],
                  ['As-of date', p.effective_as_of_date ?? '—'],
                ].map(([label, val]) => (
                  <div className="rounded-xl border border-line bg-subtle p-3" key={String(label)}>
                    <p className="text-xs text-muted">{label}</p>
                    <strong className="mt-1 block font-heading text-lg">{val}</strong>
                  </div>
                ))}
              </div>
              <p className="mt-3 text-xs text-muted">
                Model: <strong>{p.selected_model_name}</strong> · Calibration: {p.calibrated ? p.calibration_method ?? 'Yes' : 'Uncalibrated'} ·
                Explainer: <code>{p.explainer_method}</code> · Base value: {p.shap_base_value?.toFixed(4) ?? '—'} ·
                Reconstruction error: {p.shap_prob_reconstruction_err !== undefined ? p.shap_prob_reconstruction_err.toFixed(5) : '—'} ·
                Inference: {p.inference_ms ?? '—'} ms
              </p>
              {target === 'dry_spell_14d' && p.effective_as_of_date && (
                <p className="mt-2 text-xs text-muted">
                  Seasonal note: During Telangana&apos;s dry winter/post-monsoon months (Nov–May), baseline 14-day dry-spell probabilities are naturally high (~0.85–0.95) across districts. Pass a monsoon date via <code>/ml/predict-risk?as_of_date=2025-07-20</code> to inspect wet-season differentiation.
                </p>
              )}
              {target === 'excess_rain_14d' && (
                <div className="mt-3">
                  <Notice>
                    <strong>Model note:</strong> Production <code>excess_rain_14d</code> remains the P2 <code>v2.0.0</code> 4-tree ExtraTrees model (low probability resolution); experimental P3/P4 excess-rain candidates have not been promoted.
                  </Notice>
                </div>
              )}
            </>
          ) : (
            <div className="mt-4">
              <Empty icon="brain" title="ML prediction unavailable" text={p.reason ?? 'Ensure the backend runs under .venv-ml (Python 3.12) with ML artifacts present.'} />
            </div>
          )
        )}
      </Panel>

      <Panel className="p-4 sm:p-5">
        <Title
          title="SHAP feature contributions"
          description="Signed feature impacts returned verbatim from the backend explainer."
        />
        {p?.available ? (
          <ShapBarChart drivers={p.shap_top_drivers ?? []} unit={p.shap_unit ?? 'log-odds'} />
        ) : (
          <div className="mt-3">
            <Empty icon="brain" title="No verified SHAP explanations" text="Run a live prediction when the ML runtime is available to view exact feature contributions." />
          </div>
        )}
      </Panel>

      <Panel className="p-4 sm:p-5">
        <Title title="Deployed model metadata (GET /ml/models)" description="Live runtime & validation summary from the backend." />
        {modelsQ.loading && <div className="mt-3"><LoadingCard label="Loading /ml/models…" /></div>}
        {modelsQ.error && <div className="mt-3"><ErrorCard title="Model metadata unavailable" error={modelsQ.error} onRetry={modelsQ.refresh} /></div>}
        {modelsQ.data && !modelsQ.loading && (
          <div className="mt-3 grid gap-3 text-sm">
            <div className="flex flex-wrap gap-2">
              <Badge tone={modelsQ.data.ml_runtime_available ? 'green' : 'amber'}>
                ML runtime: {modelsQ.data.ml_runtime_available ? 'Ready' : 'Unavailable'}
              </Badge>
              {activeVersions && Object.entries(activeVersions).map(([k, v]) => (
                <Badge key={k} tone="blue">{k}: v{v}</Badge>
              ))}
            </div>
            <details>
              <summary className="min-h-11 content-center font-semibold text-brand">Inspect validation metrics JSON</summary>
              <pre className="max-h-64 overflow-auto whitespace-pre-wrap break-all rounded-lg bg-subtle p-3 text-xs">{JSON.stringify(modelsQ.data, null, 2)}</pre>
            </details>
          </div>
        )}
      </Panel>

      <Notice>
        <strong>Spatial &amp; predictive limits:</strong> Production ML models are trained on <strong>12 Telangana district representative points</strong> (2010–2025 NASA POWER + Open-Meteo ERA5 ET0; 0 SoilGrids features active in production). Predictions estimate 14-day weather events, not guaranteed crop-loss outcomes (<code>field_level_calibrated: false</code>).
      </Notice>
      {inspector}
    </>
  )
}
