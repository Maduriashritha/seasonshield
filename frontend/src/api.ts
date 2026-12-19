/**
 * Compatibility facade re-exporting the centralized typed SeasonShield API client.
 * Zero duplicate transport logic lives here; see ./lib/api/*.
 */

import { apiBase, apiRequest } from './lib/api'
import type { Endpoint, QueryParams } from './lib/api'

export { ApiError, apiBase, apiRequest, configureApiAuth, v1Api, v2Api } from './lib/api'
export type { Endpoint, HttpMethod, QueryParams, V1Endpoint } from './lib/api'

export function request(
  endpoint: Endpoint,
  query: QueryParams = {},
  signal?: AbortSignal,
): Promise<unknown> {
  return apiRequest<unknown>(endpoint, { query, signal })
}

export { apiBase as defaultBase }
