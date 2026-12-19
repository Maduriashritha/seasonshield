/**
 * Centralized HTTP transport for SeasonShield V1 and V2 (/api/v2/*) APIs.
 * Supports GET, POST, PUT, PATCH, DELETE, JSON bodies, query serialization,
 * Bearer JWT injection, standardized ApiError, timeouts, and 401 handling.
 */

import type { HttpMethod, QueryParams } from './types'

export const apiBase =
  (import.meta.env.VITE_API_BASE_URL as string | undefined)?.trim().replace(/\/+$/, '') || ''

export const DEFAULT_TIMEOUT_MS = 8_000
export const EXTENDED_TIMEOUT_MS = 25_000

const STATUS_MESSAGES: Record<number, string> = {
  400: 'The service could not accept these inputs.',
  401: 'Authentication is required or your session expired.',
  403: 'You do not have permission to access this resource.',
  404: 'No matching endpoint or record was found.',
  409: 'This request conflicts with an existing record.',
  422: 'The service did not recognize the submitted fields. Check the FastAPI contract.',
  500: 'The service encountered an internal error.',
  503: 'The service or required dependency is temporarily unavailable.',
}

export class ApiError extends Error {
  readonly status: number
  readonly detail?: string
  readonly requestId?: string
  readonly isTimeout: boolean

  constructor(
    message: string,
    status: number,
    options?: { detail?: string; requestId?: string; isTimeout?: boolean },
  ) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.detail = options?.detail
    this.requestId = options?.requestId
    this.isTimeout = options?.isTimeout ?? false
  }

  get isUnauthorized(): boolean {
    return this.status === 401
  }

  get isUnavailable(): boolean {
    return this.status === 0 || this.status === 503
  }
}

let tokenGetter: () => string | null = () => null
let unauthorizedHandler: (() => void) | null = null

export function configureApiAuth(config: {
  getToken: () => string | null
  onUnauthorized?: () => void
}): void {
  tokenGetter = config.getToken
  unauthorizedHandler = config.onUnauthorized ?? null
}

export type RequestOptions = {
  method?: HttpMethod
  query?: QueryParams
  body?: unknown
  signal?: AbortSignal
  timeoutMs?: number
  auth?: boolean
}

function buildUrl(path: string, query?: QueryParams): string {
  const normalizedPath = path.startsWith('/') ? path : `/${path}`
  const params = new URLSearchParams()
  if (query) {
    for (const [key, value] of Object.entries(query)) {
      if (value === undefined || value === null || value === '') continue
      params.append(key, String(value))
    }
  }
  const qs = params.toString()
  return `${apiBase}${normalizedPath}${qs ? `?${qs}` : ''}`
}

async function parseErrorDetail(response: Response): Promise<string | undefined> {
  const contentType = response.headers.get('content-type') || ''
  if (!contentType.includes('application/json')) return undefined
  try {
    const payload = (await response.json()) as { detail?: unknown }
    if (typeof payload.detail === 'string' && payload.detail.trim()) return payload.detail.trim()
    if (Array.isArray(payload.detail)) {
      const msgs = payload.detail
        .map(item =>
          item && typeof item === 'object' && 'msg' in item
            ? String((item as { msg: unknown }).msg)
            : '',
        )
        .filter(Boolean)
      if (msgs.length) return msgs.join('; ')
    }
  } catch {
    return undefined
  }
  return undefined
}

export async function apiRequest<T = unknown>(
  path: string,
  options: RequestOptions = {},
): Promise<T> {
  if (!apiBase) {
    throw new ApiError('No FastAPI base URL is configured.', 0)
  }

  const {
    method = 'GET',
    query,
    body,
    signal,
    timeoutMs = DEFAULT_TIMEOUT_MS,
    auth = false,
  } = options

  const headers: Record<string, string> = { Accept: 'application/json' }
  const hasJsonBody = body !== undefined && method !== 'GET'
  if (hasJsonBody) {
    headers['Content-Type'] = 'application/json'
  }

  const token = tokenGetter()
  if (auth) {
    if (!token) {
      unauthorizedHandler?.()
      throw new ApiError('401 · Please sign in to access this resource.', 401)
    }
    headers['Authorization'] = `Bearer ${token}`
  } else if (token && path.startsWith('/api/v2/')) {
    headers['Authorization'] = `Bearer ${token}`
  }

  const controller = new AbortController()
  const abortExternal = () => controller.abort()
  if (signal?.aborted) abortExternal()
  signal?.addEventListener('abort', abortExternal, { once: true })
  const timer = globalThis.setTimeout(abortExternal, timeoutMs)

  try {
    const response = await fetch(buildUrl(path, query), {
      method,
      headers,
      body: hasJsonBody ? JSON.stringify(body) : undefined,
      signal: controller.signal,
    })

    if (!response.ok) {
      const detail = await parseErrorDetail(response)
      const requestId = response.headers.get('X-Request-ID') ?? undefined
      const fallbackMsg =
        STATUS_MESSAGES[response.status] ?? 'The service could not complete this request.'
      const message = `${response.status} · ${detail ?? fallbackMsg}`
      if (response.status === 401 && (auth || path.startsWith('/api/v2/'))) {
        unauthorizedHandler?.()
      }
      throw new ApiError(message, response.status, { detail, requestId })
    }

    if (response.status === 204) {
      return undefined as T
    }
    return (await response.json()) as T
  } catch (err) {
    if (err instanceof ApiError) throw err
    if (controller.signal.aborted && !signal?.aborted) {
      throw new ApiError('The service did not respond in time. Try again.', 0, {
        isTimeout: true,
      })
    }
    const message = err instanceof Error ? err.message : 'Network error.'
    throw new ApiError(message, 0)
  } finally {
    globalThis.clearTimeout(timer)
    signal?.removeEventListener('abort', abortExternal)
  }
}
