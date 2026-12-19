/**
 * Shared Figma Make UI primitives extracted verbatim so all Phase 2 live pages
 * keep identical visual styling, typography, spacing, and accessibility.
 */

import { useEffect, useRef, type ReactNode } from 'react'

export const icons: Record<string, ReactNode> = {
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

export function Icon({ name, size = 20, className = '' }: { name: string; size?: number; className?: string }) {
  return (
    <svg
      className={`shrink-0 ${className}`}
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.65"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      {icons[name] ?? icons.info}
    </svg>
  )
}

export const panel = 'rounded-2xl border border-line bg-panel shadow-panel min-w-0'
export const field = 'min-h-11 w-full min-w-0 rounded-lg border border-line bg-panel px-3 text-sm text-ink hover:border-brand focus-visible:outline-brand'
export const button = 'inline-flex min-h-11 items-center justify-center gap-2 rounded-lg px-3.5 text-sm font-semibold transition-colors'
export const primary = `${button} bg-forest text-white hover:bg-[#285c49]`
export const quiet = `${button} border border-line bg-panel text-ink hover:bg-sage`
export const pillStyles: Record<string, string> = {
  green: 'bg-sage text-brand',
  amber: 'bg-[#fff1da] text-[#75470b]',
  blue: 'bg-[#e8f1fa] text-[#315774]',
  red: 'bg-[#fbe8e4] text-[#8b382e]',
  neutral: 'bg-subtle text-muted',
}

export function Badge({ children, tone = 'neutral' }: { children: ReactNode; tone?: string }) {
  return (
    <span className={`inline-flex max-w-full items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-semibold ${pillStyles[tone] ?? pillStyles.neutral}`}>
      {children}
    </span>
  )
}

export function Panel({ children, className = '' }: { children: ReactNode; className?: string }) {
  return <section className={`${panel} ${className}`}>{children}</section>
}

export function Title({ title, description, action }: { title: string; description?: string; action?: ReactNode }) {
  return (
    <div className="flex flex-wrap items-start justify-between gap-2">
      <div>
        <h2 className="font-heading text-[19px] font-extrabold tracking-[-.025em]">{title}</h2>
        {description && <p className="mt-1 text-sm text-muted">{description}</p>}
      </div>
      {action}
    </div>
  )
}

export function Empty({ title, text, icon = 'info', action }: { title: string; text: string; icon?: string; action?: ReactNode }) {
  return (
    <div className="rounded-xl border border-dashed border-line bg-subtle px-5 py-7 text-center">
      <span className="mx-auto inline-flex rounded-xl border border-line bg-panel p-3 text-brand">
        <Icon name={icon} />
      </span>
      <h3 className="mt-3 font-heading text-base font-extrabold">{title}</h3>
      <p className="mx-auto mt-1 max-w-lg text-sm leading-6 text-muted">{text}</p>
      {action && <div className="mt-3">{action}</div>}
    </div>
  )
}

export function Notice({ children }: { children: ReactNode }) {
  return (
    <div className="flex items-start gap-3 rounded-xl border border-line bg-subtle p-4 text-sm leading-6 text-muted">
      <Icon name="info" size={19} className="mt-0.5 text-brand" />
      <div className="min-w-0">{children}</div>
    </div>
  )
}

export function Select({ label, value, options, onChange }: { label: string; value: string; options: string[]; onChange: (value: string) => void }) {
  return (
    <label className="grid min-w-0 gap-1.5 text-sm font-semibold">
      {label}
      <select className={field} value={value} onChange={e => onChange(e.target.value)}>
        {options.map(option => <option key={option} value={option}>{option}</option>)}
      </select>
    </label>
  )
}

export function LoadingCard({ label }: { label: string }) {
  return (
    <div role="status" className={`${panel} grid gap-2 p-5 text-sm text-muted`}>
      <span>{label}</span>
      <div className="h-2.5 w-2/3 animate-pulse rounded-full bg-line" />
      <div className="h-2.5 w-1/2 animate-pulse rounded-full bg-line" />
    </div>
  )
}

export function ErrorCard({ title, error, onRetry }: { title: string; error: string; onRetry?: () => void }) {
  return (
    <div role="alert" className={`${panel} p-4`}>
      <Empty
        icon="shield"
        title={title}
        text={error}
        action={onRetry ? <button type="button" className={quiet} onClick={onRetry}>Retry</button> : undefined}
      />
    </div>
  )
}

export function Modal({ title, children, close }: { title: string; children: ReactNode; close: () => void }) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => { ref.current?.showModal() }, [])
  return (
    <dialog
      ref={ref}
      onClose={close}
      onClick={e => { if (e.target === e.currentTarget) close() }}
      aria-label={title}
      className="fixed inset-0 m-auto max-h-[85dvh] w-[calc(100%-2rem)] max-w-lg overflow-auto rounded-2xl border border-line bg-panel p-5 text-ink shadow-xl backdrop:bg-[#102b25]/55"
    >
      <div className="mb-3 flex items-center justify-between gap-4">
        <h2 className="font-heading text-xl font-extrabold">{title}</h2>
        <button className={quiet} onClick={close} aria-label="Close dialog"><Icon name="close" size={18} /></button>
      </div>
      {children}
    </dialog>
  )
}

export function Legend({ color, children, dash = false }: { color: string; children: ReactNode; dash?: boolean }) {
  return (
    <span className="inline-flex items-center gap-1.5">
      <span className={dash ? 'w-4 border-t-2 border-dashed' : 'size-2.5 rounded-full'} style={dash ? { borderColor: color } : { background: color }} />
      {children}
    </span>
  )
}
