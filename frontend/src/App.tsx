import { useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { apiBase, request, type Endpoint } from './api'
import { SUPPORTED_CROPS, VALID_WATER_SOURCES, v1Api, v2Api, type HealthResponse, type QueryParams } from './lib/api'
import { useAuth } from './contexts/AuthContext'
import { useWorkspace } from './contexts/WorkspaceContext'
import { useResolvedCoords, type ResolvedCoords } from './lib/liveData'
import { toLgdDistrictName } from './lib/locations'
import { AuthModal } from './components/AuthModal'
import { DashboardPage } from './pages/DashboardPage'
import { FarmAnalysisPage } from './pages/FarmAnalysisPage'
import { WeatherIntelligencePage } from './pages/WeatherIntelligencePage'
import { CropCalendarPage } from './pages/CropCalendarPage'
import { RiskAssessmentPage } from './pages/RiskAssessmentPage'
import { AlertsAdvisoriesPage } from './pages/AlertsAdvisoriesPage'
import { RecommendationsPage } from './pages/RecommendationsPage'
import { ModelExplainabilityPage } from './pages/ModelExplainabilityPage'
import { DataSourcesPage } from './pages/DataSourcesPage'
import { SettingsPage } from './pages/SettingsPage'
import { dateKey, districts, formatDay, getStages, sampleWeather, seasons, type Context } from './demo'
import { readForecastIssue, readVillages, severities, timeLabel, types, useAlertFeed, type InboxItem, type NotificationType } from './feeds'
import { farmPlace, irrigationVolume, laterSowing, sameFarm, scenarioData, simulatePlan, startPlan, type Scenario, type SeasonPlan } from './planning'

function resolveCoords(context: Context): { latitude: number; longitude: number } | null {
  const lat = Number(context.latitude)
  const lon = Number(context.longitude)
  if (context.latitude && context.longitude && Number.isFinite(lat) && Number.isFinite(lon)) {
    return { latitude: lat, longitude: lon }
  }
  const ref = districts.find(d => d.name.toLowerCase() === context.district.toLowerCase())
  if (ref) return { latitude: Number(ref.lat), longitude: Number(ref.lon) }
  return null
}

function buildInspectorQuery(endpoint: Endpoint, context: Context | undefined, resolvedCoords: ResolvedCoords | null): QueryParams {
  if (!context) return {}
  if (endpoint === '/' || endpoint === '/health' || endpoint === '/districts' || endpoint === '/villages' || endpoint === '/ml/models') return {}
  if (endpoint === '/crop-varieties') return { crop: context.crop }
  if (endpoint === '/location') return { place: context.village ? `${context.village}, ${context.district}` : context.district }
  if (endpoint === '/analyze') {
    const acreageNum = context.acreage && Number.isFinite(Number(context.acreage)) && Number(context.acreage) > 0 ? Number(context.acreage) : undefined
    const waterValid = context.water && context.water !== 'Not specified' ? context.water : undefined
    return { place: context.district, crop: context.crop, sowing_date: context.sowing, acreage: acreageNum, water_source: waterValid }
  }
  const coords = resolvedCoords ?? resolveCoords(context)
  if (!coords) return {}
  if (endpoint === '/weather' || endpoint === '/weather/historical' || endpoint === '/weather/forecast' || endpoint === '/dry-spells') {
    return { latitude: coords.latitude, longitude: coords.longitude }
  }
  if (endpoint === '/ml/predict-risk') {
    return { latitude: coords.latitude, longitude: coords.longitude, target: 'dry_spell_14d' }
  }
  if (endpoint === '/crop-stages' || endpoint === '/alerts' || endpoint === '/risk' || endpoint === '/hybrid-risk' || endpoint === '/recommendations') {
    return { latitude: coords.latitude, longitude: coords.longitude, crop: context.crop, sowing_date: context.sowing }
  }
  return { latitude: coords.latitude, longitude: coords.longitude }
}

const icons: Record<string, ReactNode> = {
  logo: <><path d="M12 22s8-3.8 8-11V5l-8-3-8 3v6c0 7.2 8 11 8 11Z"/><path d="M8 14c0-4 3-6 8-6 0 4-2 7-6 7m-2 2 5-6"/></>,
  home: <><rect x="3" y="3" width="7" height="8" rx="1"/><rect x="14" y="3" width="7" height="5" rx="1"/><rect x="14" y="12" width="7" height="9" rx="1"/><rect x="3" y="15" width="7" height="6" rx="1"/></>,
  sprout: <><path d="M12 22v-8m0 2C6 16 3 13 3 8c5 0 9 3 9 8Zm0-4c0-5 3-8 9-8 0 5-4 8-9 8Z"/></>,
  cloud: <><path d="M7 17a4 4 0 1 1 1-7.9A6 6 0 0 1 19 11a3 3 0 0 1-1 6Z"/><path d="M3 4h4m-2-2v4"/></>,
  calendar: <><rect x="3" y="5" width="18" height="16" rx="2"/><path d="M3 10h18M8 3v4m8-4v4m-8 8h2m4 0h2"/></>,
  shield: <><path d="M12 22s7-3.5 7-10V5l-7-3-7 3v7c0 6.5 7 10 7 10Z"/><path d="M12 8v4m0 4h.01"/></>,
  bell: <><path d="M18 8a6 6 0 0 0-12 0c0 7-3 7-3 9h18c0-2-3-2-3-9m-8 12a2 2 0 0 0 4 0"/></>,
  bulb: <><path d="M9 18h6m-5 4h4m-5-7c0-2-3-3-3-7a6 6 0 0 1 12 0c0 4-3 5-3 7Z"/></>,
  brain: <><path d="M12 5a3 3 0 0 0-5.7-1.3A4 4 0 0 0 4 10a4 4 0 0 0 2 7 3 3 0 0 0 6 0V5Zm0 0a3 3 0 0 1 5.7-1.3A4 4 0 0 1 20 10a4 4 0 0 1-2 7 3 3 0 0 1-6 0m-8-7h4m8 0h4m-8 4h4"/></>,
  database: <><ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v14c0 4 16 4 16 0V5M4 12c0 4 16 4 16 0"/></>,
  settings: <><circle cx="12" cy="12" r="3"/><path d="m10 3-1 3-3 1-3 3 2 2-1 3 2 3 4-1 2 4 3-1 1-3 4-1 1-4-3-2V6l-3-2-3 2Z"/></>,
  pin: <><path d="M20 10c0 6-8 12-8 12S4 16 4 10a8 8 0 1 1 16 0Z"/><circle cx="12" cy="10" r="2.5"/></>,
  arrow: <path d="M4 12h15m-6-6 6 6-6 6"/>, down: <path d="m6 9 6 6 6-6"/>, right: <path d="m9 6 6 6-6 6"/>,
  drop: <path d="M12 3c2 4 7 8 7 12a7 7 0 1 1-14 0c0-4 5-8 7-12Z"/>,
  rain: <><path d="M7 15a4 4 0 1 1 1-7.9A6 6 0 0 1 19 9a3 3 0 0 1-1 6M8 18l-1 3m6-3-1 3m6-3-1 3"/></>,
  sun: <><circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19m0-14-1.5 1.5m-11 11L5 19"/></>,
  wind: <path d="M2 8h13a3 3 0 1 0-3-3M2 12h17a3 3 0 1 1-3 3M2 16h7a3 3 0 1 1-3 3"/>,
  flask: <><path d="M9 3h6m-5 0v7l-5 8a2 2 0 0 0 2 3h10a2 2 0 0 0 2-3l-5-8V3M8 15h8"/></>,
  info: <><circle cx="12" cy="12" r="9"/><path d="M12 11v5m0-8h.01"/></>,
  more: <><circle cx="5" cy="12" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/></>,
  close: <path d="m6 6 12 12M18 6 6 18"/>, check: <path d="m5 12 4 4L19 6"/>,
  layers: <><path d="m12 3 10 5-10 5L2 8l10-5Zm-10 9 10 5 10-5m-20 4 10 5 10-5"/></>,
  filter: <path d="M3 6h18M6 12h12m-9 6h6"/>,
  chart: <><path d="M3 4v16h18M7 14l4-4 4 2 5-6"/></>,
  clock: <><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></>,
}
function Icon({ name, size = 20, className = '' }: { name: string; size?: number; className?: string }) {
  return <svg className={`shrink-0 ${className}`} width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.65" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">{icons[name] ?? icons.info}</svg>
}

const pages = [
  {id:'dashboard', title:'Dashboard', icon:'home', group:'Overview', short:'Home'},
  {id:'analysis', title:'Farm Analysis', icon:'sprout', group:'Farm intelligence', short:'Analyze'},
  {id:'weather', title:'Weather Intelligence', icon:'cloud', group:'Farm intelligence', short:'Weather'},
  {id:'calendar', title:'Crop Calendar', icon:'calendar', group:'Farm intelligence'},
  {id:'risk', title:'Risk Assessment', icon:'shield', group:'Farm intelligence'},
  {id:'alerts', title:'Alerts & Advisories', icon:'bell', group:'Decision support', short:'Alerts'},
  {id:'recommendations', title:'Recommendations', icon:'bulb', group:'Decision support'},
  {id:'models', title:'Model Explainability', icon:'brain', group:'Insights'},
  {id:'sources', title:'Data & Sources', icon:'database', group:'System'},
  {id:'settings', title:'Settings', icon:'settings', group:'System'},
]
const pageFromHash = () => pages.find(p => `#${p.id}` === window.location.hash)?.id ?? 'dashboard'
const getGreeting = (now: Date) => now.getHours() < 12 ? 'Good morning' : now.getHours() < 17 ? 'Good afternoon' : 'Good evening'
const panel = 'rounded-2xl border border-line bg-panel shadow-panel min-w-0'
const field = 'min-h-11 w-full min-w-0 rounded-lg border border-line bg-panel px-3 text-sm text-ink hover:border-brand focus-visible:outline-brand'
const button = 'inline-flex min-h-11 items-center justify-center gap-2 rounded-lg px-3.5 text-sm font-semibold transition-colors'
const primary = `${button} bg-forest text-white hover:bg-[#285c49]`
const quiet = `${button} border border-line bg-panel text-ink hover:bg-sage`
const pillStyles: Record<string, string> = {
  green:'bg-sage text-brand', amber:'bg-[#fff1da] text-[#75470b]', blue:'bg-[#e8f1fa] text-[#315774]',
  red:'bg-[#fbe8e4] text-[#8b382e]', neutral:'bg-subtle text-muted',
}
function Badge({ children, tone = 'neutral' }: { children: ReactNode; tone?: string }) {
  return <span className={`inline-flex max-w-full items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-semibold ${pillStyles[tone]}`}>{children}</span>
}
function Panel({children, className = ''}: {children: ReactNode; className?: string}) {
  return <section className={`${panel} ${className}`}>{children}</section>
}
function Title({title, description, action}: {title: string; description?: string; action?: ReactNode}) {
  return <div className="flex flex-wrap items-start justify-between gap-2"><div><h2 className="font-heading text-[19px] font-extrabold tracking-[-.025em]">{title}</h2>{description && <p className="mt-1 text-sm text-muted">{description}</p>}</div>{action}</div>
}
function Empty({title, text, icon = 'info', action}: {title: string; text: string; icon?: string; action?: ReactNode}) {
  return <div className="rounded-xl border border-dashed border-line bg-subtle px-5 py-7 text-center"><span className="mx-auto inline-flex rounded-xl border border-line bg-panel p-3 text-brand"><Icon name={icon}/></span><h3 className="mt-3 font-heading text-base font-extrabold">{title}</h3><p className="mx-auto mt-1 max-w-lg text-sm leading-6 text-muted">{text}</p>{action && <div className="mt-3">{action}</div>}</div>
}
function Notice({children}: {children: ReactNode}) {
  return <div className="flex items-start gap-3 rounded-xl border border-line bg-subtle p-4 text-sm leading-6 text-muted"><Icon name="info" size={19} className="mt-0.5 text-brand"/><div>{children}</div></div>
}
function Select({label, value, options, onChange}: {label: string; value: string; options: string[]; onChange: (value: string) => void}) {
  return <label className="grid min-w-0 gap-1.5 text-sm font-semibold">{label}<select className={field} value={value} onChange={e => onChange(e.target.value)}>{options.map(option => <option key={option}>{option}</option>)}</select></label>
}
function Modal({title, children, close}: {title: string; children: ReactNode; close: () => void}) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => { ref.current?.showModal() }, [])
  return <dialog ref={ref} onClose={close} onClick={e => { if (e.target === e.currentTarget) close() }} aria-label={title} className="fixed inset-0 m-auto max-h-[85dvh] w-[calc(100%-2rem)] max-w-lg overflow-auto rounded-2xl border border-line bg-panel p-5 text-ink shadow-xl backdrop:bg-[#102b25]/55"><div className="mb-3 flex items-center justify-between gap-4"><h2 className="font-heading text-xl font-extrabold">{title}</h2><button className={quiet} onClick={close} aria-label="Close dialog"><Icon name="close" size={18}/></button></div>{children}</dialog>
}
function FarmContext({context, update, now, compact = false}: {context: Context; update: (value: Partial<Context>) => void; now: Date; compact?: boolean}) {
  const { districtOptions } = useWorkspace()
  const entries = [
    { key: 'district' as const, label: 'District', icon: 'pin', options: districtOptions },
    { key: 'crop' as const, label: 'Crop', icon: 'sprout', options: [...SUPPORTED_CROPS] },
    { key: 'season' as const, label: 'Season', icon: 'calendar', options: seasons },
  ]
  return <div className={`${panel} grid grid-cols-3 items-center gap-0 p-1.5 sm:px-3 lg:grid-cols-[auto_repeat(3,minmax(0,1fr))_auto]`}>
    <div className="hidden items-center gap-2.5 border-r border-line px-3 pr-5 lg:flex"><span className="grid size-9 place-items-center rounded-lg bg-sage text-brand"><Icon name="layers" size={17}/></span><span className="text-sm font-bold">Farm context</span></div>
    {entries.map(entry => <label key={entry.key} className="group relative flex min-h-12 min-w-0 cursor-pointer items-center gap-2 border-r border-line px-2 last-of-type:border-r-0 sm:px-3 lg:px-5">
      <Icon name={entry.icon} size={17} className="hidden text-brand sm:block"/>
      <span className="grid min-w-0 flex-1 gap-0.5"><span className="text-xs font-semibold text-muted">{entry.label}</span><span className="truncate text-sm font-bold">{context[entry.key]}{entry.key === 'season' ? ` ${now.getFullYear()}` : ''}</span></span><Icon name="down" size={13} className="text-muted"/>
      <select aria-label={entry.label} value={context[entry.key]} onChange={e => update({[entry.key]: e.target.value})} className="absolute inset-0 size-full opacity-0"><>{entry.options.map(value => <option key={value} value={value}>{value}{entry.key === 'season' ? ` ${now.getFullYear()}` : ''}</option>)}</></select>
      <span className="pointer-events-none absolute inset-0 hidden rounded-md border-2 border-brand group-focus-within:block"/>
    </label>)}
    <div className="hidden border-l border-line px-3 lg:block">{compact ? <Badge tone="green">Telangana, IN</Badge> : <a className="flex min-h-11 items-center gap-1.5 px-1 text-sm font-semibold text-brand hover:underline" href="#analysis">Edit farm <Icon name="right" size={15}/></a>}</div>
  </div>
}

type Weather = ReturnType<typeof sampleWeather>
type ChartMode = 'temperature' | 'rainfall' | 'humidity'
const chartColors = { temperature: '#347557', rainfall: '#6b9fc4', humidity: '#477e75' }
function WeatherChart({data, mode, imperial}: {data: Weather; mode: ChartMode; imperial: boolean}) {
  const [index, setIndex] = useState<number | null>(null)
  const value = (row: Weather[number], min = false) => mode === 'temperature' ? imperial ? Math.round((min ? row.min : row.max) * 1.8 + 32) : min ? row.min : row.max : mode === 'rainfall' ? imperial ? row.rain / 25.4 : row.rain : row.humidity
  const bounds = mode === 'temperature' ? imperial ? [60, 100, 10] : [15, 40, 5] : mode === 'rainfall' ? imperial ? [0, 1, .25] : [0, 24, 6] : [50, 90, 10]
  const unit = mode === 'temperature' ? imperial ? '°F' : '°C' : mode === 'rainfall' ? imperial ? ' in' : ' mm' : '%'
  const display = (n: number) => `${mode === 'rainfall' && imperial ? n.toFixed(2) : n}${unit}`
  const x = (i: number) => 49 + i * (588 / (data.length - 1))
  const y = (n: number) => 144 - 127 * (n - bounds[0]) / (bounds[1] - bounds[0])
  const ticks = Array.from({length: Math.round((bounds[1] - bounds[0])/bounds[2]) + 1}, (_, i) => bounds[0] + bounds[2] * i)
  const boundary = data.findIndex(d => d.forecast)
  const split = boundary > 0 ? (x(boundary) + x(boundary - 1)) / 2 : 654
  const points = (rows: Weather, offset: number, min = false) => rows.map((row, i) => `${x(i + offset)},${y(value(row,min))}`).join(' ')
  const selected = index === null ? null : data[index]
  return <div className="relative mt-3" onMouseLeave={() => setIndex(null)}>
    <svg viewBox="0 0 660 177" role="img" aria-label={`Illustrative ${mode} chart; ${data.length} days, with sample past and forecast periods`} className="block min-h-36 w-full overflow-visible text-muted">
      <rect x={split} y={9} width={653-split} height="135" rx="4" fill="var(--color-subtle)"/>
      {ticks.map((t,i) => <g key={t}><text x="0" y={y(t) + 4} fill="currentColor" className={`${i%2===1?'hidden md:block':''} text-[23px] md:text-[13px]`}>{t}{mode==='temperature' ? '°' : mode==='humidity' ? '%' : ''}</text><line x1="39" x2="653" y1={y(t)} y2={y(t)} stroke="var(--color-line)" strokeDasharray={t === bounds[0] ? undefined : '4 4'}/></g>)}
      <line x1={split} x2={split} y1="10" y2="145" stroke="#90a790" strokeDasharray="4 4"/>
      {mode === 'rainfall' ? data.map((row, i) => <rect key={i} x={x(i)-Math.min(13,220/data.length)} y={y(value(row))} width={Math.min(26,440/data.length)} height={144-y(value(row))} rx="3" fill={row.forecast ? '#9ebdd3' : chartColors.rainfall}/>) : <>
        <polygon points={`${x(0)},144 ${points(data,0)} ${x(data.length-1)},144`} fill={chartColors[mode]} fillOpacity=".075"/>
        {(mode === 'temperature' ? [false,true] : [false]).map(min => {
          const histRows = boundary === -1 ? data : boundary === 0 ? [] : data.slice(0, boundary)
          const fcstRows = boundary === -1 ? [] : boundary === 0 ? data : data.slice(boundary - 1)
          const fcstOffset = boundary > 0 ? boundary - 1 : 0
          return <g key={String(min)}>
            {histRows.length > 1 && <polyline points={points(histRows, 0, min)} fill="none" stroke={min ? '#6b9fc4' : chartColors[mode]} strokeWidth="2.5" strokeLinejoin="round"/>}
            {fcstRows.length > 1 && <polyline points={points(fcstRows, fcstOffset, min)} fill="none" stroke={min ? '#6b9fc4' : chartColors[mode]} strokeWidth="2.5" strokeDasharray="5 5" strokeLinejoin="round"/>}
            {data.map((row,i) => <circle key={i} cx={x(i)} cy={y(value(row,min))} r="3" fill="var(--color-panel)" stroke={min ? '#6b9fc4' : chartColors[mode]} strokeWidth="1.6"/>)}
          </g>
        })}
      </>}
      {data.map((row, i) => (data.length <= 7 || i % Math.ceil(data.length/7) === 0 || i === data.length-1) && <text key={i} x={x(i)} y="168" textAnchor="middle" fill="currentColor" className={`${i!==0 && i!==Math.floor(data.length/2) && i!==data.length-1?'hidden md:block':''} text-[23px] md:text-[13px]`}>{formatDay(row.date)}</text>)}
      {index !== null && selected && <line x1={x(index)} x2={x(index)} y1="10" y2="145" stroke={chartColors[mode]} strokeDasharray="3 3"/>}
    </svg>
    <div className="absolute inset-y-0 left-[5.8%] right-[1%] flex items-start">
      {data.map((row, i) => <button key={i} aria-label={`${formatDay(row.date)}, ${row.forecast ? 'sample forecast' : 'sample history'}, ${display(value(row))}${mode === 'temperature' ? ` maximum, ${display(value(row,true))} minimum` : ''}`} onMouseEnter={() => setIndex(i)} onFocus={() => setIndex(i)} onBlur={() => setIndex(null)} onClick={() => setIndex(i)} className="h-[82%] min-w-0 flex-1 rounded focus-visible:outline-brand"/>)}
    </div>
    {index !== null && selected && <div role="status" className="pointer-events-none absolute top-0 z-10 rounded-lg border border-line bg-panel px-3 py-2 text-sm shadow-panel" style={{left:`clamp(0px, ${x(index)/6.6-14}%, calc(100% - 9.5rem))`}}><strong>{formatDay(selected.date)} · {display(value(selected))}</strong><br/><span className="text-muted">{selected.forecast ? 'Sample forecast' : 'Sample history'}{mode === 'temperature' ? ` · min ${display(value(selected,true))}` : ''}</span></div>}
  </div>
}
function WeatherPanel({data, imperial, dashboard = false, initial = 'temperature'}: {data: Weather; imperial: boolean; dashboard?: boolean; initial?: ChartMode}) {
  const [mode, setMode] = useState<ChartMode>(initial)
  return <Panel className="p-4 sm:p-5"><Title title={dashboard ? 'Weather overview' : `${mode[0].toUpperCase()}${mode.slice(1)} trends`} description={dashboard ? 'Recent conditions and the near-term outlook' : 'Sample historical and forecast series'} action={dashboard && <a href="#weather" className="inline-flex min-h-11 items-center gap-1 px-1 text-sm font-semibold text-brand hover:underline">View weather <Icon name="arrow" size={15}/></a>}/>
    <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
      <div className="inline-flex rounded-lg bg-subtle p-0.5" aria-label="Weather metric">{(['temperature','rainfall','humidity'] as const).map(metric => <button key={metric} aria-pressed={mode===metric} onClick={() => setMode(metric)} className={`min-h-11 rounded-md px-2 text-sm font-semibold capitalize sm:px-3 ${mode===metric ? 'bg-panel text-brand shadow-panel' : 'text-muted hover:text-ink'}`}>{metric}</button>)}</div>
      <Badge tone="neutral">Demo data</Badge>
    </div>
    <WeatherChart key={`${mode}-${data.length}`} data={data} mode={mode} imperial={imperial}/>
    <div className="mt-1 flex flex-wrap gap-x-4 gap-y-1 text-sm text-muted">
      {mode === 'temperature' ? <><Legend color="#347557">Max temp</Legend><Legend color="#6b9fc4">Min temp</Legend></> : <Legend color={chartColors[mode]}>{mode === 'rainfall' ? 'Daily rainfall' : 'Relative humidity'}</Legend>}
      <Legend color="#8da593" dash>Sample forecast</Legend>
    </div>
  </Panel>
}
function Legend({color, children, dash = false}: {color: string; children: ReactNode; dash?: boolean}) {
  return <span className="inline-flex items-center gap-1.5"><span className={dash ? 'w-4 border-t-2 border-dashed' : 'size-2.5 rounded-full'} style={dash ? {borderColor:color} : {background:color}}/>{children}</span>
}
function Signals({weather}: {weather: Weather}) {
  const upcoming = weather.filter(d=>d.forecast)
  const warm = upcoming.filter(d=>d.max>=33).length
  const wet = upcoming.filter(d=>d.max<33 && d.rain>=10).length
  const total = upcoming.length
  const other = total-warm-wet
  const colors = ['#d9a251','#7aa8c8','#80a486']
  const series = [{label:'Warmer days', count:warm},{label:'Wetter days',count:wet},{label:'Other days',count:other}]
  return <Panel className="p-4 sm:p-5"><Title title="Seasonal risk overview" description="Sample outlook, not model probabilities"/>
    <div className="relative mx-auto my-3 grid size-[128px] place-items-center rounded-full" style={{background:`conic-gradient(${colors[0]} 0 ${warm/total*100}%, ${colors[1]} ${warm/total*100}% ${(warm+wet)/total*100}%, ${colors[2]} ${(warm+wet)/total*100}% 100%)`}}>
      <div className="grid size-[100px] place-content-center rounded-full bg-panel text-center"><strong className="font-heading text-[28px] leading-none">{total}</strong><span className="mt-1 text-xs font-semibold text-muted">sample days</span></div>
    </div>
    <div className="grid gap-2 text-sm">{series.map((s,i) => <div key={s.label} className="flex justify-between gap-3"><Legend color={colors[i]}>{s.label}</Legend><strong>{s.count}</strong></div>)}</div>
    <a href="#risk" className="mt-2 flex min-h-11 items-center gap-1.5 border-t border-line text-sm font-semibold text-brand hover:underline">Explore risk assessment <Icon name="arrow" size={15}/></a>
  </Panel>
}
function Timeline({context, now}: {context: Context; now: Date}) {
  const points = getStages(context, now)
  return <ol className="mt-5 grid gap-2 sm:grid-cols-5">{points.map((item, i) => <li key={item.name} className={`relative flex items-center gap-3 rounded-lg border p-2.5 sm:block ${item.status === 'Current' ? 'border-brand bg-sage' : 'border-line bg-panel'}`}>
    <span className={`grid size-8 shrink-0 place-items-center rounded-full text-sm font-bold ${item.status === 'Current' ? 'bg-forest text-white' : 'bg-subtle text-brand'}`}>{item.status === 'Complete' ? <Icon name="check" size={15}/> : i+1}</span><div className="min-w-0 sm:mt-2"><strong className="block text-sm break-words">{item.name}</strong><span className="block text-xs font-medium text-muted">{formatDay(item.startDate)} – {formatDay(item.endDate)}</span></div>{item.status === 'Current' && <span className="ms-auto shrink-0 text-xs font-bold text-brand sm:mt-2 sm:block">Current</span>}</li>)}</ol>
}
function Dashboard({context, update, now, imperial, status, demo, alerts, seasonPlan}: {context: Context; update: (v: Partial<Context>) => void; now: Date; imperial: boolean; status: string; demo: boolean; alerts: InboxItem[]; seasonPlan: ReactNode}) {
  const weather = sampleWeather(context.district, now)
  const today = weather[3]
  const cards = [
    {title:'Weather risk', value: demo ? today.rain >= 15 ? 'Moderate' : 'Low' : '—', sub: demo ? 'Illustrative field conditions' : 'Awaiting verified risk data', icon:'shield', tone:'amber', tag:demo ? 'Demo' : '', href:'#risk'},
    {title:'Dry spell probability', value:'—', sub:'14-day model horizon', icon:'sun', tone:'amber', tag:'ML unavailable', href:'#risk'},
    {title:'Excess rain probability', value:'—', sub:'14-day model horizon', icon:'rain', tone:'blue', tag:'ML unavailable', href:'#risk'},
    {title:'Active alerts', value:alerts.length ? String(alerts.length).padStart(2,'0') : '—', sub:alerts.length ? 'From the connected alert feed' : 'No verified alerts displayed', icon:'bell', tone:'green', tag:'', href:'#alerts'},
  ]
  return <div className="grid gap-5">
    <section className="relative isolate flex min-h-[232px] items-center overflow-hidden rounded-2xl bg-[#102b25] px-5 py-6 text-white sm:px-8 xl:px-9">
      <img src="/seasonshield-field.webp" alt="" onError={e => {e.currentTarget.hidden=true}} className="absolute inset-0 -z-20 size-full object-cover object-[center_55%]"/>
      <div className="absolute inset-0 -z-10 bg-gradient-to-r from-[#09271f] via-[#102b25]/70 to-[#102b25]/15"/>
      <div className="relative">
        <div className="mb-3 inline-flex items-center gap-2 rounded-full border border-[#b6d96c]/35 bg-[#102b25]/70 px-2.5 py-1 text-xs font-semibold tracking-[.12em] text-[#dcf3ae] uppercase"><span className="size-1.5 rounded-full bg-lime"/> {getGreeting(now)}</div>
        <h1 className="max-w-[520px] font-heading text-[36px] leading-[1.06] font-extrabold tracking-[-.055em] sm:text-[46px] xl:text-[51px]">Your season, understood.</h1>
        <p className="mt-2 max-w-[455px] text-sm leading-6 text-[#edf3eb]">Beat the bad season before it hits. Compare your options and adapt your farm plan as conditions change.</p>
        <a href="#analysis" className={`${button} mt-4 bg-lime text-[#14281d] hover:bg-[#c9e691]`}>Analyze a farm <Icon name="arrow" size={17}/></a>
      </div>
      <div className="absolute right-5 bottom-5 hidden items-center gap-1.5 rounded-lg border border-white/35 bg-[#102b25]/90 px-3 py-2 text-xs font-semibold text-white md:flex"><Icon name="pin" size={14}/> Telangana, India</div>
    </section>
    <FarmContext context={context} update={update} now={now}/>
    <section className="grid gap-2.5">
      <div className="flex flex-wrap items-center justify-between gap-2"><div><h2 className="font-heading text-[22px] font-extrabold tracking-[-.035em]">Season at a glance</h2><p className="mt-0.5 text-sm text-muted">A snapshot of conditions for {context.crop.toLowerCase()} in {context.district}.</p></div><Badge tone={demo ? 'amber' : 'green'}><Icon name={demo ? 'flask' : 'database'} size={13}/>{demo ? 'Demo data' : 'FastAPI connected'}</Badge></div>
      <div className="grid grid-cols-2 gap-2.5 xl:grid-cols-4 xl:gap-4">{cards.map(card => <a href={card.href} key={card.title} className={`${panel} group p-3 transition-colors hover:border-brand sm:p-4`}>
        <div className="flex min-h-8 flex-wrap items-center justify-between gap-1.5"><span className={`grid size-9 place-items-center rounded-lg ${pillStyles[card.tone]}`}><Icon name={card.icon} size={18}/></span>{card.tag && <Badge tone={card.tag === 'Demo' ? 'neutral' : 'blue'}>{card.tag}</Badge>}</div>
        <h3 className="mt-2.5 text-sm font-semibold text-muted">{card.title}</h3><p className={`mt-0.5 font-heading text-[26px] leading-tight font-extrabold tracking-[-.035em] ${card.value === 'Moderate' ? 'text-[#93570c] [html:has([data-theme=dark])_&]:text-[#f5bc69]' : ''}`}>{card.value}</p><p className="mt-1 text-sm leading-5 text-muted">{card.sub}</p>
      </a>)}</div>
    </section>
    {seasonPlan}
    <div className="grid min-w-0 gap-4 md:grid-cols-[minmax(0,1.7fr)_minmax(0,1fr)]">
      {demo ? <><WeatherPanel data={weather} imperial={imperial} dashboard/><Signals weather={weather}/></> : <Panel className="p-5 md:col-span-2"><Empty title="Weather and risk charts are unavailable" text="The service is reachable. Verified weather and risk response mappings are required before live values can be plotted."/></Panel>}
      <Panel className="p-4 sm:p-5"><Title title="Crop stage timeline" description={demo ? `Illustrative ${context.crop.toLowerCase()} growth stages` : 'Verified crop stages'} action={<a href="#calendar" className="inline-flex min-h-11 items-center gap-1 text-sm font-semibold text-brand hover:underline">Calendar <Icon name="arrow" size={15}/></a>}/>{demo ? <Timeline context={context} now={now}/> : <Empty title="Crop stages not available" text="No verified crop-stage records are displayed."/>}</Panel>
      <Panel className="p-4 sm:p-5"><Title title="Recent alerts" description="Weather notices from FastAPI" action={<a href="#alerts" className="inline-flex min-h-11 items-center text-sm font-semibold text-brand hover:underline">View all</a>}/><div className="mt-2 divide-y divide-line">{alerts.slice(0,3).map(alert => <a className="flex min-h-11 items-center gap-2 py-2 text-sm hover:text-brand" key={alert.id} href="#alerts"><Icon name="bell" size={17} className="text-brand"/><span className="min-w-0 flex-1 font-semibold break-words">{alert.title}</span><Badge tone={severityTone[alert.severity]}>{alert.severity}</Badge></a>)}{!alerts.length && <p className="py-3 text-sm text-muted">No verified alerts to display.</p>}</div></Panel>
      <Panel className="p-4 sm:p-5"><Title title="Quick actions"/><div className="mt-3 grid grid-cols-2 gap-2">{[pages[1],pages[2],pages[3],pages[6]].map(p => <a className={`${quiet} justify-start text-left`} key={p.id} href={`#${p.id}`}><Icon name={p.icon} size={17}/>{p.title}</a>)}</div></Panel>
      <Panel className="p-4 sm:p-5"><Title title="Data freshness" description={status}/><p className="mt-3 text-sm leading-6 text-muted">{demo ? 'Sample historical and forecast data are dated relative to today. No observed or model-predicted values have been retrieved.' : 'Last dataset update is not verified.'} <a className="font-semibold text-brand underline" href="#sources">Data & sources</a></p></Panel>
    </div>
  </div>
}

function ApiInspector({endpoints, context, resolvedCoords}: {endpoints: Endpoint[]; context?: Context; resolvedCoords?: ResolvedCoords | null}) {
  const [endpoint, setEndpoint] = useState(endpoints[0])
  const [state, setState] = useState<{ loading?: boolean; error?: string; data?: unknown }>({})
  if (!apiBase) return null
  async function load() {
    setState({loading:true})
    try {
      const data = await request(endpoint, buildInspectorQuery(endpoint, context, resolvedCoords ?? null))
      setState({data})
    } catch (e) { setState({error:e instanceof Error ? e.message : 'Request failed.'}) }
  }
  return <details className={`${panel} px-4 py-1`}><summary className="min-h-11 content-center text-sm font-semibold text-brand">FastAPI response inspector</summary><div className="grid gap-3 pb-3"><p className="text-sm text-muted">Inspect the service response before mapping its verified fields to the interface.</p><div className="flex flex-wrap items-end gap-2"><Select label="Endpoint" value={endpoint} options={endpoints} onChange={value => {setEndpoint(value as Endpoint); setState({})}}/><button disabled={state.loading} onClick={load} className={primary}>{state.loading ? 'Requesting…' : 'Request data'}</button></div>{state.error && <p role="alert" className="text-sm text-ink">{state.error}</p>}{state.data !== undefined && <pre className="max-h-60 overflow-auto whitespace-pre-wrap break-all rounded-lg bg-subtle p-3 text-sm">{JSON.stringify(state.data,null,2)}</pre>}</div></details>
}
function Analysis({context, update, now, demo, notify, savePlan}: {context: Context; update: (value: Partial<Context>) => void; now: Date; demo: boolean; notify: (v:string) => void; savePlan:(farm:Context)=>void}) {
  const { districtOptions } = useWorkspace()
  const [draft, setDraft] = useState(context)
  const [step, setStep] = useState(0)
  const [acreage, setAcreage] = useState(context.acreage ?? '')
  const [water, setWater] = useState(context.water ?? 'Not specified')
  const coordinates = districts.find(d=>d.name.toLowerCase()===draft.district.toLowerCase()) ?? { name: draft.district, lat: '', lon: '', shift: 0 }
  const [lat, setLat] = useState(context.latitude ?? '')
  const [lon, setLon] = useState(context.longitude ?? '')
  const [villages,setVillages] = useState<{district:string; names:string[]; message:string}>({district:'',names:[],message:''})
  const [geo,setGeo] = useState('')
  const [result, setResult] = useState<{context: Context; data?: unknown; sample: boolean; acreage: string; water: string} | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const steps = ['Location', 'Crop & sowing', 'Farm details', 'Review']
  const villageFeed = villages.district===draft.district ? villages : null
  const isKnownDistrict = districtOptions.some(d=>d.toLowerCase()===draft.district.toLowerCase())
  useEffect(()=>{
    if (!apiBase || !isKnownDistrict) return
    const controller = new AbortController()
    v2Api.geo.villages({ district: toLgdDistrictName(draft.district), category: 'ALL', limit: 100 }, controller.signal)
      .then(data=>{const names=readVillages(data); if (!controller.signal.aborted) setVillages({district:draft.district,names,message:names.length?`${names.length} LGD village suggestions (showing up to 100). Choose one or enter a name.`:'No villages returned. Enter a name.'})})
      .catch(()=>{if (!controller.signal.aborted) setVillages({district:draft.district,names:[],message:'Village lookup unavailable. Enter a name to label your farm.'})})
    return ()=>controller.abort()
  },[draft.district, isKnownDistrict])
  function setLocation(value:string) {
    setDraft(v=>({...v,district:value,village:''}))
    setLat('');setLon('');setGeo('')
  }
  function locate() {
    if (!navigator.geolocation) {setGeo('Location is unavailable in this browser. Enter coordinates manually.');return}
    setGeo('Finding your device location…')
    const district = draft.district
    navigator.geolocation.getCurrentPosition(({coords})=>{
      if (district !== document.querySelector<HTMLInputElement>('#district-search')?.value) return
      setLat(coords.latitude.toFixed(6));setLon(coords.longitude.toFixed(6))
      setGeo(`Device location added (accuracy approximately ${Math.round(coords.accuracy)} m). Verify the farm is at this point.`)
    },()=>setGeo('Could not access device location. Enter coordinates manually.'),{enableHighAccuracy:true,timeout:10000})
  }
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const mobile = window.matchMedia('(max-width: 639px)').matches
    if ((!mobile || step === 0 || step === 3) && (!isKnownDistrict || ((lat || lon) && (!lat || !lon || !Number.isFinite(Number(lat)) || !Number.isFinite(Number(lon)) || Math.abs(Number(lat)) > 90 || Math.abs(Number(lon)) > 180)))) {setError('Choose a supported district. For a precise location, enter both valid coordinates.');setStep(0);return}
    if ((!mobile || step === 1 || step === 3) && !draft.sowing) {setError('Enter the sowing date.');setStep(1);return}
    if ((!mobile || step === 2 || step === 3) && acreage && (!Number.isFinite(Number(acreage)) || Number(acreage) < .01)) {setError('Enter acreage of at least 0.01, or leave it blank.');setStep(2);return}
    if (mobile && step < 3) {setError('');setStep(step+1);return}
    setLoading(true);setError('');setResult(null)
    const farm = {...draft,village:draft.village?.trim() || undefined,latitude:lat || undefined,longitude:lon || undefined,acreage,water}
    try {
      const parsedAcreage = acreage.trim() ? Number(acreage) : undefined
      const waterSource = water !== 'Not specified' ? water : undefined
      const data = demo ? undefined : await v1Api.analyze({place: farm.district, crop: farm.crop, sowing_date: farm.sowing, acreage: parsedAcreage, water_source: waterSource})
      setResult({context:farm,data,sample:demo,acreage,water})
      update(farm);savePlan(farm)
      notify(demo ? 'Demo analysis is ready' : 'FastAPI response received')
    } catch (e) { setError(e instanceof Error ? e.message : 'Could not run analysis.') }
    finally {setLoading(false)}
  }
  const section = (n:number) => `${step===n ? 'grid' : 'hidden'} gap-4 sm:grid`
  return <>
    <div className="grid min-w-0 items-start gap-4 md:grid-cols-[minmax(0,1.35fr)_minmax(0,.65fr)]">
      <Panel className="p-4 sm:p-6">
        <div className="mb-4 grid grid-cols-2 gap-1.5 sm:hidden" aria-label="Form progress">{steps.map((s,i)=><button key={s} type="button" disabled={i>step} onClick={()=>setStep(i)} aria-current={i===step?'step':undefined} className={`${button} justify-start px-2 ${i===step?'bg-sage text-brand':'bg-subtle text-muted'}`}>{i+1}. {s}</button>)}</div>
        <form noValidate onSubmit={submit} className="grid gap-5 sm:gap-6">
          <div className={section(0)}><Title title="1. Farm location" description="Choose a district, then add a village and exact farm coordinates if known."/>
            <label className="grid gap-1.5 text-sm font-semibold">Search district<input id="district-search" className={field} list="district-list" value={draft.district} onChange={e=>setLocation(e.target.value)} placeholder="Search Telangana districts" required/></label><datalist id="district-list">{districtOptions.map(d=><option key={d} value={d}/>)}</datalist>
            <Select label="Supported district" options={districtOptions} value={isKnownDistrict?draft.district:''} onChange={setLocation}/>
            <label className="grid gap-1.5 text-sm font-semibold">Village (optional)<input className={field} maxLength={100} list={villageFeed?.names.length?'village-list':undefined} value={draft.village ?? ''} onChange={e=>setDraft({...draft,village:e.target.value})} placeholder="Enter or choose a village"/><span className="font-normal text-muted">{villageFeed?.message ?? (apiBase?'Village suggestions depend on service coverage.':'Offline: village name is a farm label, not a verified weather location.')}</span></label>
            <datalist id="village-list">{villageFeed?.names.map(name=><option value={name} key={name}/>)}</datalist>
            <div className="grid grid-cols-2 gap-2">{[['Latitude',lat,setLat],['Longitude',lon,setLon]].map(([label,value,set])=><label key={String(label)} className="grid min-w-0 gap-1.5 text-sm font-semibold">{String(label)}<input type="number" step="any" value={String(value)} onChange={e=>(set as (v:string)=>void)(e.target.value)} className={field}/></label>)}</div>
            <div><button type="button" className={quiet} onClick={locate}><Icon name="pin" size={17}/> Use device location</button>{geo && <p role="status" className="mt-2 text-sm text-muted">{geo}</p>}</div>
          </div>
          <div className={section(1)}><Title title="2. Crop and sowing date"/><div className="grid gap-3 sm:grid-cols-2"><Select label="Crop" value={draft.crop} options={[...SUPPORTED_CROPS]} onChange={crop=>setDraft({...draft,crop})}/><label className="grid min-w-0 gap-1.5 text-sm font-semibold">Sowing date<input className={field} type="date" value={draft.sowing} required onChange={e=>setDraft({...draft,sowing:e.target.value})}/></label></div></div>
          <div className={section(2)}><Title title="3. Farm details" description="Optional details for your analysis."/><div className="grid gap-3 sm:grid-cols-2"><label className="grid gap-1.5 text-sm font-semibold">Acreage<input className={field} type="number" min="0.01" step="0.01" value={acreage} onChange={e=>setAcreage(e.target.value)} placeholder="e.g. 4.5"/></label><Select label="Water source" value={water} options={['Not specified',...VALID_WATER_SOURCES]} onChange={setWater}/></div><label className="flex min-h-11 items-center gap-3 text-sm font-semibold"><input type="checkbox" checked={!!draft.sharedWater} onChange={e=>setDraft({...draft,sharedWater:e.target.checked})} className="size-5 accent-[#285c49]"/> Plan with a shared water source</label></div>
          <div className={section(3)}><Title title="4. Review and analyze"/><Notice>{draft.crop} · {farmPlace(draft) || 'Select a district'} · Sowing: {draft.sowing || 'Not set'}{acreage && ` · ${acreage} acres`} · {water}</Notice></div>
          {error && <p role="alert" className="rounded-lg bg-[#fbe8e4] p-3 text-sm font-semibold text-[#8b382e]">{error}</p>}
          <div className="flex flex-wrap gap-2">{step > 0 && <button className={`${quiet} sm:hidden`} type="button" onClick={()=>setStep(step-1)}>Back</button>}<button className={`${primary} w-fit`} disabled={loading}>{loading ? 'Analyzing…' : <><span className="sm:hidden">{step===3?'Analyze my farm':'Continue'}</span><span className="hidden sm:inline">Analyze my farm</span><Icon name="arrow" size={17}/></>}</button></div>
        </form>
      </Panel>
      <Panel className="p-4 sm:p-5"><Title title="Selected location" description="Farm location and data coverage are separate."/><div className="mt-4 grid min-h-48 place-content-center rounded-xl border border-line bg-subtle p-4 text-center"><span className="mx-auto mb-3 grid size-12 place-items-center rounded-full bg-sage text-brand"><Icon name="pin" size={24}/></span><strong className="break-words">{farmPlace(draft) || 'No district selected'}</strong><span className="mt-1 text-sm text-muted">{lat && lon ? `Farm point: ${lat}°, ${lon}°` : `District reference: ${coordinates.lat}°, ${coordinates.lon}°`}</span><span className="mt-3 text-sm font-semibold text-brand">{lat && lon?'User-selected coordinates':draft.village?'Village label only':'District selection'}</span></div><p className="mt-3 text-sm leading-6 text-muted">{demo?'Demo weather remains district-level even when you select a village or a farm point.':'Village and farm-specific coverage is not assumed unless confirmed by FastAPI.'}</p></Panel>
    </div>
    {draft.sharedWater && <WaterWorksheet source={water} acreage={acreage}/>}
    {result && <Panel className="p-4 sm:p-6"><Title title="Analysis summary" action={<Badge tone={result.sample?'amber':'green'}>{result.sample?'Demo analysis':'Service response'}</Badge>} description={`${farmPlace(result.context)} · ${result.context.crop} · Sown ${result.context.sowing}${result.acreage ? ` · ${result.acreage} acres` : ''} · ${result.water}`}/>{result.sample ? <div className="mt-4 grid gap-3"><Notice>District-level illustration: {sampleWeather(result.context.district,now)[3].max}°C daily high and {sampleWeather(result.context.district,now)[3].rain} mm rain. Village weather and model probabilities are unavailable.</Notice><Timeline context={result.context} now={now}/></div> : <pre className="mt-3 max-h-64 overflow-auto whitespace-pre-wrap break-all rounded-xl bg-subtle p-4 text-sm">{JSON.stringify(result.data,null,2)}</pre>}<div className="mt-4 flex flex-wrap gap-2"><a href="#dashboard" className={primary}>View season plan <Icon name="arrow" size={16}/></a><a href="#risk" className={quiet}>Review scenarios</a><a href="#recommendations" className={quiet}>Compare your options</a></div></Panel>}
  </>
}
function WeatherPage({context, now, imperial, demo}: {context:Context; now:Date; imperial:boolean; demo:boolean}) {
  const [range,setRange] = useState('7 days')
  const data = sampleWeather(context.district,now,Number.parseInt(range))
  const today = data[Math.floor(data.length/2)]
  const coords = districts.find(d=>d.name===context.district)
  const temp = (v:number) => imperial?`${Math.round(v*1.8+32)}°F`:`${v}°C`
  const rain = (v:number) => imperial?`${(v/25.4).toFixed(2)} in`:`${v} mm`
  return <>
    <Panel className="p-4 sm:p-5"><Title title={`${context.district} conditions`} description={coords ? `${coords.lat}° N · ${coords.lon}° E · No verified update time` : 'No coordinates confirmed'} action={<Badge tone={demo?'amber':'neutral'}>{demo?'Demo data':'Awaiting verified data'}</Badge>}/><div className="mt-4 grid grid-cols-2 gap-2.5 sm:grid-cols-5">{[['sun','Daily maximum',temp(today.max)],['rain','Daily rainfall',rain(today.rain)],['drop','Relative humidity',`${today.humidity}%`],['wind','Wind','—'],['layers','Soil moisture','—']].map(([icon,label,value])=><div key={label} className="rounded-xl border border-line bg-subtle p-3"><Icon name={icon} size={18} className="text-brand"/><p className="mt-2 text-sm text-muted">{label}</p><strong className="font-heading text-xl">{demo?value:'—'}</strong></div>)}</div></Panel>
    {demo ? <><div className="flex justify-end"><Select label="Date range" value={range} options={['7 days','14 days','30 days']} onChange={setRange}/></div><WeatherPanel data={data} imperial={imperial}/><div className="grid gap-4 lg:grid-cols-2"><WeatherPanel data={data} imperial={imperial} initial="rainfall"/><WeatherPanel data={data} imperial={imperial} initial="humidity"/></div><Panel className="p-4 sm:p-5"><Title title="Daily forecast" description="Illustrative outlook only; not an issued forecast"/><div className="mt-3 flex snap-x gap-2 overflow-x-auto pb-2">{data.filter(d=>d.forecast).map(row=><div key={dateKey(row.date)} className="min-w-32 snap-start rounded-xl border border-line bg-subtle p-3 text-sm"><strong>{formatDay(row.date)}</strong><Icon name={row.rain>9?'rain':'cloud'} className="my-2 text-brand"/><p>{temp(row.max)} / {temp(row.min)}</p><p className="mt-1 text-muted">{rain(row.rain)} sample rain</p></div>)}</div></Panel></> : <Empty title="No verified weather series" text="Observed, historical and forecast data will appear when the FastAPI response fields are mapped." icon="cloud"/>}
    <Panel className="p-4 sm:p-5"><Title title="Soil conditions and sources"/><details className="mt-2 text-sm"><summary className="min-h-11 content-center font-semibold text-brand">Data provenance and coverage</summary><p className="text-muted">Soil moisture, rainfall probabilities and monthly historical comparisons are unavailable. IMD, NASA POWER and Open-Meteo coverage has not been verified for this location.</p></details></Panel>
    <ApiInspector context={context} key={`${context.district}-${range}`} endpoints={['/weather','/weather/historical','/weather/forecast','/dry-spells']}/>
  </>
}
function CalendarPage({context, update, now, demo}: {context:Context; update:(v:Partial<Context>)=>void; now:Date; demo:boolean}) {
  const [offset,setOffset] = useState(0)
  const month = new Date(now.getFullYear(),now.getMonth()+offset,1)
  const count = new Date(month.getFullYear(),month.getMonth()+1,0).getDate()
  const points = getStages(context,now)
  const active = points.find(p=>p.status==='Current')
  const critical = points.filter(p=>['Reproductive','Harvest'].includes(p.name) && p.status!=='Complete')
  const progress = active ? Math.round((active.day-active.start)/(active.end-active.start)*100) : 0
  return <>
    <Panel className="p-4 sm:p-5"><Title title="Growth timeline" description={demo?'Illustrative stage windows, calculated from your sowing date':'No verified crop-stage data'} action={demo && <Badge tone="amber">Demo stages</Badge>}/><label className="mt-4 grid max-w-56 gap-1.5 text-sm font-semibold">Sowing date<input type="date" className={field} value={context.sowing} onChange={e=>e.target.value && update({sowing:e.target.value})}/></label>{demo ? <Timeline context={context} now={now}/> : <div className="mt-4"><Empty title="Stage data unavailable" text="Crop-specific stage records must come from the FastAPI service."/></div>}</Panel>
    {demo && <div className="grid gap-4 lg:grid-cols-2"><Panel className="p-4 sm:p-5"><Title title="Current stage"/>{active ? <div className="mt-3"><p className="font-heading text-2xl font-extrabold">{active.name}</p><p className="mt-1 text-sm text-muted">{active.day} days after sowing · {formatDay(active.startDate)} – {formatDay(active.endDate)}</p><progress className="mt-4 h-3 w-full accent-[#347557]" max={100} value={progress} aria-label="Stage progress"/><p className="text-sm text-muted">{progress}% through the sample stage</p></div> : <p className="mt-3 text-sm text-muted">{points[0].day < 0 ? 'Sowing has not started.' : 'The illustrative cycle has ended.'}</p>}</Panel>
    <Panel className="p-4 sm:p-5"><Title title="Critical stages"/><div className="mt-3 grid gap-2">{critical.map(p=><div key={p.name} className="rounded-xl border border-line bg-subtle p-3 text-sm"><strong>{p.name} · {formatDay(p.startDate)} – {formatDay(p.endDate)}</strong><p className="mt-1 text-muted">Weather sensitivity: {p.sensitive}</p></div>)}{!critical.length && <p className="text-sm text-muted">No upcoming critical stages in this sample cycle.</p>}</div></Panel></div>}
    <Panel className="p-4 sm:p-5"><Title title="Important dates" description="Today is outlined; sample reproductive and harvest windows are shaded." action={<div className="flex gap-1"><button type="button" className={quiet} aria-label="Previous month" onClick={()=>setOffset(offset-1)}><Icon name="right" className="rotate-180" size={16}/></button><button type="button" className={quiet} aria-label="Next month" onClick={()=>setOffset(offset+1)}><Icon name="right" size={16}/></button></div>}/><div className="mt-4 max-w-2xl"><h3 className="font-heading text-lg font-extrabold">{month.toLocaleDateString('en-IN',{month:'long',year:'numeric'})}</h3><div className="mt-2 grid grid-cols-7 gap-1 text-center text-sm">{['Sun','Mon','Tue','Wed','Thu','Fri','Sat'].map(d=><b className="py-1 text-muted" key={d}>{d}</b>)}{Array.from({length:month.getDay()},(_,i)=><span key={`pad-${i}`}/>)}{Array.from({length:count},(_,i)=>{const date=new Date(month.getFullYear(),month.getMonth(),i+1,12);const stage=demo && points.find(p=>['Reproductive','Harvest'].includes(p.name)&&date>=p.startDate&&date<=p.endDate);const today=dateKey(date)===dateKey(now);return <span key={i} aria-current={today?'date':undefined} className={`rounded-lg border py-2 ${today?'border-brand font-bold':'border-line'} ${stage?'bg-sage text-brand':'bg-panel'}`} title={stage?stage.name:undefined}>{i+1}</span>})}</div></div></Panel>
    <Notice><strong>Historical risk overlap:</strong> No verified overlap analysis is available. Historical overlap is not a prediction of crop damage.</Notice><ApiInspector context={context} endpoints={['/crop-stages','/dry-spells']}/>
  </>
}
function SeasonPlanner({context, plan, begin, onUpdate}: {context:Context; plan:SeasonPlan|null; begin:()=>void; onUpdate:(plan:SeasonPlan)=>void}) {
  const [busy,setBusy]=useState(false)
  const [message,setMessage]=useState('')
  const live=plan?.entries.find(e=>e.source==='FastAPI forecast')
  const assessment=plan?.entries.find(e=>e.source==='Simulation' || e.source==='FastAPI forecast')
  async function refresh() {
    if (!plan) return
    setBusy(true);setMessage('')
    try {
      const coords = resolveCoords(plan.current)
      if (!coords) {setMessage('Add valid coordinates or choose a supported district to check live forecast.');return}
      const data=await v1Api.weatherForecast({latitude: coords.latitude, longitude: coords.longitude})
      const result=readForecastIssue(data)
      if (result.issued && live?.issued===result.issued) {setMessage('No newer forecast issue was returned.');return}
      if (result.issued && live?.issued && Date.parse(result.issued)<Date.parse(live.issued)) {setMessage('The service returned an older forecast issue. The current assessment was kept.');return}
      const at=new Date().toISOString()
      const change=result.risk ? live?.risk && live.risk!==result.risk ? `Service-reported risk band changed from ${live.risk} to ${result.risk}.` : `Service-reported risk band: ${result.risk}.` : result.issued ? 'Forecast issue updated; no linked risk assessment was returned.' : 'Forecast snapshot received (upstream Open-Meteo does not return an issue timestamp).'
      onUpdate({...plan,entries:[{id:at,at,issued:result.issued,risk:result.risk,source:'FastAPI forecast',title:'Forecast snapshot received',change,reason:result.summary,action:result.action??'Review the new outlook before changing the plan.'},...plan.entries]})
      setMessage('Forecast snapshot added to the plan history.')
    } catch (e) {setMessage(e instanceof Error?e.message:'Forecast check failed.')}
    finally {setBusy(false)}
  }
  return <Panel className="p-4 sm:p-5">
    <Title title="Your Season Plan" description="Keep the original plan alongside the latest assessment." action={<Badge tone="green"><Icon name="calendar" size={14}/> Decision workspace</Badge>}/>
    {!plan ? <div className="mt-4 rounded-xl border border-line bg-subtle p-4"><p className="text-sm leading-6 text-muted">Analyze your farm to set a baseline, or start with {context.crop.toLowerCase()} in {farmPlace(context)}. Forecasts and simulations will stay separate in the update history.</p><div className="mt-3 flex flex-wrap gap-2"><a href="#analysis" className={primary}>Set up my farm <Icon name="arrow" size={16}/></a><button className={quiet} onClick={begin}>Start with current farm</button></div></div> : <>
      <div className="mt-4 grid min-w-0 gap-3 md:grid-cols-2">
        <div className="min-w-0 rounded-xl border border-line bg-subtle p-4"><Badge>Original plan</Badge><h3 className="mt-2 break-words font-heading text-lg font-extrabold">{plan.original.crop} · {farmPlace(plan.original)}</h3><p className="mt-2 text-sm leading-6 text-muted">Sowing: {plan.original.sowing} · {plan.original.water || 'Water source not specified'}{plan.original.acreage ? ` · ${plan.original.acreage} acres` : ''}</p><p className="mt-2 text-sm font-semibold break-words">Working plan: {plan.option || 'No revisions saved'}</p></div>
        <div className="min-w-0 rounded-xl border border-line bg-panel p-4"><Badge tone={assessment?.source==='Simulation'?'amber':'blue'}>{assessment?.source ?? 'Assessment pending'}</Badge><h3 className="mt-2 break-words font-heading text-lg font-extrabold">{assessment?.title ?? 'Waiting for an outlook'}</h3><p className="mt-2 break-words text-sm leading-6 text-muted">{assessment?.change ?? 'Run a hypothetical scenario or check for a new forecast issue.'}</p>{assessment && <><p className="mt-2 break-words text-sm leading-6 text-muted">{assessment.reason}</p><p className="mt-2 break-words text-sm font-semibold">{assessment.action}</p><p className="mt-2 text-sm text-muted">Logged {timeLabel(assessment.at)}{assessment.issued && ` · Issued ${timeLabel(assessment.issued)}`}</p></>}</div>
      </div>
      <div className="mt-3 flex flex-wrap gap-2"><a href="#risk" className={primary}><Icon name="flask" size={17}/> Simulate a scenario</a><a href="#recommendations" className={quiet}>Compare options</a>{apiBase && <button onClick={refresh} disabled={busy} className={quiet}>{busy?'Checking forecast…':'Check live forecast'}</button>}</div>
      {(message || !apiBase) && <p className="mt-2 text-sm text-muted" role="status">{message || 'Live forecast updates are unavailable until FastAPI is configured.'}</p>}
      <div className="mt-5 border-t border-line pt-4"><Title title="Plan update history" description="Newest first. Simulations are not weather advisories."/><ol className="mt-4 ms-2 border-s border-line ps-4">{plan.entries.map(entry=><li key={`${entry.id}-${entry.source}`} className="relative min-w-0 pb-4 last:pb-0"><span className="absolute -start-[21px] top-2.5 size-2.5 rounded-full bg-brand"/><div className="flex flex-wrap items-center gap-2"><Badge tone={entry.source==='Simulation'?'amber':entry.source==='FastAPI forecast'?'blue':'green'}>{entry.source}</Badge><time dateTime={entry.at} className="text-sm text-muted">{timeLabel(entry.at)}</time></div><h3 className="mt-1 break-words text-sm font-bold">{entry.title}</h3><p className="break-words text-sm leading-6 text-muted">{entry.change} {entry.reason}</p><p className="break-words text-sm font-medium">{entry.action}</p></li>)}</ol></div>
    </>}
  </Panel>
}
function ScenarioComparison({onSimulate}: {onSimulate:(s:Scenario)=>void}) {
  const [selected,setSelected]=useState<Scenario>(scenarioData[1])
  const baseline=scenarioData[0]
  const dimensions=[['Sowing date','timing'],['Variety selection','variety'],['Irrigation','irrigation'],['Trade-off','tradeoff']] as const
  return <Panel className="p-4 sm:p-5">
    <Title title="Weather scenario simulator" description="Compare planning responses without treating a hypothetical event as a forecast." action={<Badge tone="amber"><Icon name="flask" size={14}/> Simulation only</Badge>}/>
    <div className="mt-4 grid grid-cols-2 gap-2 lg:grid-cols-4">{scenarioData.map((s,i)=><button key={s.name} onClick={()=>setSelected(s)} aria-pressed={s===selected} className={`${button} min-w-0 justify-start border text-left ${s===selected?'border-brand bg-sage text-brand':'border-line bg-panel hover:bg-subtle'}`}><Icon className="hidden sm:block" name={['cloud','clock','sun','rain'][i]} size={17}/>{s.name}</button>)}</div>
    <div className={`mt-3 grid gap-3 ${selected===baseline?'':'sm:grid-cols-2'}`}>{(selected===baseline?[baseline]:[baseline,selected]).map(s=><div key={s.name} className="min-w-0 rounded-xl border border-line bg-subtle p-3.5"><Badge tone={s===baseline?'green':'amber'}>{s.concern}</Badge><h3 className="mt-2 font-heading text-lg font-extrabold">{s.name}</h3><p className="mt-1 text-sm leading-6 text-muted">{s.reason}</p><dl className="mt-2 divide-y divide-line">{dimensions.map(([label,key])=><div key={key} className="py-2"><dt className="text-sm font-bold">{label}</dt><dd className="mt-1 text-sm leading-6 text-muted">{s[key]}</dd></div>)}</dl></div>)}</div>
    <div className="mt-4 flex flex-wrap gap-2"><button className={primary} onClick={()=>onSimulate(selected)}>Add simulation to plan <Icon name="arrow" size={16}/></button><a className={quiet} href="#recommendations">Compare decisions</a></div>
  </Panel>
}
function DecisionComparison({context, onSave}: {context:Context;onSave:(title:string,sowing?:string)=>void}) {
  const [category,setCategory]=useState('Sowing dates')
  const [days,setDays]=useState('7')
  const [rates,setRates]=useState<Record<string,string>>({})
  const validDays=/^\d+$/.test(days) && Number(days)>=1 && Number(days)<=60
  const date=validDays ? laterSowing(context.sowing,Number(days)) : undefined
  const options: {name:string;benefit:string;trade:string;assumption:string;sowing?:string}[] = category==='Sowing dates' ? [
    {name:`Keep ${context.sowing}`,benefit:'Preserves the original growing window.',trade:'Requires a workable seedbed on the planned date.',assumption:'Current plan date; no claim about rainfall.',sowing:context.sowing},
    {name:date?`Test ${date}`:'Test a later date',benefit:'Allows time to verify seedbed moisture.',trade:'Shortens the available growing window.',assumption:'Input date shift only; not a forecast or recommended date.',sowing:date},
  ] : category==='Crop varieties' ? [
    {name:'Standard-duration variety',benefit:'May fit the full local growing window.',trade:'Needs sufficient runway to reach maturity.',assumption:'Generic variety class; local eligibility and seed availability are unverified.'},
    {name:'Shorter-duration variety',benefit:'May fit a narrower planting window.',trade:'May require a different seed source or management plan.',assumption:'Illustrative class only; no verified variety or yield figures.'},
  ] : [
    {name:'Rainfed with monitoring',benefit:'Avoids planning a routine irrigation draw.',trade:'Rain interruptions may leave moisture gaps.',assumption:'No supplemental allocation assumed; rainfall adequacy unknown.'},
    {name:'Stage-priority irrigation',benefit:'Reserves a possible allocation for sensitive stages.',trade:'Requires water access and coordination.',assumption:'Water availability, pump cost, and efficiency must be confirmed.'},
  ]
  return <Panel className="p-4 sm:p-5"><Title title="Compare Your Options" description="Compare costs you supply and qualitative benefits before saving a revision." action={<Badge tone="blue">Decision worksheet</Badge>}/>
    <div className="mt-4 flex flex-wrap gap-2">{['Sowing dates','Crop varieties','Irrigation'].map(tab=><button type="button" key={tab} aria-pressed={category===tab} onClick={()=>setCategory(tab)} className={`${button} border ${category===tab?'border-brand bg-sage text-brand':'border-line hover:bg-subtle'}`}>{tab}</button>)}</div>
    {category==='Sowing dates' && <label className="mt-3 grid max-w-56 gap-1 text-sm font-semibold">Test a delay (1–60 days)<input type="number" step="1" min="1" max="60" className={field} value={days} onChange={e=>setDays(e.target.value)}/></label>}
    <div className="mt-3 grid gap-3 sm:grid-cols-2">{options.map((o,index)=>{
      const key=`${category}:${index}`,rate=rates[key] ?? ''
      const total=rate.trim()!=='' && Number.isFinite(Number(rate)) && Number(rate)>=0 && Number(context.acreage)>0 ? Number(rate)*Number(context.acreage) : null
      return <div key={key} className="min-w-0 rounded-xl border border-line bg-subtle p-3.5"><Badge tone={index===0?'green':'blue'}>{index===0?'Baseline option':'Alternative'}</Badge><h3 className="mt-2 font-heading text-lg font-extrabold">{o.name}</h3><dl className="mt-3 grid gap-2 text-sm"><div><dt className="font-bold">Potential benefit · qualitative</dt><dd className="text-muted">{o.benefit}</dd></div><div><dt className="font-bold">Trade-off</dt><dd className="text-muted">{o.trade}</dd></div><div><dt className="font-bold">Assumption</dt><dd className="text-muted">{o.assumption}</dd></div></dl><label className="mt-3 grid gap-1 text-sm font-semibold">Optional estimated cost per acre (₹)<input type="number" min="0" step="any" className={field} value={rate} onChange={e=>setRates({...rates,[key]:e.target.value})}/></label><p className="my-2 break-words text-sm text-muted">{total!==null && Number.isFinite(total) ? `Calculated scenario cost: ${total.toLocaleString('en-IN',{style:'currency',currency:'INR',maximumFractionDigits:2})} (${context.acreage} acres × your estimate).`:'Estimated farm cost unavailable without acreage and a valid cost input.'} No financial benefit is estimated.</p><button className={quiet} type="button" disabled={category==='Sowing dates' && index===1 && !date} onClick={()=>onSave(o.name,o.sowing)}>Save as plan revision</button></div>
    })}</div>
  </Panel>
}
function WaterWorksheet({source,acreage}: {source?:string;acreage?:string}) {
  const [depth,setDepth]=useState('')
  const [neighbors,setNeighbors]=useState(['',''])
  const [budget,setBudget]=useState('')
  const valid=(v:string|undefined)=>!!v?.trim() && Number.isFinite(Number(v)) && Number(v)>=0
  const volume=(acres:string|undefined)=> valid(acres) && valid(depth) ? irrigationVolume(Number(acres),Number(depth)) : null
  const rows=[{name:'Your farm',value:volume(acreage)},...neighbors.map((n,i)=>({name:`Neighbour ${i+1}`,value:volume(n)}))].filter(row=>row.value===null || Number.isFinite(row.value))
  const total=rows.reduce((sum,row)=>sum+(row.value??0),0)
  const max=Math.max(1,...rows.map(row=>row.value??0))
  const allocation=valid(budget)&&total>0 ? Number(budget) : null
  const number=(n:number)=>n.toLocaleString('en-IN',{ maximumFractionDigits:1 })
  return <Panel className="p-4 sm:p-5"><Title title="Shared water resources" description={`${source || 'Water source not specified'} · Verified availability and irrigation demand are unavailable.`} action={<Badge tone="blue">Optional worksheet</Badge>}/>
    <details className="mt-2"><summary className="min-h-11 content-center text-sm font-semibold text-brand">Compare estimated demand and allocations</summary><p className="mb-3 text-sm leading-6 text-muted">Enter acreage and a common irrigation depth for one application. Demand is calculated from your assumptions, without accounting for conveyance or field losses. No neighbour measurements are retrieved.</p>
      <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-4">{[['Depth per application (mm)',depth,setDepth],['Neighbour 1 acres',neighbors[0],(v:string)=>setNeighbors([v,neighbors[1]])],['Neighbour 2 acres',neighbors[1],(v:string)=>setNeighbors([neighbors[0],v])],['Assumed supply (m³)',budget,setBudget]].map(([label,value,set])=><label key={String(label)} className="grid gap-1 text-sm font-semibold">{String(label)}<input type="number" min="0" step="any" className={field} value={String(value)} onChange={e=>(set as (v:string)=>void)(e.target.value)}/></label>)}</div>
      <p className="my-3 text-sm text-muted">Farm acreage: {acreage || 'not set'}. Enter in <a href="#analysis" className="font-bold text-brand underline">Farm Analysis</a>. Blank farms are excluded from allocation comparisons.</p>
      <div className="grid gap-2">{rows.map(row=><div className="grid min-w-0 gap-1 rounded-lg bg-subtle p-3" key={row.name}><div className="flex flex-wrap items-center justify-between gap-2 text-sm"><strong>{row.name}</strong><span>{row.value===null?'Unavailable':`${number(row.value)} m³ assumed demand`}</span></div><div className="h-2 overflow-hidden rounded-full bg-line" aria-hidden="true"><div className="h-full rounded-full bg-[#6e9c78]" style={{width:`${(row.value??0)/max*100}%`}}/></div></div>)}</div>
      <div className="mt-3 grid grid-cols-2 gap-2">{['Equal split','Demand-weighted'].map((strategy,index)=><div className="min-w-0 rounded-lg border border-line p-3 text-sm" key={strategy}><strong>{strategy}</strong>{allocation===null ? <p className="mt-1 text-muted">Enter assumed supply and positive demand.</p> : <dl className="mt-1 space-y-1 text-muted">{rows.filter(row=>row.value!==null).map(row=><div key={row.name}><dt>{row.name}</dt><dd className="break-words font-semibold text-ink">{number(index ? allocation*((row.value??0)/total) : allocation/rows.filter(r=>r.value!==null).length)} m³ allocated</dd></div>)}</dl>}</div>)}</div>
    </details>
  </Panel>
}
function RiskPage({context, now, demo, onSimulate}: {context:Context; now:Date; demo:boolean; onSimulate:(s:Scenario)=>void}) {
  return <>
    <Panel className="p-4 sm:p-6"><Title title="Risk overview" description={`${context.crop} · ${context.district} · Sown ${context.sowing} · Reviewed ${formatDay(now)}`}/><div className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">{[['Dry spell risk','Machine learning'],['Excess rainfall risk','Machine learning'],['Historical weather risk','Historical analysis'],['Heuristic seasonal risk','Rule-based simulation']].map(([title,type])=><div className="rounded-xl border border-line bg-subtle p-3.5" key={title}><Badge>{type}</Badge><h3 className="mt-3 font-heading font-extrabold">{title}</h3><p className="mt-2 font-heading text-2xl font-extrabold">—</p><div className="my-2 h-2 rounded-full bg-line" aria-hidden="true"/><p className="text-sm text-muted">{type==='Machine learning'?'14-day horizon · no verified probability':'No verified result'}</p></div>)}</div></Panel>
    <ScenarioComparison onSimulate={onSimulate}/>
    <div className="grid gap-4 lg:grid-cols-2">{demo && <Signals weather={sampleWeather(context.district,now)}/>}<Panel className="p-4 sm:p-5"><Title title="Hybrid risk summary" description="Evidence types are shown separately, not averaged."/><div className="mt-3 divide-y divide-line">{['Observed historical conditions','Live forecast','Heuristic simulation','ML predictions','Hybrid synthesis'].map(label=><details key={label}><summary className="min-h-11 content-center text-sm font-semibold">{label}</summary><p className="pb-3 text-sm text-muted">No verified {label.toLowerCase()} result for this context.</p></details>)}</div></Panel></div>
    <Notice><strong>Risk limitations:</strong> Model thresholds, bands, versions and freshness must be verified from the backend. A hybrid synthesis is not necessarily a calibrated probability, and weather risk does not predict crop loss.</Notice><ApiInspector context={context} endpoints={['/risk','/hybrid-risk','/ml/predict-risk','/dry-spells']}/>
  </>
}

const severityTone={Critical:'red',High:'amber',Moderate:'amber',Informational:'blue'}
const typeIcon: Record<NotificationType,string> = {'Delayed monsoon':'clock','Dry spell':'sun','Excess rain':'rain','Crop-stage reminder':'sprout','Forecast update':'cloud','Risk assessment':'shield','Plan revision':'calendar','General advisory':'bell'}
const relatedPage: Record<NotificationType,string> = {'Delayed monsoon':'weather','Dry spell':'risk','Excess rain':'risk','Crop-stage reminder':'calendar','Forecast update':'weather','Risk assessment':'risk','Plan revision':'dashboard','General advisory':'alerts'}
type FeedState = ReturnType<typeof useAlertFeed>
type ReadActions = {isRead:(id:string)=>boolean;markRead:(ids:string[])=>void}
function MessageCard({item,isRead,markRead,close}: {item:InboxItem;close?:()=>void}&ReadActions) {
  const seen=isRead(item.id)
  return <article className={`min-w-0 rounded-xl border border-line p-3 ${seen?'bg-panel':'bg-subtle'}`}>
    <div className="flex items-start gap-2.5"><span className={`grid size-9 shrink-0 place-items-center rounded-lg ${pillStyles[severityTone[item.severity]]}`}><Icon name={typeIcon[item.type]} size={18}/></span><div className="min-w-0 flex-1"><div className="flex flex-wrap items-center gap-1.5"><Badge tone={severityTone[item.severity]}>{item.severity}</Badge><span className="text-xs font-semibold text-muted">{item.type}</span>{!seen && <Badge tone="green">Unread</Badge>}</div><h3 className="mt-1 break-words font-heading text-base font-extrabold">{item.title}</h3><p className="mt-1 break-words text-sm text-muted">{item.place}{item.crop && ` · ${item.crop}`} · {timeLabel(item.at)}</p></div></div>
    <p className="mt-2 break-words text-sm leading-6">{item.description}</p>
    <p className="mt-1 break-words text-sm leading-6 text-muted"><strong className="text-ink">Action: </strong>{item.action??'The source did not include a recommended action.'}</p>
    <div className="mt-2 flex flex-wrap gap-2"><a href={`#${relatedPage[item.type]}`} className={quiet} onClick={()=>{markRead([item.id]);close?.()}}>Related details <Icon name="right" size={15}/></a>{!seen && <button type="button" className={quiet} onClick={()=>markRead([item.id])}>Mark as read</button>}</div>
    <p className="mt-2 text-xs font-semibold text-muted">{item.source==='FastAPI'?'Source: FastAPI':'Source: action in this workspace'}</p>
  </article>
}
function FeedStatus({feed,empty,hasItems}: {feed:FeedState;empty:boolean;hasItems:boolean}) {
  return <>
    {feed.loading && <div role="status" className="grid gap-2 rounded-xl bg-subtle p-4 text-sm"><span>Checking for backend advisories…</span>{!hasItems && <><div className="h-2 w-2/3 animate-pulse rounded-full bg-line"/><div className="h-2 w-1/2 animate-pulse rounded-full bg-line"/></>}</div>}
    {feed.error && <div role="alert"><Empty icon="cloud" title="Could not update the alert feed" text={feed.error} action={<button className={quiet} onClick={feed.refresh}>Try again</button>}/></div>}
    {!feed.loading && !feed.error && empty && <Empty icon="bell" title={apiBase?'No matching notifications':'No live advisories'} text={apiBase?'There are no items for this selection. Try another filter or check again later.':'Connect FastAPI to receive weather and risk advisories. Simulations do not create alerts.'}/>}
  </>
}
function NotificationCenter({items,unread,feed,close,isRead,markRead}: {items:InboxItem[];unread:number;feed:FeedState;close:()=>void}&ReadActions) {
  const ref=useRef<HTMLDialogElement>(null)
  const [severity,setSeverity]=useState('All severities')
  const [onlyUnread,setOnlyUnread]=useState(false)
  useEffect(()=>{ref.current?.showModal()},[])
  const filtered=items.filter(item=>(severity==='All severities'||severity===item.severity)&&(!onlyUnread||!isRead(item.id)))
  return <dialog id="notification-center" ref={ref} onClose={close} onClick={e=>{if(e.currentTarget===e.target) close()}} aria-labelledby="notification-title" className="fixed inset-0 m-0 h-dvh max-h-none w-full max-w-none overflow-hidden border-0 bg-panel text-ink backdrop:bg-[#102b25]/50 lg:inset-auto lg:top-[68px] lg:right-[5.5rem] lg:h-auto lg:max-h-[calc(100dvh-84px)] lg:w-[420px] lg:rounded-2xl lg:border lg:border-line lg:shadow-xl lg:backdrop:bg-transparent">
    <div className="flex h-full max-h-[inherit] flex-col overflow-hidden">
      <header className="shrink-0 border-b border-line p-4"><div className="flex items-start justify-between gap-2"><div><div className="flex flex-wrap items-center gap-2"><h2 id="notification-title" className="font-heading text-xl font-extrabold">Notifications</h2><Badge tone="green">{unread} unread</Badge></div><p className="mt-1 text-sm text-muted">In-app inbox · browser push is off</p></div><button type="button" aria-label="Close notification center" className={quiet} onClick={close}><Icon name="close" size={17}/></button></div><div className="mt-3 flex flex-wrap gap-2"><button disabled={!unread} onClick={()=>markRead(items.map(i=>i.id))} className={`${quiet} disabled:text-muted`}>Mark all as read</button>{apiBase && <button disabled={feed.loading} className={quiet} onClick={feed.refresh}>Refresh</button>}<a href="#settings" className={quiet} onClick={close} aria-label="Notification settings"><Icon name="settings" size={17}/> Preferences</a></div></header>
      <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain p-4 pb-[max(1rem,env(safe-area-inset-bottom))]"><div className="mb-3 flex flex-wrap items-end gap-2"><Select label="Severity" value={severity} options={['All severities',...severities]} onChange={setSeverity}/><button className={`${quiet} ${onlyUnread?'bg-sage text-brand':''}`} aria-pressed={onlyUnread} onClick={()=>setOnlyUnread(!onlyUnread)}>Unread only</button></div><div className="grid gap-2"><FeedStatus feed={feed} empty={!filtered.length} hasItems={!!items.length}/>{filtered.map(item=><MessageCard key={item.id} item={item} isRead={isRead} markRead={markRead} close={close}/>)}</div></div>
    </div>
  </dialog>
}
function AlertsPage({context,feed,isRead,markRead}: {context:Context;feed:FeedState}&ReadActions) {
  const [severity,setSeverity] = useState('All severities')
  const [date,setDate] = useState('')
  const shown = feed.items.filter(a=>(severity==='All severities'||a.severity===severity)&&(!date||(a.at && dateKey(new Date(a.at))===date)))
  return <>
    <Panel className="p-4 sm:p-5"><Title title="Backend advisories" description={`${context.district} · ${context.crop}. Only records returned by FastAPI are shown.`} action={<Badge tone="blue">{shown.length} displayed</Badge>}/><div className="mt-4 grid gap-2 sm:grid-cols-2 lg:max-w-md"><Select label="Severity" value={severity} options={['All severities',...severities]} onChange={setSeverity}/><label className="grid min-w-0 gap-1.5 text-sm font-semibold">Date<input className={field} type="date" value={date} onChange={e=>setDate(e.target.value)}/></label></div></Panel>
    <FeedStatus feed={feed} empty={!shown.length} hasItems={!!feed.items.length}/>
    <div className="grid gap-3">{shown.map(item=><MessageCard key={item.id} item={item} isRead={isRead} markRead={markRead}/>)}</div>
    <ApiInspector context={context} endpoints={['/alerts']}/>
  </>
}
function Recommendations({context, now, demo, onSave}: {context:Context; now:Date; demo:boolean; onSave:(option:string,sowing?:string)=>void}) {
  const stage = getStages(context,now).find(s=>s.status==='Current')
  return <>
    <DecisionComparison context={context} onSave={onSave}/>
    {context.sharedWater ? <WaterWorksheet source={context.water} acreage={context.acreage}/> : <details className={`${panel} px-4 py-1`}><summary className="min-h-11 content-center text-sm font-semibold text-brand">Open optional shared water worksheet</summary><WaterWorksheet source={context.water} acreage={context.acreage}/></details>}
    <Panel className="p-4 sm:p-5"><Title title="Priority actions" description={`${context.crop} · ${farmPlace(context)} · Sowing: ${context.sowing}`} action={demo && <Badge tone="amber">What-if examples</Badge>}/><div className="mt-4 grid gap-3">{demo ? scenarioData.slice(1).map(s=><details key={s.name} className="rounded-xl border border-line p-3"><summary className="min-h-11 content-center text-sm font-semibold">If you face {s.name.toLowerCase()}</summary><p className="mt-2 pl-3 text-sm leading-6 text-muted">{s.irrigation} {s.tradeoff}</p></details>) : <Empty title="No verified recommendations" text="No backend recommendations have been mapped for this context." icon="bulb"/>}</div></Panel>
    <div className="grid gap-4 lg:grid-cols-2"><Panel className="p-4 sm:p-5"><Title title="Crop management"/><p className="mt-3 text-sm leading-6 text-muted">{demo && stage ? `In the sample calendar, ${context.crop.toLowerCase()} is in the ${stage.name.toLowerCase()} stage. Check field conditions and use local guidance for ${stage.sensitive.toLowerCase()}.` : 'No verified stage-specific advice is available.'}</p></Panel><Panel className="p-4 sm:p-5"><Title title="Variety recommendations"/><div className="mt-3"><Empty title="No verified variety records" text="Variety names and durations will only appear when confirmed by the service." icon="sprout"/></div></Panel></div>
    <Notice>Sample actions are illustrations, not agronomic prescriptions. Check local weather, field conditions and regional agricultural guidance before acting.</Notice><ApiInspector context={context} endpoints={['/recommendations','/crop-varieties']}/>
  </>
}
function Models({context}: {context:Context}) {
  const [target,setTarget] = useState('Dry spell')
  const dry=target==='Dry spell'
  return <>
    <Panel className="p-4 sm:p-5"><Title title="Prediction summary" description={`${context.district} · 14-day weather risk`} action={<Badge tone="blue">Model output unavailable</Badge>}/><div className="mt-4 max-w-60"><Select label="Prediction target" value={target} options={['Dry spell','Excess rainfall']} onChange={setTarget}/></div><div className="mt-4 grid grid-cols-2 gap-2 sm:grid-cols-4">{['Probability','Risk band','Decision threshold','Prediction date'].map(label=><div className="rounded-lg bg-subtle p-3" key={label}><p className="text-sm text-muted">{label}</p><strong>—</strong></div>)}</div></Panel>
    <Panel className="p-4 sm:p-5"><Title title="SHAP feature contributions" description="Positive and negative influences on the selected prediction"/><div className="mt-3"><Empty title="No verified SHAP explanations" text="A contribution chart needs feature names, signed values and confirmed units from a model response. No values have been inferred." icon="brain"/></div></Panel>
    <Panel className="p-4 sm:p-5"><Title title="Model information" description="Reference specifications supplied for this project; deployed versions are unverified."/><details className="mt-2 text-sm" open><summary className="min-h-11 content-center font-semibold">{target} <Badge tone="green">v{dry?'3.0.0':'2.0.0'}</Badge></summary><p className="text-muted">{dry?'Logistic Regression with Platt sigmoid calibration.':'FLAML / ExtraTreesClassifier. Calibration has not been confirmed.'} Explainability method: SHAP when provided.</p></details></Panel>
    <Notice>Predictions represent weather-related risks, not guaranteed crop-loss forecasts. Model performance depends on the coverage and quality of available historical data.</Notice><ApiInspector context={context} endpoints={['/ml/models','/ml/predict-risk']}/>
  </>
}
function Sources() {
  const sources = [['IMD','Observed weather','District and gridded observations'],['NASA POWER','Historical / estimated','Satellite-informed meteorological records'],['Open-Meteo','Forecast','Modeled daily and hourly outlooks'],['SoilGrids','Estimated soil properties','Gridded soil characteristics, not live soil moisture'],['NOAA','Historical indices','Climate indices where supported']]
  return <>
    <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">{sources.map(([name,type,text])=><Panel className="p-4 sm:p-5" key={name}><div className="flex flex-wrap justify-between gap-2"><span className="grid size-10 place-items-center rounded-lg bg-sage text-brand"><Icon name="database" size={18}/></span><Badge tone="blue">{type}</Badge></div><h2 className="mt-3 font-heading text-lg font-extrabold">{name}</h2><p className="mt-1 text-sm text-muted">{text}</p><details className="mt-2 text-sm"><summary className="min-h-11 content-center font-semibold text-brand">Coverage and availability</summary><p className="text-muted">Dataset availability, date range and last successful update are not verified.</p></details></Panel>)}</div>
    <Panel className="p-4 sm:p-5"><Title title="Data quality and model coverage"/><div className="mt-3 overflow-x-auto"><table className="w-full text-left text-sm"><thead className="bg-subtle"><tr><th className="p-3" scope="col">Quality check</th><th className="p-3" scope="col">Status</th></tr></thead><tbody>{['Dataset date range and missing values','Verified district and variable coverage','Fallback sources and last update','Active production model versions'].map(item=><tr className="border-b border-line" key={item}><td className="p-3">{item}</td><td className="p-3 text-muted">Not confirmed</td></tr>)}</tbody></table></div></Panel>
    <Notice>Observed records and forecasts are not interchangeable. Gridded measurements can miss field-scale variation. Soil coverage is limited, and district-level Kharif yield ground truth is not available for validating crop-loss outcomes.</Notice><ApiInspector endpoints={['/','/health','/districts','/villages','/location','/ml/models']}/>
  </>
}

function Settings({context,update,imperial,setImperial,dark,setDark,status,notify,notifications,setNotifications}: {context:Context;update:(v:Partial<Context>)=>void;imperial:boolean;setImperial:(v:boolean)=>void;dark:boolean;setDark:(v:boolean)=>void;status:string;notify:(v:string)=>void;notifications:NotificationType[];setNotifications:(v:NotificationType[])=>void}) {
  const { districtOptions } = useWorkspace()
  const [confirm,setConfirm] = useState(false)
  return <>
    <div className="grid gap-4 lg:grid-cols-2">
      <Panel className="p-4 sm:p-5"><Title title="General" description="Preferences apply to this browser tab until it is reloaded."/><div className="mt-4 grid gap-3 sm:grid-cols-2"><Select label="Default district" value={context.district} options={districtOptions} onChange={district=>update({district})}/><Select label="Default crop" value={context.crop} options={[...SUPPORTED_CROPS]} onChange={crop=>update({crop})}/><Select label="Units" value={imperial?'Imperial':'Metric'} options={['Metric','Imperial']} onChange={v=>setImperial(v==='Imperial')}/><Select label="Appearance" value={dark?'Dark':'Light'} options={['Light','Dark']} onChange={v=>setDark(v==='Dark')}/></div></Panel>
      <Panel className="p-4 sm:p-5"><Title title="Notification preferences" description="Choose what appears in the in-app inbox for this tab. Alerts & Advisories still shows the backend feed."/><fieldset className="mt-3 grid grid-cols-1 gap-x-2 sm:grid-cols-2"><legend className="text-sm font-bold">In-app notification types</legend>{types.map(type=><label key={type} className="flex min-h-11 items-center gap-2 text-sm font-medium"><input type="checkbox" checked={notifications.includes(type)} onChange={e=>{setNotifications(e.target.checked?[...notifications,type]:notifications.filter(v=>v!==type));notify('In-app preferences updated')}} className="size-5 shrink-0 accent-[#285c49]"/> {type}</label>)}</fieldset><div className="mt-3 rounded-xl border border-line bg-subtle p-3"><div className="flex flex-wrap items-center gap-2"><strong className="text-sm">Browser push</strong><Badge>Not available</Badge></div><p className="mt-1 text-sm leading-6 text-muted">Push requires a working delivery service and your browser permission. SeasonShield does not request permission or subscribe while that service is unavailable.</p></div></Panel>
      <Panel className="p-4 sm:p-5"><Title title="System status"/><dl className="mt-3 divide-y divide-line text-sm">{[['API connection',status],['Backend version','Unverified (project target 1.4.0)'],['ML runtime','Unverified'],['Datasets','Unverified'],['Gemini configuration','Unverified']].map(([label,value])=><div className="flex justify-between gap-3 py-2.5" key={label}><dt className="font-semibold">{label}</dt><dd className="text-right text-muted">{value}</dd></div>)}</dl></Panel>
      <Panel className="p-4 sm:p-5"><Title title="About SeasonShield" description="Intelligence for Every Growing Season."/><p className="mt-3 text-sm leading-6 text-muted">SeasonShield brings weather, crop calendars and agricultural risk together for Telangana. It supports field decisions, but does not replace local forecasts or professional agronomic guidance.</p><a href="#sources" className="mt-2 inline-flex min-h-11 items-center font-semibold text-brand hover:underline">Data transparency <Icon name="arrow" size={16} className="ml-2"/></a></Panel>
    </div>
    <div><button onClick={()=>setConfirm(true)} className={quiet}>Reset appearance and units</button></div>
    {confirm && <Modal title="Reset display preferences?" close={()=>setConfirm(false)}><p className="mb-4 text-sm text-muted">Return to light mode and metric units. Your farm context will stay unchanged.</p><div className="flex gap-2"><button className={primary} onClick={()=>{setDark(false);setImperial(false);setConfirm(false);notify('Display preferences reset')}}>Reset preferences</button><button className={quiet} onClick={()=>setConfirm(false)}>Cancel</button></div></Modal>}
  </>
}

const descriptions: Record<string,string> = {
  analysis:'Set a farm location and crop to explore weather and stage-specific conditions.',
  weather:'Explore recent conditions, historical patterns, and the forecast outlook.',
  calendar:'Follow the growing season from sowing to harvest.',
  risk:'Compare weather-related risks without mixing observations, forecasts, or simulations.',
  alerts:'Review agricultural weather notices and suggested actions.',
  recommendations:'Translate weather and crop-stage information into field decisions.',
  models:'See how weather risk models work and what informs their predictions.',
  sources:'Understand where the data comes from, what it covers, and what is missing.',
  settings:'Manage your workspace preferences and review system availability.',
}
export default function App() {
  const { isAuthenticated, user } = useAuth()
  const workspace = useWorkspace()
  const [now,setNow] = useState(()=>new Date())
  const [context,setContext] = useState<Context>(()=>({district:workspace.district,crop:workspace.crop,sowing:workspace.sowingDate,season:workspace.season}))
  const [page,setPage] = useState(pageFromHash)
  const [dark,setDark] = useState(()=>{try{return window.localStorage.getItem('seasonshield.theme')==='dark'}catch{return false}})
  const [imperial,setImperial] = useState(()=>{try{return window.localStorage.getItem('seasonshield.units')==='imperial'}catch{return false}})
  useEffect(()=>{try{window.localStorage.setItem('seasonshield.theme',dark?'dark':'light')}catch{}},[dark])
  useEffect(()=>{try{window.localStorage.setItem('seasonshield.units',imperial?'imperial':'metric')}catch{}},[imperial])
  const [notifications,setNotifications] = useState<NotificationType[]>([...types])
  const [read,setRead] = useState<Set<string>>(()=>new Set())
  const [plans,setPlans] = useState<SeasonPlan[]>([])
  const [workspaceNotices,setWorkspaceNotices] = useState<InboxItem[]>([])
  const [status,setStatus] = useState(apiBase?'Checking FastAPI…':'Demo mode')
  const [connected,setConnected] = useState(false)
  const [health,setHealth] = useState<HealthResponse | null>(null)
  const [modal,setModal] = useState('')
  const [toast,setToast] = useState('')
  const pageMeta = pages.find(p=>p.id===page) ?? pages[0]
  const demo = !connected
  const { coords } = useResolvedCoords(context)
  useEffect(() => {
    if (workspace.district && workspace.district !== context.district) {
      setContext(current => ({ ...current, district: workspace.district }))
    }
  }, [workspace.district]) // eslint-disable-line react-hooks/exhaustive-deps
  const feed = useAlertFeed({district: context.district, crop: context.crop, sowingDate: context.sowing, latitude: coords?.latitude, longitude: coords?.longitude})
  const alertCount = feed.items.length
  const inbox = [...feed.items,...workspaceNotices.filter(item=>item.district===context.district && item.crop===context.crop)].filter(item=>notifications.includes(item.type)).sort((a,b)=>(b.at?Date.parse(b.at):0)-(a.at?Date.parse(a.at):0))
  const unread = inbox.filter(item=>!read.has(item.id)).length
  const readActions:ReadActions = {isRead:id=>read.has(id),markRead:ids=>setRead(current=>new Set([...current,...ids]))}
  const plan=plans.find(p=>sameFarm(p.original,context)) ?? null
  const update = (value: Partial<Context>) => {
    setContext(current=>({...current,...(value.district && value.district!==current.district?{village:undefined,latitude:undefined,longitude:undefined,acreage:undefined,water:undefined,sharedWater:undefined}:{}),...value}))
    if (value.district) workspace.setDistrict(value.district)
    if (value.crop) workspace.setCrop(value.crop)
    if (value.season) workspace.setSeason(value.season)
    if (value.sowing) workspace.setSowingDate(value.sowing)
  }
  function savePlan(farm:Context) {
    setPlans(current=>{
      const existing=current.find(p=>sameFarm(p.original,farm))
      if (!existing) return [startPlan(farm),...current]
      if (JSON.stringify(farm)===JSON.stringify(existing.current)) return current
      const at=new Date().toISOString()
      const refreshed:SeasonPlan={...existing,current:farm,entries:[{id:at,at,source:'Farm entry',title:'Farm inputs updated',change:`Current sowing date ${farm.sowing}; ${farm.acreage||'unspecified'} acres.`,reason:'The farm form was analyzed again with updated inputs.',action:'Review the working plan against the original.'},...existing.entries]}
      return current.map(p=>p===existing?refreshed:p)
    })
  }
  function saveEntry(next:SeasonPlan) {
    setPlans(current=>{
      const existing=current.find(p=>sameFarm(p.original,next.original))
      return existing ? current.map(p=>p===existing?next:p) : [next,...current]
    })
  }
  function addWorkspaceNotice(item:InboxItem) {
    setWorkspaceNotices(current=>current.some(n=>n.id===item.id)?current:[item,...current])
  }
  function recordForecast(next:SeasonPlan) {
    const entry=next.entries[0]
    setPlans(current=>current.some(p=>sameFarm(p.original,next.original)) ? current.map(p=>sameFarm(p.original,next.original) && !p.entries.some(e=>e.source==='FastAPI forecast' && e.issued===entry.issued) ? {...p,entries:[entry,...p.entries]} : p) : [next,...current])
    addWorkspaceNotice({id:`forecast:${farmPlace(next.current)}:${entry.issued}`,at:entry.issued??entry.at,type:'Forecast update',source:'FastAPI',title:entry.title,description:entry.change,action:entry.action,place:next.current.district,district:next.current.district,crop:next.current.crop,severity:'Informational'})
  }
  function logSimulation(scenario:Scenario) {
    saveEntry(simulatePlan(plan??startPlan(context),scenario))
    setToast('Simulation saved to your season plan')
  }
  function saveRevision(option:string,sowing?:string) {
    const baseline=plan??startPlan(context)
    const at=new Date().toISOString()
    const text=`${option} saved as a working revision. Original plan kept.`
    saveEntry({...baseline,current:{...baseline.current,...(sowing?{sowing}:{})},option,entries:[{id:at,at,source:'Plan revision',title:'Working plan revised',change:text,reason:'You chose this option in the decision comparison.',action:'Verify field and weather conditions before acting.'},...baseline.entries]})
    addWorkspaceNotice({id:`revision:${at}`,at,type:'Plan revision',source:'Workspace',title:'Plan revision saved',description:text,action:'Review the original and revised plans on the dashboard.',place:farmPlace(context),district:context.district,crop:context.crop,severity:'Informational'})
    setToast('Revision saved to your season plan')
  }
  useEffect(()=>{
    const listener=()=>{setPage(pageFromHash());setModal('');window.scrollTo(0,0)}
    window.addEventListener('hashchange',listener)
    return ()=>window.removeEventListener('hashchange',listener)
  },[])
  useEffect(()=>{
    const id=window.setInterval(()=>setNow(new Date()),60000)
    return ()=>window.clearInterval(id)
  },[])
  useEffect(()=>{
    if (!apiBase) return
    const controller=new AbortController()
    v1Api.health(controller.signal).then(h=>{if (!controller.signal.aborted) {setConnected(true);setHealth(h);setStatus(h.status==='healthy'?'FastAPI reachable':'FastAPI degraded')}}).catch(()=>{if (!controller.signal.aborted) {setConnected(false);setHealth(null);setStatus('Offline · backend unreachable')}})
    return ()=>controller.abort()
  },[])
  useEffect(()=>{
    if (!toast) return
    const id=window.setTimeout(()=>setToast(''),3400)
    return ()=>window.clearTimeout(id)
  },[toast])
  const navLink = (p: typeof pages[number]) => <a key={p.id} href={`#${p.id}`} aria-current={p.id===page?'page':undefined} className={`relative flex min-h-11 items-center gap-3 rounded-lg px-3 text-sm ${p.id===page?'bg-sage font-bold text-brand':'font-medium text-muted hover:bg-subtle hover:text-ink'}`}>{p.id===page && <span className="absolute inset-y-2 left-0 w-[3px] rounded-full bg-brand"/>}<Icon name={p.icon} size={18}/><span className="flex-1">{p.title}</span>{p.id==='alerts' && alertCount>0 && <Badge tone="amber">{alertCount}</Badge>}</a>
  const route = () => {
    switch(page) {
      case 'analysis': return <FarmAnalysisPage context={context} update={update} notify={setToast} openAuth={()=>setModal('profile')} onSavePlan={savePlan}/>
      case 'weather': return <WeatherIntelligencePage context={context} imperial={imperial} inspector={<ApiInspector context={context} resolvedCoords={coords} endpoints={['/weather','/weather/historical','/weather/forecast','/dry-spells']}/>}/>
      case 'calendar': return <CropCalendarPage context={context} update={update} now={now} notify={setToast} inspector={<ApiInspector context={context} resolvedCoords={coords} endpoints={['/crop-stages','/dry-spells']}/>}/>
      case 'risk': return <RiskAssessmentPage context={context} now={now} notify={setToast} inspector={<ApiInspector context={context} resolvedCoords={coords} endpoints={['/risk','/hybrid-risk','/ml/predict-risk','/dry-spells']}/>}/>
      case 'alerts': return <AlertsAdvisoriesPage context={context} guestFeed={feed} {...readActions} notify={setToast} openAuth={()=>setModal('profile')} inspector={<ApiInspector context={context} resolvedCoords={coords} endpoints={['/alerts']}/>}/>
      case 'recommendations': return <RecommendationsPage context={plan?.current??context} notify={setToast} openAuth={()=>setModal('profile')} inspector={<ApiInspector context={context} resolvedCoords={coords} endpoints={['/recommendations','/crop-varieties']}/>}/>
      case 'models': return <ModelExplainabilityPage context={context} inspector={<ApiInspector context={context} resolvedCoords={coords} endpoints={['/ml/models','/ml/predict-risk']}/>}/>
      case 'sources': return <DataSourcesPage inspector={<ApiInspector endpoints={['/','/health','/districts','/villages','/location','/ml/models']}/>}/>
      case 'settings': return <SettingsPage context={context} update={update} imperial={imperial} setImperial={setImperial} dark={dark} setDark={setDark} status={status} health={health} notify={setToast} notifications={notifications} setNotifications={setNotifications} openAuth={()=>setModal('profile')}/>
      default: return <DashboardPage context={context} now={now} imperial={imperial} status={status} health={health} alerts={feed.items} farmContextBar={<FarmContext context={context} update={update} now={now}/>} notify={setToast} openAuth={()=>setModal('profile')}/>
    }
  }
  return <div data-theme={dark?'dark':'light'} className="min-h-dvh bg-paper text-ink">
    <a href="#main-content" onClick={e=>{e.preventDefault();document.getElementById('main-content')?.focus()}} className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 focus:rounded focus:bg-panel focus:p-3">Skip to content</a>
    <aside className="fixed inset-y-0 left-0 z-30 hidden w-[242px] flex-col border-r border-line bg-panel lg:flex">
      <a href="#dashboard" className="flex min-h-[74px] shrink-0 items-center gap-2.5 border-b border-line px-5"><span className="grid size-10 shrink-0 place-items-center rounded-xl bg-forest text-lime"><Icon name="logo" size={25}/></span><span><strong className="block font-heading text-[21px] leading-[1.1] font-extrabold tracking-[-.045em]">SeasonShield</strong><span className="mt-1 block text-xs font-semibold text-muted">Climate Intelligence</span></span></a>
      <nav aria-label="Main navigation" className="min-h-0 flex-1 space-y-3 overflow-y-auto px-3.5 py-4">{[...new Set(pages.map(p=>p.group))].map(group=><div key={group}><p className="mb-1 px-3 text-xs leading-5 font-bold tracking-[.085em] text-muted uppercase">{group}</p><div className="space-y-px">{pages.filter(p=>p.group===group).map(navLink)}</div></div>)}</nav>
      <div className="shrink-0 border-t border-line p-3.5"><div className="flex items-center justify-between gap-1.5 rounded-lg border border-line bg-subtle px-2.5 py-2 text-xs font-semibold text-muted"><span className="flex items-center gap-2"><span className={`size-2 rounded-full ${connected?'bg-[#5e9a6f]':'bg-[#c1852f]'}`}/>{status}</span><span title="Frontend version">UI 1.0</span></div><button onClick={()=>setModal('profile')} className="mt-2 flex min-h-11 w-full items-center gap-2 rounded-lg px-1 text-left hover:bg-subtle"><span className="grid size-8 place-items-center rounded-full bg-sage text-xs font-bold text-brand">{isAuthenticated && user ? user.display_name.slice(0,2).toUpperCase() : 'SS'}</span><span className="flex-1"><strong className="block text-sm leading-4">{isAuthenticated && user ? user.display_name : 'Farm workspace'}</strong><span className="text-xs text-muted">{isAuthenticated ? 'Signed in' : 'Guest access'}</span></span><Icon name="more" size={17} className="text-muted"/></button></div>
    </aside>
    <div className="lg:ml-[242px]">
      <header className="sticky top-0 z-20 flex min-h-[62px] items-center justify-between gap-2 border-b border-line bg-panel px-3.5 sm:px-6 lg:min-h-[74px] xl:px-8">
        <div className="hidden items-center gap-2 text-sm lg:flex"><span className="text-muted">{pageMeta.group}</span><Icon name="right" size={14} className="text-muted"/><strong>{pageMeta.title}</strong></div>
        <a href="#dashboard" className="flex min-h-11 items-center gap-2 lg:hidden"><span className="grid size-8 place-items-center rounded-lg bg-forest text-lime"><Icon name="logo" size={20}/></span><strong className="font-heading text-lg font-extrabold tracking-tight">SeasonShield</strong></a>
        <div className="flex shrink-0 items-center gap-1.5 sm:gap-2.5"><span className="hidden min-h-11 items-center gap-2 px-2 text-sm font-medium text-muted sm:flex"><Icon name="calendar" size={17}/>{now.toLocaleDateString('en-IN',{day:'numeric',month:'short',year:'numeric'})}</span><button type="button" aria-haspopup="dialog" aria-expanded={modal==='notifications'} aria-controls={modal==='notifications'?'notification-center':undefined} aria-label={`Notifications: ${unread} unread`} onClick={()=>setModal('notifications')} className={`${quiet} relative size-11 px-0`}><Icon name="bell" size={19}/>{unread>0 && <span className="absolute -top-1.5 -right-1 grid h-5 min-w-5 place-items-center rounded-full bg-forest px-1 text-xs font-bold text-white">{unread>99?'99+':unread}</span>}</button><button type="button" aria-label="Guest profile" onClick={()=>setModal('profile')} className="grid size-11 place-items-center rounded-full border border-line bg-sage text-xs font-bold text-brand hover:border-brand">SS</button></div>
      </header>
      <main id="main-content" tabIndex={-1} className="mx-auto grid min-w-0 max-w-[1500px] grid-cols-[minmax(0,1fr)] gap-4 px-3.5 pt-4 pb-24 outline-none sm:px-6 sm:pt-5 lg:pb-8 xl:px-8 xl:pt-6" key={page}>
        {page!=='dashboard' && <><div className="rounded-2xl border border-line bg-panel p-4 sm:p-6"><div className="mb-3 inline-flex items-center gap-2 text-xs font-bold tracking-[.1em] text-brand uppercase"><Icon name={pageMeta.icon} size={16}/>{pageMeta.group}</div><h1 className="font-heading text-[32px] leading-[1.1] font-extrabold tracking-[-.045em] sm:text-[41px]">{pageMeta.title}</h1><p className="mt-2 max-w-xl text-sm leading-6 text-muted">{descriptions[page]}</p></div>{!['analysis','sources','settings'].includes(page) && <FarmContext context={context} update={update} now={now} compact/>}</>}
        {route()}
      </main>
    </div>
    <nav aria-label="Mobile navigation" className="fixed inset-x-0 bottom-0 z-30 grid grid-cols-5 border-t border-line bg-panel px-1 pb-[env(safe-area-inset-bottom)] lg:hidden">{pages.filter(p=>p.short).map(p=><a href={`#${p.id}`} key={p.id} aria-current={page===p.id?'page':undefined} className={`flex min-h-14 flex-col items-center justify-center gap-0.5 rounded-md text-xs font-semibold ${page===p.id?'bg-sage text-brand':'text-muted'}`}><Icon name={p.icon} size={19}/>{p.short}</a>)}<button onClick={()=>setModal('more')} aria-haspopup="dialog" aria-expanded={modal==='more'} className={`flex min-h-14 flex-col items-center justify-center gap-0.5 rounded-md text-xs font-semibold ${!pageMeta.short?'bg-sage text-brand':'text-muted'}`}><Icon name="more" size={20}/>More</button></nav>
    {modal==='more' && <Modal title="More pages" close={()=>setModal('')}><nav aria-label="More pages" className="grid gap-1" onClick={()=>setModal('')}>{pages.filter(p=>!p.short).map(navLink)}</nav></Modal>}
    {modal==='notifications' && <NotificationCenter items={inbox} unread={unread} feed={feed} close={()=>setModal('')} {...readActions}/>}
    {modal==='profile' && <AuthModal close={()=>setModal('')} notify={setToast}/>}
    {toast && <div className="fixed right-4 bottom-20 z-40 flex items-center gap-2 rounded-xl bg-forest px-4 py-3 text-sm font-semibold text-white shadow-lg lg:bottom-5" role="status"><Icon name="check" size={18}/>{toast}</div>}
  </div>
}
