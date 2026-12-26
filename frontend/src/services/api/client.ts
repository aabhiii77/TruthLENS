import type { ApiErrorBody, ExportType } from '../../types/api'
import { workspaceHeaders } from './workspaceAuth'

const BASE = (import.meta.env.VITE_API_BASE as string | undefined)?.replace(/\/$/, '') || '/api/v1'

export class ApiError extends Error {
  readonly status: number
  readonly code: string
  readonly details: unknown

  constructor(status: number, body: ApiErrorBody) {
    super(body.message || 'The backend request failed.')
    this.name = 'ApiError'
    this.status = status
    this.code = body.error_code || 'HTTP_ERROR'
    this.details = body.details
  }
}

type RequestOptions = Omit<RequestInit, 'body'> & {
  body?: unknown
  timeoutMs?: number
  idempotencyKey?: string
}

export async function api<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { body, timeoutMs = 20_000, idempotencyKey, signal, headers, ...rest } = options
  const requestHeaders = workspaceHeaders(BASE + path, headers)
  const timeout = new AbortController()
  const timer = window.setTimeout(() => timeout.abort(new DOMException('Request timed out', 'TimeoutError')), timeoutMs)
  let requestBody: BodyInit | undefined
  if (body instanceof FormData) requestBody = body
  else if (body !== undefined) {
    requestHeaders.set('Content-Type', 'application/json')
    requestBody = JSON.stringify(body)
  }
  if (idempotencyKey) requestHeaders.set('Idempotency-Key', idempotencyKey)
  try {
    const response = await fetch(`${BASE}${path}`, {
      ...rest,
      headers: requestHeaders,
      body: requestBody,
      signal: signal ? AbortSignal.any([signal, timeout.signal]) : timeout.signal,
    })
    if (!response.ok) {
      const bodyText = await response.text()
      let parsed: ApiErrorBody
      try {
        const decoded = JSON.parse(bodyText) as ApiErrorBody & { detail?: ApiErrorBody }
        parsed = decoded.detail ?? decoded
      } catch {
        parsed = { error_code: 'HTTP_ERROR', message: [502, 503, 504].includes(response.status)
          ? 'The workspace service is temporarily unavailable. Try again in a moment.'
          : bodyText || response.statusText }
      }
      throw new ApiError(response.status, parsed)
    }
    if (response.status === 204) return undefined as T
    return (await response.json()) as T
  } finally {
    window.clearTimeout(timer)
  }
}

export function uploadDataset<T>(body: FormData, progress: (value: number) => void, signal: AbortSignal) {
  return new Promise<T>((resolve, reject) => {
    const url = BASE + apiPath.datasets
    const headers = workspaceHeaders(url)
    const xhr = new XMLHttpRequest()
    xhr.open('POST', url)
    xhr.timeout = 30 * 60 * 1000
    headers.forEach((value, key) => xhr.setRequestHeader(key, value))
    xhr.upload.onprogress = event => {
      if (event.lengthComputable && event.total > 0) progress(Math.min(99, Math.floor(event.loaded / event.total * 100)))
    }
    xhr.upload.onload = () => progress(100)
    const abort = () => xhr.abort()
    xhr.onloadend = () => signal.removeEventListener('abort', abort)
    xhr.onerror = () => reject(new Error('The upload connection was interrupted.'))
    xhr.ontimeout = () => reject(new Error('The upload timed out.'))
    xhr.onabort = () => reject(new DOMException('Upload cancelled', 'AbortError'))
    xhr.onload = () => {
      let data
      try { data = JSON.parse(xhr.responseText) }
      catch { reject(new Error('The server did not return a valid upload response.')); return }
      if (xhr.status >= 200 && xhr.status < 300) resolve(data as T)
      else reject(new ApiError(xhr.status, data.detail ?? data))
    }
    if (signal.aborted) { reject(new DOMException('Upload cancelled', 'AbortError')); return }
    signal.addEventListener('abort', abort, { once: true })
    xhr.send(body)
  })
}

type FilePicker = (options: { suggestedName: string }) => Promise<{
  createWritable: () => Promise<WritableStream<Uint8Array>>
}>

export async function download(path: string, filename: string, signal?: AbortSignal, preferFilePicker = true) {
  const url = BASE + path
  const picker = (window as Window & { showSaveFilePicker?: FilePicker }).showSaveFilePicker
  let file = null
  if (picker && preferFilePicker) {
    try {
      file = await picker.call(window, { suggestedName: filename })
    } catch (error) {
      if (!(error instanceof DOMException) ||
          !['SecurityError', 'NotAllowedError'].includes(error.name)) throw error
      // Embedded and policy-managed browsers can expose the API while blocking it.
    }
  }
  const response = await fetch(url, { signal, headers: workspaceHeaders(url) })
  if (!response.ok) {
    const body = (await response.json().catch(() => ({}))) as Partial<ApiErrorBody> & { detail?: ApiErrorBody }
    throw new ApiError(response.status, body.detail ?? {
      error_code: body.error_code ?? 'DOWNLOAD_FAILED',
      message: body.message ?? 'The download failed. Try it again.',
    })
  }
  if (file && response.body) {
    const output = await file.createWritable()
    await response.body.pipeTo(output, {signal})
    return
  }
  const maximum = 32 * 1024 ** 2
  const message = picker && !preferFilePicker
    ? 'This file is too large for a standard download. Choose the option to stream it to disk.'
    : 'This file is too large for a standard download. Open the workspace in a browser with direct file saving to stream it to disk.'
  if (Number(response.headers.get('Content-Length')) > maximum) {
    await response.body?.cancel()
    throw new Error(message)
  }
  const reader = response.body?.getReader()
  const chunks: BlobPart[] = []
  let bytes = 0
  if (reader) {
    try {
      for (let part = await reader.read(); !part.done; part = await reader.read()) {
        bytes += part.value.byteLength
        if (bytes > maximum) {
          await reader.cancel()
          throw new Error(message)
        }
        chunks.push(new Uint8Array(part.value))
      }
    } finally { reader.releaseLock() }
  }
  const blob = new Blob(chunks, { type: response.headers.get('Content-Type') ?? '' })
  const objectUrl = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = objectUrl
  anchor.download = filename
  document.body.append(anchor)
  anchor.click()
  anchor.remove()
  URL.revokeObjectURL(objectUrl)
}

export const apiPath = {
  health: '/health',
  readiness: '/readiness',
  capabilities: '/capabilities',
  datasets: '/datasets',
  dataset: (id: string) => `/datasets/${encodeURIComponent(id)}`,
  datasetSchema: (id: string) => `/datasets/${encodeURIComponent(id)}/schema`,
  datasetPreview: (id: string, limit = 10, includeText = false) => `/datasets/${encodeURIComponent(id)}/preview?limit=${limit}&include_text=${includeText}`,
  guidelines: '/guidelines',
  guideline: (id: string) => `/guidelines/${encodeURIComponent(id)}`,
  compare: '/guidelines/compare',
  policyPresets: '/policy-presets',
  activatePolicyPreset: (id: string) => `/policy-presets/${encodeURIComponent(id)}/activate`,
  analyses: '/analyses',
  analysis: (id: string) => `/analyses/${encodeURIComponent(id)}`,
  summary: (id: string) => `/analyses/${encodeURIComponent(id)}/summary`,
  results: (id: string) => `/analyses/${encodeURIComponent(id)}/results`,
  reviewQueue: (id: string) => `/analyses/${encodeURIComponent(id)}/review-queue`,
  reviewProgress: (id: string) => `/analyses/${encodeURIComponent(id)}/review-progress`,
  reviews: (id: string) => `/analyses/${encodeURIComponent(id)}/reviews`,
  exportList: (id: string) => `/analyses/${encodeURIComponent(id)}/exports`,
  exportFile: (id: string, type: ExportType) => `/analyses/${encodeURIComponent(id)}/exports/${encodeURIComponent(type)}`,
  retry: (id: string) => `/analyses/${encodeURIComponent(id)}/retry`,
  cancel: (id: string) => `/analyses/${encodeURIComponent(id)}/cancel`,
}

