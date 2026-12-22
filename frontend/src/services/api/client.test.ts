/** @vitest-environment jsdom */
import { afterEach, describe, expect, it, vi } from 'vitest'
import { api, ApiError } from './client'

afterEach(() => vi.unstubAllGlobals())

describe('API client contract', () => {
  it('serializes JSON and sends idempotency headers', async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response('{"ok":true}', { status: 200 }))
    vi.stubGlobal('fetch', fetchMock)
    await expect(api<{ok:boolean}>('/analyses', { method:'POST', body:{mode:'EXACT'}, idempotencyKey:'test-key' })).resolves.toEqual({ok:true})
    const request = fetchMock.mock.calls[0][1] as RequestInit
    expect(fetchMock.mock.calls[0][0]).toBe('/api/v1/analyses')
    expect(request.headers).toBeInstanceOf(Headers)
    expect((request.headers as Headers).get('Idempotency-Key')).toBe('test-key')
    expect(request.body).toBe('{"mode":"EXACT"}')
  })

  it('extracts structured FastAPI detail errors', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({detail:{error_code:'MODEL_UNAVAILABLE',message:'Model is withheld.'}}), { status:422 })))
    await expect(api('/analyses', { method:'POST', body:{} })).rejects.toMatchObject({ name:'ApiError', code:'MODEL_UNAVAILABLE', message:'Model is withheld.' } satisfies Partial<ApiError>)
  })
})
