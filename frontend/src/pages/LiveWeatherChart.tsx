/**
 * Shared SVG weather time-series chart rendering REAL backend WeatherRecord[]
 * (from GET /weather/historical or GET /weather/forecast).
 * Never fabricates missing humidity or rainfall values.
 */

import { useState } from 'react'
import { formatDay, parseDay } from '../demo'
import { Legend } from '../components/ui'

export type ChartPoint = {
  date: string
  forecast: boolean
  max: number | null
  min: number | null
  rain: number | null
  humidity: number | null
}

export type LiveChartMode = 'temperature' | 'rainfall' | 'humidity'

const chartColors: Record<LiveChartMode, string> = {
  temperature: '#347557',
  rainfall: '#6b9fc4',
  humidity: '#477e75',
}

export function LiveWeatherChart({
  data,
  mode,
  imperial,
  label,
}: {
  data: ChartPoint[]
  mode: LiveChartMode
  imperial: boolean
  label: string
}) {
  const [index, setIndex] = useState<number | null>(null)

  if (!data.length) {
    return (
      <p className="mt-3 rounded-xl border border-dashed border-line bg-subtle p-4 text-sm text-muted">
        No data points returned for this period.
      </p>
    )
  }

  const convertVal = (row: ChartPoint, isMin = false): number | null => {
    if (mode === 'temperature') {
      const raw = isMin ? row.min : row.max
      if (raw === null || !Number.isFinite(raw)) return null
      return imperial ? Math.round(raw * 1.8 + 32) : Number(raw.toFixed(1))
    }
    if (mode === 'rainfall') {
      if (row.rain === null || !Number.isFinite(row.rain)) return null
      return imperial ? Number((row.rain / 25.4).toFixed(2)) : Number(row.rain.toFixed(1))
    }
    if (row.humidity === null || !Number.isFinite(row.humidity)) return null
    return Number(row.humidity.toFixed(1))
  }

  const allVals: number[] = []
  for (const row of data) {
    const v = convertVal(row, false)
    if (v !== null) allVals.push(v)
    if (mode === 'temperature') {
      const vm = convertVal(row, true)
      if (vm !== null) allVals.push(vm)
    }
  }

  if (!allVals.length) {
    return (
      <p className="mt-3 rounded-xl border border-dashed border-line bg-subtle p-4 text-sm text-muted">
        {mode === 'humidity'
          ? 'Relative humidity is not included in this backend response.'
          : `No finite ${mode} observations returned by the backend.`}
      </p>
    )
  }

  const rawMin = Math.min(...allVals)
  const rawMax = Math.max(...allVals)
  let lo = mode === 'rainfall' ? 0 : Math.floor((rawMin - 2) / 5) * 5
  let hi = mode === 'rainfall' ? Math.max(imperial ? 0.5 : 10, Math.ceil(rawMax * 1.2)) : Math.ceil((rawMax + 2) / 5) * 5
  if (hi <= lo) hi = lo + 5
  if (mode === 'humidity') {
    lo = Math.max(0, lo)
    hi = Math.min(100, Math.max(hi, lo + 10))
  }
  const step = (hi - lo) / 4
  const ticks = [0, 1, 2, 3, 4].map(i => Number((lo + step * i).toFixed(imperial && mode === 'rainfall' ? 2 : 0)))

  const unit = mode === 'temperature' ? (imperial ? '°F' : '°C') : mode === 'rainfall' ? (imperial ? ' in' : ' mm') : '%'
  const formatVal = (n: number | null) => (n === null ? '—' : `${mode === 'rainfall' && imperial ? n.toFixed(2) : n}${unit}`)

  const x = (i: number) => (data.length === 1 ? 343 : 49 + i * (588 / (data.length - 1)))
  const y = (n: number) => 144 - (127 * (n - lo)) / (hi - lo)

  const boundary = data.findIndex(d => d.forecast)
  const split = boundary > 0 ? (x(boundary) + x(boundary - 1)) / 2 : boundary === 0 ? 40 : 654

  const buildSegments = (rows: ChartPoint[], offset: number, isMin: boolean): string[] => {
    const segs: string[] = []
    let cur: string[] = []
    rows.forEach((row, i) => {
      const val = convertVal(row, isMin)
      if (val === null) {
        if (cur.length > 1) segs.push(cur.join(' '))
        cur = []
      } else {
        cur.push(`${x(i + offset)},${y(val)}`)
      }
    })
    if (cur.length > 1) segs.push(cur.join(' '))
    return segs
  }

  const selected = index === null ? null : data[index]

  return (
    <div className="relative mt-3" onMouseLeave={() => setIndex(null)}>
      <svg
        viewBox="0 0 660 177"
        role="img"
        aria-label={label}
        className="block min-h-36 w-full overflow-visible text-muted"
      >
        {boundary >= 0 && (
          <>
            <rect x={split} y={9} width={Math.max(0, 653 - split)} height="135" rx="4" fill="var(--color-subtle)" />
            <line x1={split} x2={split} y1="10" y2="145" stroke="#90a790" strokeDasharray="4 4" />
          </>
        )}
        {ticks.map((t, i) => (
          <g key={`${t}-${i}`}>
            <text
              x="0"
              y={y(t) + 4}
              fill="currentColor"
              className={`${i % 2 === 1 ? 'hidden md:block' : ''} text-[20px] md:text-[12px]`}
            >
              {t}
              {mode === 'temperature' ? '°' : mode === 'humidity' ? '%' : ''}
            </text>
            <line
              x1="39"
              x2="653"
              y1={y(t)}
              y2={y(t)}
              stroke="var(--color-line)"
              strokeDasharray={t === ticks[0] ? undefined : '4 4'}
            />
          </g>
        ))}

        {mode === 'rainfall'
          ? data.map((row, i) => {
              const v = convertVal(row)
              if (v === null) return null
              const barW = Math.max(3, Math.min(26, 440 / data.length))
              const barY = y(v)
              return (
                <rect
                  key={row.date}
                  x={x(i) - barW / 2}
                  y={barY}
                  width={barW}
                  height={Math.max(0, 144 - barY)}
                  rx="2"
                  fill={row.forecast ? '#9ebdd3' : chartColors.rainfall}
                />
              )
            })
          : (mode === 'temperature' ? [false, true] : [false]).map(isMin => {
              const histRows = boundary === -1 ? data : boundary === 0 ? [] : data.slice(0, boundary)
              const fcstRows = boundary === -1 ? [] : boundary === 0 ? data : data.slice(boundary - 1)
              const fcstOffset = boundary > 0 ? boundary - 1 : 0
              const color = isMin ? '#6b9fc4' : chartColors[mode]
              return (
                <g key={String(isMin)}>
                  {buildSegments(histRows, 0, isMin).map((pts, sIdx) => (
                    <polyline key={`h-${sIdx}`} points={pts} fill="none" stroke={color} strokeWidth="2.4" strokeLinejoin="round" />
                  ))}
                  {buildSegments(fcstRows, fcstOffset, isMin).map((pts, sIdx) => (
                    <polyline key={`f-${sIdx}`} points={pts} fill="none" stroke={color} strokeWidth="2.4" strokeDasharray="5 5" strokeLinejoin="round" />
                  ))}
                  {data.length <= 35 &&
                    data.map((row, i) => {
                      const v = convertVal(row, isMin)
                      if (v === null) return null
                      return (
                        <circle
                          key={`${row.date}-${isMin}`}
                          cx={x(i)}
                          cy={y(v)}
                          r="2.8"
                          fill="var(--color-panel)"
                          stroke={color}
                          strokeWidth="1.5"
                        />
                      )
                    })}
                </g>
              )
            })}

        {data.map((row, i) => {
          const show = data.length <= 7 || i % Math.ceil(data.length / 6) === 0 || i === data.length - 1
          if (!show) return null
          return (
            <text
              key={`lbl-${row.date}`}
              x={x(i)}
              y="168"
              textAnchor="middle"
              fill="currentColor"
              className={`${i !== 0 && i !== Math.floor(data.length / 2) && i !== data.length - 1 ? 'hidden md:block' : ''} text-[20px] md:text-[12px]`}
            >
              {formatDay(parseDay(row.date))}
            </text>
          )
        })}

        {index !== null && selected && (
          <line x1={x(index)} x2={x(index)} y1="10" y2="145" stroke={chartColors[mode]} strokeDasharray="3 3" />
        )}
      </svg>

      <div className="absolute inset-y-0 left-[5.8%] right-[1%] flex items-start">
        {data.map((row, i) => (
          <button
            key={row.date}
            type="button"
            aria-label={`${row.date}, ${row.forecast ? 'forecast' : 'historical'}, ${formatVal(convertVal(row))}${mode === 'temperature' ? ` max, ${formatVal(convertVal(row, true))} min` : ''}`}
            onMouseEnter={() => setIndex(i)}
            onFocus={() => setIndex(i)}
            onBlur={() => setIndex(null)}
            onClick={() => setIndex(i)}
            className="h-[82%] min-w-0 flex-1 rounded focus-visible:outline-brand"
          />
        ))}
      </div>

      {index !== null && selected && (
        <div
          role="status"
          className="pointer-events-none absolute top-0 z-10 rounded-lg border border-line bg-panel px-3 py-2 text-sm shadow-panel"
          style={{ left: `clamp(0px, ${x(index) / 6.6 - 14}%, calc(100% - 10.5rem))` }}
        >
          <strong>
            {formatDay(parseDay(selected.date))} · {formatVal(convertVal(selected))}
          </strong>
          <br />
          <span className="text-muted">
            {selected.forecast ? 'Open-Meteo forecast' : 'Historical record'}
            {mode === 'temperature' ? ` · min ${formatVal(convertVal(selected, true))}` : ''}
          </span>
        </div>
      )}

      <div className="mt-1 flex flex-wrap gap-x-4 gap-y-1 text-sm text-muted">
        {mode === 'temperature' ? (
          <>
            <Legend color="#347557">Max temp</Legend>
            <Legend color="#6b9fc4">Min temp</Legend>
          </>
        ) : (
          <Legend color={chartColors[mode]}>{mode === 'rainfall' ? 'Daily rainfall' : 'Relative humidity'}</Legend>
        )}
        {boundary >= 0 && <Legend color="#8da593" dash>Forecast</Legend>}
      </div>
    </div>
  )
}
