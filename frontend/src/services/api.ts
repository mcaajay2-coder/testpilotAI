/// <reference types="vite/client" />
import { useAuthStore } from "@/stores/auth"

const API_URL = import.meta.env.VITE_API_URL || "http://localhost:8000/api"

export interface BrowserInput {
  kind: "click" | "dblclick" | "type" | "key" | "scroll" | "navigate" | "back" | "forward" | "reload"
  x?: number
  y?: number
  dx?: number
  dy?: number
  text?: string
  key?: string
  url?: string
}

function getHeaders(): HeadersInit {
  const token = useAuthStore.getState().token
  const headers: HeadersInit = { "Content-Type": "application/json" }
  if (token) {
    headers["Authorization"] = `Bearer ${token}`
  }
  return headers
}

async function handleResponse(res: Response) {
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }))
    const detail = typeof err.detail === "string" ? err.detail : JSON.stringify(err.detail)
    throw new Error(detail || `Request failed: ${res.status}`)
  }
  if (res.status === 204) return null
  return res.json()
}

/**
 * Downloads and saves an authenticated file. Plain links cannot send the bearer
 * token, so the file is fetched with the token and saved from a blob URL.
 */
function authHeader(): Record<string, string> {
  const token = useAuthStore.getState().token
  return token ? { Authorization: `Bearer ${token}` } : {}
}

async function downloadAuthenticated(path: string, filename: string) {
  const res = await fetch(`${API_URL}${path}`, { headers: authHeader() })
  if (!res.ok) throw new Error(`Download failed: ${res.status}`)
  const blob = await res.blob()
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement("a")
  anchor.href = url
  anchor.download = filename
  document.body.appendChild(anchor)
  anchor.click()
  anchor.remove()
  URL.revokeObjectURL(url)
}

/** Loads an authenticated image (e.g. screenshot evidence) and returns a blob URL. */
async function authenticatedBlobUrl(path: string): Promise<string> {
  const res = await fetch(`${API_URL}${path}`, { headers: authHeader() })
  if (!res.ok) throw new Error(`Could not load ${path}: ${res.status}`)
  return URL.createObjectURL(await res.blob())
}

export const api = {
  // Auth
  register: (data: { email: string; username: string; password: string; full_name?: string }) =>
    fetch(`${API_URL}/auth/register`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(data),
    }).then(handleResponse),
  login: (data: { username: string; password: string }) =>
    fetch(`${API_URL}/auth/login`, {
      method: "POST",
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body: new URLSearchParams(data),
    }).then(handleResponse),
  me: () => fetch(`${API_URL}/auth/me`, { headers: getHeaders() }).then(handleResponse),

  // Projects
  listProjects: () => fetch(`${API_URL}/projects`, { headers: getHeaders() }).then(handleResponse),
  createProject: (data: any) =>
    fetch(`${API_URL}/projects`, {
      method: "POST",
      headers: getHeaders(),
      body: JSON.stringify(data),
    }).then(handleResponse),
  getProject: (id: number) =>
    fetch(`${API_URL}/projects/${id}`, { headers: getHeaders() }).then(handleResponse),
  updateProject: (id: number, data: any) =>
    fetch(`${API_URL}/projects/${id}`, {
      method: "PATCH",
      headers: getHeaders(),
      body: JSON.stringify(data),
    }).then(handleResponse),
  deleteProject: (id: number) =>
    fetch(`${API_URL}/projects/${id}`, { method: "DELETE", headers: getHeaders() }).then(handleResponse),
  loadDemoSuite: (projectId: number) =>
    fetch(`${API_URL}/projects/${projectId}/demo-suite`, { method: "POST", headers: getHeaders() }).then(handleResponse),

  // Sessions
  listSessions: (projectId?: number) => {
    const url = projectId ? `${API_URL}/sessions?project_id=${projectId}` : `${API_URL}/sessions`
    return fetch(url, { headers: getHeaders() }).then(handleResponse)
  },
  createSession: (data: any) =>
    fetch(`${API_URL}/sessions`, {
      method: "POST",
      headers: getHeaders(),
      body: JSON.stringify(data),
    }).then(handleResponse),
  getSession: (id: string) =>
    fetch(`${API_URL}/sessions/${id}`, { headers: getHeaders() }).then(handleResponse),
  planSession: (id: string) =>
    fetch(`${API_URL}/sessions/${id}/plan`, { method: "POST", headers: getHeaders() }).then(handleResponse),
  clearPlan: (id: string) =>
    fetch(`${API_URL}/sessions/${id}/plan/clear`, { method: "POST", headers: getHeaders() }).then(handleResponse),
  startSession: (id: string) =>
    fetch(`${API_URL}/sessions/${id}/start`, { method: "POST", headers: getHeaders() }).then(handleResponse),
  pauseSession: (id: string) =>
    fetch(`${API_URL}/sessions/${id}/pause`, { method: "POST", headers: getHeaders() }).then(handleResponse),
  resumeSession: (id: string) =>
    fetch(`${API_URL}/sessions/${id}/resume`, { method: "POST", headers: getHeaders() }).then(handleResponse),
  stopSession: (id: string) =>
    fetch(`${API_URL}/sessions/${id}/stop`, { method: "POST", headers: getHeaders() }).then(handleResponse),
  takeoverSession: (id: string) =>
    fetch(`${API_URL}/sessions/${id}/takeover`, { method: "POST", headers: getHeaders() }).then(handleResponse),
  releaseControl: (id: string) =>
    fetch(`${API_URL}/sessions/${id}/release-control`, { method: "POST", headers: getHeaders() }).then(handleResponse),
  approveSession: (id: string, requestId: string, approve: boolean) =>
    fetch(`${API_URL}/sessions/${id}/approve`, {
      method: "POST",
      headers: getHeaders(),
      body: JSON.stringify({ request_id: requestId, approve }),
    }).then(handleResponse),
  getSessionEvents: (id: string, after = 0) =>
    fetch(`${API_URL}/sessions/${id}/events?after=${after}&limit=2000`, { headers: getHeaders() }).then(handleResponse),
  screenshotUrl: (sessionId: string, file: string) => authenticatedBlobUrl(`/sessions/${sessionId}/artifacts/${file}`),
  instructSession: (id: string, message: string) =>
    fetch(`${API_URL}/sessions/${id}/instruct`, {
      method: "POST",
      headers: getHeaders(),
      body: JSON.stringify({ message }),
    }).then(handleResponse),
  manualAction: (id: string, body: { kind: "click" | "type" | "key"; x?: number; y?: number; text?: string; key?: string }) =>
    fetch(`${API_URL}/sessions/${id}/manual`, {
      method: "POST",
      headers: getHeaders(),
      body: JSON.stringify(body),
    }).then(handleResponse),
  // Interactive browser: open at the session target, drive it, close it.
  openBrowser: (id: string): Promise<{ open: boolean; url?: string; message?: string }> =>
    fetch(`${API_URL}/sessions/${id}/browser/open`, { method: "POST", headers: getHeaders() }).then(handleResponse),
  closeBrowser: (id: string) =>
    fetch(`${API_URL}/sessions/${id}/browser/close`, { method: "POST", headers: getHeaders() }).then(handleResponse),
  browserInput: (id: string, body: BrowserInput): Promise<{ open: boolean; url?: string }> =>
    fetch(`${API_URL}/sessions/${id}/browser/input`, {
      method: "POST",
      headers: getHeaders(),
      body: JSON.stringify(body),
    }).then(handleResponse),

  // Test cases
  generateTestCases: (data: { project_id: number; instruction: string; start_url?: string }) =>
    fetch(`${API_URL}/test-cases/generate`, {
      method: "POST",
      headers: getHeaders(),
      body: JSON.stringify(data),
    }).then(handleResponse),
  listTestCases: (projectId?: number) => {
    const url = projectId ? `${API_URL}/test-cases?project_id=${projectId}` : `${API_URL}/test-cases`
    return fetch(url, { headers: getHeaders() }).then(handleResponse)
  },
  createTestCase: (data: any) =>
    fetch(`${API_URL}/test-cases`, {
      method: "POST",
      headers: getHeaders(),
      body: JSON.stringify(data),
    }).then(handleResponse),
  updateTestCase: (id: number, data: any) =>
    fetch(`${API_URL}/test-cases/${id}`, {
      method: "PATCH",
      headers: getHeaders(),
      body: JSON.stringify(data),
    }).then(handleResponse),
  deleteTestCase: (id: number) =>
    fetch(`${API_URL}/test-cases/${id}`, { method: "DELETE", headers: getHeaders() }).then(handleResponse),
  executeTestCase: (id: number) =>
    fetch(`${API_URL}/test-cases/${id}/execute`, { method: "POST", headers: getHeaders() }).then(handleResponse),
  exportTestCase: (id: number) =>
    fetch(`${API_URL}/test-cases/${id}/export`, { method: "POST", headers: getHeaders() }).then((r) => r.text()),

  // Bugs
  listBugs: (projectId?: number) => {
    const url = projectId ? `${API_URL}/bugs?project_id=${projectId}` : `${API_URL}/bugs`
    return fetch(url, { headers: getHeaders() }).then(handleResponse)
  },
  updateBug: (id: number, data: any) =>
    fetch(`${API_URL}/bugs/${id}`, {
      method: "PATCH",
      headers: getHeaders(),
      body: JSON.stringify(data),
    }).then(handleResponse),

  // Reports (created by sessions; download uses the report_id string)
  listReports: (projectId?: number) => {
    const url = projectId ? `${API_URL}/reports?project_id=${projectId}` : `${API_URL}/reports`
    return fetch(url, { headers: getHeaders() }).then(handleResponse)
  },
  downloadReport: (reportId: string, format: "json" | "html") =>
    downloadAuthenticated(`/reports/${reportId}/download?format=${format}`, `${reportId}.${format}`),

  // AI Providers
  listProviderTypes: () =>
    fetch(`${API_URL}/providers/types`, { headers: getHeaders() }).then(handleResponse),
  providerStatus: () =>
    fetch(`${API_URL}/providers/status`, { headers: getHeaders() }).then(handleResponse),
  listProviders: () =>
    fetch(`${API_URL}/providers`, { headers: getHeaders() }).then(handleResponse),
  createProvider: (data: any) =>
    fetch(`${API_URL}/providers`, {
      method: "POST",
      headers: getHeaders(),
      body: JSON.stringify(data),
    }).then(handleResponse),
  updateProvider: (id: number, data: any) =>
    fetch(`${API_URL}/providers/${id}`, {
      method: "PATCH",
      headers: getHeaders(),
      body: JSON.stringify(data),
    }).then(handleResponse),
  deleteProvider: (id: number) =>
    fetch(`${API_URL}/providers/${id}`, { method: "DELETE", headers: getHeaders() }).then(handleResponse),
  testProvider: (id: number) =>
    fetch(`${API_URL}/providers/${id}/test`, { method: "POST", headers: getHeaders() }).then(handleResponse),
}
