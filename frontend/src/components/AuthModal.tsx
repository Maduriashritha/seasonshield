/**
 * Sign-in / Register / Account modal connected to real V2 endpoints:
 * - POST /api/v2/auth/token
 * - POST /api/v2/auth/register
 * Does not call /api/v2/auth/me (not present on backend).
 */

import { useState, type FormEvent } from 'react'
import { useAuth } from '../contexts/AuthContext'
import { useWorkspace } from '../contexts/WorkspaceContext'
import { apiBase } from '../lib/api'
import { Badge, Icon, Modal, Notice, field, primary, quiet } from './ui'

export function AuthModal({ close, notify }: { close: () => void; notify: (msg: string) => void }) {
  const { isAuthenticated, isLoading, user, expiresAtMs, authError, clearAuthError, login, register, logout } = useAuth()
  const { farms } = useWorkspace()
  const [mode, setMode] = useState<'login' | 'register'>('login')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [displayName, setDisplayName] = useState('')
  const [localError, setLocalError] = useState('')

  async function handleSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    setLocalError('')
    clearAuthError()
    if (!email.trim() || !password) {
      setLocalError('Enter your email and password.')
      return
    }
    if (mode === 'register' && (!displayName.trim() || password.length < 8)) {
      setLocalError('Provide a display name and a password of at least 8 characters.')
      return
    }
    try {
      if (mode === 'login') {
        await login({ email: email.trim(), password })
        notify('Signed in to SeasonShield')
      } else {
        await register({ email: email.trim(), password, display_name: displayName.trim(), preferred_lang: 'en' })
        notify('Account created and signed in')
      }
      close()
    } catch {
      // Error surfaced via authError
    }
  }

  if (isAuthenticated && user) {
    return (
      <Modal title="Farm workspace account" close={close}>
        <div className="grid gap-3 text-sm">
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-line bg-subtle p-3">
            <div>
              <strong className="block font-heading text-base">{user.display_name}</strong>
              <span className="text-muted">{user.email}</span>
            </div>
            <Badge tone="green">Signed in</Badge>
          </div>
          <dl className="divide-y divide-line">
            <div className="flex justify-between gap-2 py-2">
              <dt className="text-muted">Saved farms</dt>
              <dd className="font-semibold">{farms.length}</dd>
            </div>
            <div className="flex justify-between gap-2 py-2">
              <dt className="text-muted">Session expires</dt>
              <dd className="font-semibold">
                {expiresAtMs ? new Date(expiresAtMs).toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit' }) : '—'}
              </dd>
            </div>
          </dl>
          <div className="flex flex-wrap gap-2 pt-1">
            <a className={quiet} href="#settings" onClick={close}>Open settings</a>
            <button
              type="button"
              className={primary}
              onClick={() => { logout(); notify('Signed out'); close() }}
            >
              Sign out
            </button>
          </div>
        </div>
      </Modal>
    )
  }

  return (
    <Modal title={mode === 'login' ? 'Sign in to SeasonShield' : 'Create account'} close={close}>
      {!apiBase ? (
        <Notice>Set <code>VITE_API_BASE_URL</code> in <code>.env.local</code> to sign in to the V2 backend.</Notice>
      ) : (
        <form onSubmit={handleSubmit} className="grid gap-3">
          <p className="text-sm text-muted">
            Sign in to save farms, view persistent V2 alerts &amp; inbox read state, and manage season plans. Guest V1 features remain usable without an account.
          </p>
          <div className="inline-flex w-fit rounded-lg bg-subtle p-0.5">
            {(['login', 'register'] as const).map(tab => (
              <button
                key={tab}
                type="button"
                onClick={() => { setMode(tab); setLocalError(''); clearAuthError() }}
                className={`min-h-10 rounded-md px-3 text-sm font-semibold ${mode === tab ? 'bg-panel text-brand shadow-panel' : 'text-muted'}`}
              >
                {tab === 'login' ? 'Sign in' : 'Register'}
              </button>
            ))}
          </div>
          {mode === 'register' && (
            <label className="grid gap-1 text-sm font-semibold">
              Display name
              <input className={field} value={displayName} onChange={e => setDisplayName(e.target.value)} maxLength={120} required />
            </label>
          )}
          <label className="grid gap-1 text-sm font-semibold">
            Email
            <input className={field} type="email" value={email} onChange={e => setEmail(e.target.value)} autoComplete="email" required />
          </label>
          <label className="grid gap-1 text-sm font-semibold">
            Password
            <input className={field} type="password" value={password} onChange={e => setPassword(e.target.value)} minLength={mode === 'register' ? 8 : 1} autoComplete={mode === 'login' ? 'current-password' : 'new-password'} required />
          </label>
          {(localError || authError) && (
            <p role="alert" className="rounded-lg bg-[#fbe8e4] p-3 text-sm font-semibold text-[#8b382e]">
              {localError || authError}
            </p>
          )}
          <div className="flex flex-wrap gap-2 pt-1">
            <button type="submit" disabled={isLoading} className={primary}>
              {isLoading ? 'Please wait…' : mode === 'login' ? 'Sign in' : 'Create account'}
              <Icon name="arrow" size={16} />
            </button>
            <button type="button" className={quiet} onClick={close}>Continue as guest</button>
          </div>
        </form>
      )}
    </Modal>
  )
}
