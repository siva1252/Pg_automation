/** Thin fetch wrapper for the Django API: session cookie + CSRF header, JSON in/out, readable errors. */

export class ApiError extends Error {
  status: number
  data: unknown
  constructor(status: number, message: string, data: unknown) {
    super(message)
    this.status = status
    this.data = data
  }
}

type Params = Record<string, string | number | boolean | undefined | null>

function getCookie(name: string): string {
  const match = document.cookie.split('; ').find((c) => c.startsWith(name + '='))
  return match ? decodeURIComponent(match.split('=')[1]) : ''
}

/** DRF errors come as {detail} or {field: [msgs]}; turn either into one readable line. */
function messageFrom(data: unknown, fallback: string): string {
  if (!data || typeof data !== 'object') return fallback
  const d = data as Record<string, unknown>
  if (typeof d.detail === 'string') return d.detail
  const parts = Object.entries(d).map(([field, v]) => {
    const msg = Array.isArray(v) ? v.join(' ') : String(v)
    return field === 'non_field_errors' ? msg : `${field.replace(/_/g, ' ')}: ${msg}`
  })
  return parts.join(' · ') || fallback
}

export async function api<T = unknown>(
  path: string,
  opts: { method?: string; body?: unknown; params?: Params } = {},
): Promise<T> {
  const method = opts.method ?? 'GET'
  const url = new URL('/api' + path, window.location.origin)
  for (const [k, v] of Object.entries(opts.params ?? {})) {
    if (v !== undefined && v !== null && v !== '') url.searchParams.set(k, String(v))
  }
  const headers: Record<string, string> = { Accept: 'application/json' }
  if (opts.body !== undefined) headers['Content-Type'] = 'application/json'
  if (method !== 'GET') headers['X-CSRFToken'] = getCookie('csrftoken')

  const res = await fetch(url, {
    method,
    headers,
    credentials: 'same-origin',
    body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
  })
  if (res.status === 204) return undefined as T
  const data = await res.json().catch(() => null)
  if (!res.ok) {
    if (res.status === 401 || res.status === 403) window.dispatchEvent(new Event('auth:check'))
    throw new ApiError(res.status, messageFrom(data, `Request failed (${res.status})`), data)
  }
  return data as T
}

export const ensureCsrf = () => api('/auth/csrf/')
