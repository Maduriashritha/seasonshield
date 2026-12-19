/**
 * SeasonShield V2 JWT Authentication Context.
 *
 * Uses ONLY the real backend endpoints:
 * - POST /api/v2/auth/register -> TokenResponse { access_token, token_type, expires_in, user }
 * - POST /api/v2/auth/token    -> TokenResponse { access_token, token_type, expires_in, user }
 *
 * Intentionally does NOT call /api/v2/auth/me (does not exist on backend).
 * Persists token + user snapshot in sessionStorage with explicit expiry validation
 * and auto-clears on any HTTP 401 from V2 routes.
 */

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from 'react'
import { ApiError, configureApiAuth, v2Api } from '../lib/api'
import type { LoginRequest, RegisterRequest, TokenResponse, UserOut } from '../lib/api'

const STORAGE_KEY = 'seasonshield.auth.v1'

type StoredSession = {
  access_token: string
  expires_at_ms: number
  user: UserOut
}

function readStoredSession(): StoredSession | null {
  try {
    const raw = window.sessionStorage.getItem(STORAGE_KEY)
    if (!raw) return null
    const parsed = JSON.parse(raw) as Partial<StoredSession>
    if (
      typeof parsed.access_token !== 'string' ||
      typeof parsed.expires_at_ms !== 'number' ||
      !parsed.user ||
      typeof parsed.user.id !== 'string'
    ) {
      window.sessionStorage.removeItem(STORAGE_KEY)
      return null
    }
    if (Date.now() >= parsed.expires_at_ms) {
      window.sessionStorage.removeItem(STORAGE_KEY)
      return null
    }
    return parsed as StoredSession
  } catch {
    return null
  }
}

function writeStoredSession(session: StoredSession | null): void {
  try {
    if (!session) {
      window.sessionStorage.removeItem(STORAGE_KEY)
    } else {
      window.sessionStorage.setItem(STORAGE_KEY, JSON.stringify(session))
    }
  } catch {
    // Ignore storage quota or private-mode restrictions.
  }
}

export type AuthContextValue = {
  isAuthenticated: boolean
  isLoading: boolean
  token: string | null
  user: UserOut | null
  expiresAtMs: number | null
  authError: string | null
  login: (credentials: LoginRequest) => Promise<TokenResponse>
  register: (payload: RegisterRequest) => Promise<TokenResponse>
  logout: () => void
  clearAuthError: () => void
}

const AuthContext = createContext<AuthContextValue | null>(null)

export function AuthProvider({ children }: { children: ReactNode }) {
  const [session, setSession] = useState<StoredSession | null>(() => readStoredSession())
  const [isLoading, setIsLoading] = useState(false)
  const [authError, setAuthError] = useState<string | null>(null)
  const tokenRef = useRef<string | null>(session?.access_token ?? null)
  tokenRef.current = session?.access_token ?? null

  const logout = useCallback(() => {
    tokenRef.current = null
    setSession(null)
    writeStoredSession(null)
  }, [])

  useEffect(() => {
    configureApiAuth({
      getToken: () => tokenRef.current,
      onUnauthorized: () => {
        tokenRef.current = null
        setSession(null)
        writeStoredSession(null)
        setAuthError('Your session expired or was rejected. Please sign in again.')
      },
    })
  }, [])

  // Auto-logout when the JWT expiration timestamp passes
  useEffect(() => {
    if (!session) return
    const remainingMs = session.expires_at_ms - Date.now()
    if (remainingMs <= 0) {
      logout()
      return
    }
    const timer = window.setTimeout(logout, remainingMs)
    return () => window.clearTimeout(timer)
  }, [session, logout])

  const persistToken = useCallback((res: TokenResponse) => {
    const next: StoredSession = {
      access_token: res.access_token,
      expires_at_ms: Date.now() + res.expires_in * 1000,
      user: res.user,
    }
    tokenRef.current = next.access_token
    setSession(next)
    writeStoredSession(next)
  }, [])

  const login = useCallback(
    async (credentials: LoginRequest): Promise<TokenResponse> => {
      setIsLoading(true)
      setAuthError(null)
      try {
        const res = await v2Api.auth.login(credentials)
        persistToken(res)
        return res
      } catch (err) {
        const msg = err instanceof ApiError ? err.message : 'Unable to sign in.'
        setAuthError(msg)
        throw err
      } finally {
        setIsLoading(false)
      }
    },
    [persistToken],
  )

  const register = useCallback(
    async (payload: RegisterRequest): Promise<TokenResponse> => {
      setIsLoading(true)
      setAuthError(null)
      try {
        const res = await v2Api.auth.register(payload)
        persistToken(res)
        return res
      } catch (err) {
        const msg = err instanceof ApiError ? err.message : 'Unable to create account.'
        setAuthError(msg)
        throw err
      } finally {
        setIsLoading(false)
      }
    },
    [persistToken],
  )

  const value = useMemo<AuthContextValue>(
    () => ({
      isAuthenticated: !!session,
      isLoading,
      token: session?.access_token ?? null,
      user: session?.user ?? null,
      expiresAtMs: session?.expires_at_ms ?? null,
      authError,
      login,
      register,
      logout,
      clearAuthError: () => setAuthError(null),
    }),
    [session, isLoading, authError, login, register, logout],
  )

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext)
  if (!ctx) throw new Error('useAuth must be used inside <AuthProvider>.')
  return ctx
}

/** Route/section guard for owner-scoped V2 features (farms, alerts inbox, plans, push). */
export function RequireAuth({
  children,
  fallback,
}: {
  children: ReactNode
  fallback: ReactNode
}) {
  const { isAuthenticated } = useAuth()
  return <>{isAuthenticated ? children : fallback}</>
}
