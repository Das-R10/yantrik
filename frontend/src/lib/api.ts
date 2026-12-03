import axios from 'axios'
import { useAuthStore } from './store'

/**
 * Resolve the HTTP API base URL from VITE_API_URL, defaulting to same-origin '/api'
 * for Vite dev proxy, Electron Desktop, and single-origin FastAPI hosting.
 */
export function getApiBaseUrl(rawApiUrl: string | undefined = import.meta.env.VITE_API_URL): string {
  const cleaned = (rawApiUrl || '').trim().replace(/\/+$/, '')
  if (!cleaned) return '/api'
  return cleaned.endsWith('/api') ? cleaned : `${cleaned}/api`
}

/**
 * Resolve a WebSocket URL for /api endpoints.
 * Cross-origin static hosts like Netlify cannot proxy WebSockets, so staging/split
 * deployments use VITE_WS_URL (or derive ws/wss from VITE_API_URL).
 */
export function getWsUrl(
  apiSubpath: string,
  rawWsUrl: string | undefined = import.meta.env.VITE_WS_URL,
  rawApiUrl: string | undefined = import.meta.env.VITE_API_URL,
): string {
  const normalizedSubpath = apiSubpath.startsWith('/') ? apiSubpath : `/${apiSubpath}`

  const explicitWs = (rawWsUrl || '').trim().replace(/\/+$/, '')
  if (explicitWs) {
    const base = explicitWs.endsWith('/api') ? explicitWs : `${explicitWs}/api`
    return `${base}${normalizedSubpath}`
  }

  const cleanedApi = (rawApiUrl || '').trim().replace(/\/+$/, '')
  if (cleanedApi && /^https?:\/\//i.test(cleanedApi)) {
    const wsOrigin = cleanedApi.replace(/^http/i, 'ws')
    const base = wsOrigin.endsWith('/api') ? wsOrigin : `${wsOrigin}/api`
    return `${base}${normalizedSubpath}`
  }

  const proto = window.location.protocol === 'https:' ? 'wss' : 'ws'
  return `${proto}://${window.location.host}/api${normalizedSubpath}`
}

export const API_BASE_URL = getApiBaseUrl()

const api = axios.create({
  baseURL: API_BASE_URL,
  timeout: 30000,
})

api.interceptors.request.use((config) => {
  const token = useAuthStore.getState().token || localStorage.getItem('yantrik_token')
  if (token) {
    config.headers.Authorization = `Bearer ${token}`
  }
  return config
})

api.interceptors.response.use(
  (response) => response,
  (error) => {
    if (error.response?.status === 401) {
      const url = error.config?.url || ''
      if (!url.includes('/auth/login') && !url.includes('/auth/signup')) {
        useAuthStore.getState().logout()
      }
    }
    return Promise.reject(error)
  }
)

export default api
