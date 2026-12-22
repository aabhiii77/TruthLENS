// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, expect, it, vi } from 'vitest'
import { ExportsPage, ReviewPage } from './OperationsPages'

const base = '/api/v1/analyses/run-1'
const patch = 'approved_migration_patch.csv'
const proposal = {
  record_id: 'row & 1', previous_label: 0, computed_previous_label: 0,
  proposed_updated_label: 1, verified_transition: 'NEGATIVE_TO_POSITIVE',
}
const page = (items: unknown[]) => Response.json({ items, total: items.length, page: 1, page_size: 20 })
const problem = (status: number, code: string, message: string) =>
  Response.json({ error_code: code, message }, { status })

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

it.each([null, 4])('uses the latest review version (%s) and a per-write idempotency key', async version => {
  const writes: RequestInit[] = []
  const fetcher = vi.fn(async (url: string, init?: RequestInit) => {
    if (url === base + '/reviews?record_id=row%20%26%201') return page(version === null ? [] : [{ version }])
    if (url === base + '/reviews' && init?.method === 'POST') {
      writes.push(init)
      if (writes.length === 1) return problem(409, 'REVIEW_VERSION_CONFLICT', 'The saved decision changed. Try again.')
      return Response.json({ decision_id: 'saved', record_id: proposal.record_id, decision: 'APPROVE_PROPOSAL', version: 5 }, { status: 201 })
    }
    if (url.startsWith(base + '/results?')) return page([proposal])
    if (url.startsWith(base + '/review-queue?') || url.startsWith('/api/v1/analyses?')) return page([])
    throw Error('Unexpected request ' + url)
  })
  vi.stubGlobal('fetch', fetcher)
  render(<MemoryRouter initialEntries={['/workspace/review?run=run-1']}><ReviewPage/></MemoryRouter>)
  fireEvent.click(await screen.findByRole('button', { name: 'Approve proposal' }))
  expect((await screen.findByRole('alert')).textContent).toContain('The saved decision changed. Try again.')
  expect(screen.queryByText(/Decision saved for/)).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: 'Approve proposal' }))
  expect(await screen.findByText(/Decision saved for row & 1/)).toBeTruthy()
  expect(fetcher.mock.calls.filter(([url]) => url.includes('/reviews?record_id='))).toHaveLength(2)
  const keys = writes.map(request => {
    expect(JSON.parse(String(request.body))).toEqual({
      record_id: 'row & 1', decision: 'APPROVE_PROPOSAL', expected_version: version, note: 'Reviewed in TruthLENS local workspace',
    })
    expect(new Headers(request.headers).get('Content-Type')).toBe('application/json')
    return new Headers(request.headers).get('Idempotency-Key')
  })
  expect(keys).toHaveLength(2)
  expect(keys[0]).toMatch(/^[a-f0-9-]{36}$/i)
  expect(keys[1]).toMatch(/^[a-f0-9-]{36}$/i)
  expect(keys[0]).not.toBe(keys[1])
})

it('requests the selected run export and downloads the successful CSV response only', async () => {
  const blobUrl = 'blob:approved-csv'
  const objectURL = vi.fn<(blob: Blob) => string>(() => blobUrl)
  const revoke = vi.fn()
  const save = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
    expect(this.getAttribute('href')).toBe(blobUrl)
    expect(this.download).toBe('truthlens-run-1-' + patch)
  })
  vi.stubGlobal('URL', class extends URL {
    static createObjectURL = objectURL
    static revokeObjectURL = revoke
  })
  let downloads = 0
  const fetcher = vi.fn(async (url: string, init?: RequestInit) => {
    expect(init?.method ?? 'GET').toBe('GET')
    if (url === base + '/exports') return Response.json({ items: [patch] })
    if (url === base + '/exports/' + patch) {
      if (++downloads === 1) return problem(409, 'ANALYSIS_NOT_COMPLETED', 'The export is not ready.')
      return new Response('record_id,updated_label\nr1,1\n', { headers: { 'Content-Type': 'text/csv; charset=utf-8' } })
    }
    if (url.startsWith('/api/v1/analyses?')) return page([])
    throw Error('Unexpected request ' + url)
  })
  vi.stubGlobal('fetch', fetcher)
  render(<MemoryRouter initialEntries={['/workspace/exports?run=run-1']}><ExportsPage/></MemoryRouter>)
  const button = await screen.findByRole('button', { name: 'Download approved CSV' })
  fireEvent.click(button)
  expect((await screen.findByRole('alert')).textContent).toContain('The export is not ready.')
  expect(save).not.toHaveBeenCalled()
  fireEvent.click(button)
  await waitFor(() => expect(save).toHaveBeenCalledTimes(1))
  const blob = objectURL.mock.calls[0][0]
  expect(blob.type.split(';')[0]).toBe('text/csv')
  expect(await blob.text()).toBe('record_id,updated_label\nr1,1\n')
  expect(revoke).toHaveBeenCalledWith(blobUrl)
  expect(fetcher.mock.calls.filter(([url]) => url === base + '/exports/' + patch)).toHaveLength(2)
})
