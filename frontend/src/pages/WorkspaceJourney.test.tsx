// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, expect, it, vi } from 'vitest'
import App from '../App'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  vi.unstubAllEnvs()
})

it('opens the standalone dashboard directly from the home page', async () => {
  vi.stubEnv('VITE_ENTERPRISE', 'true')
  const fetcher = vi.fn<(url: string, init?: RequestInit) => Promise<Response>>(
    async () => Response.json({ items: [], total: 0, status: 'ok' }),
  )
  vi.stubGlobal('fetch', fetcher)
  render(<MemoryRouter><App/></MemoryRouter>)
  fireEvent.click(screen.getByRole('link', { name: 'Open dashboard' }))

  expect(await screen.findByRole('heading', { name: 'Start with a dataset' })).toBeTruthy()
  const sidebar = screen.getByRole('complementary', { name: 'Workspace navigation' })
  expect(within(sidebar).getAllByRole('link').map(link => link.textContent)).toEqual([
    'Overview', 'Datasets', 'Analysis', 'Review', 'History', 'Help',
  ])
  expect(screen.queryByRole('heading', { name: 'Sign in to DataPrecept' })).toBeNull()
  expect(fetcher.mock.calls.every(([url, init]) => !url.endsWith('/workspace/me') &&
    !new Headers(init?.headers).has('Authorization'))).toBe(true)
})

it('requires a verified identity in enterprise mode and preserves reader permissions', async () => {
  vi.stubEnv('MODE', 'enterprise')
  const testToken = crypto.randomUUID()
  const fetcher = vi.fn(async (url: string, init?: RequestInit) => {
    if (url.endsWith('/workspace/me')) {
      const headers = new Headers(init?.headers)
      expect(headers.get('Authorization')).toBe('Bearer ' + testToken)
      expect(headers.get('X-TruthLENS-Workspace')).toBe('test-workspace')
      return Response.json({ actor: 'test-reader', role: 'reader' })
    }
    return Response.json({ items: [], total: 0, status: 'ok' })
  })
  vi.stubGlobal('fetch', fetcher)
  render(<MemoryRouter initialEntries={['/workspace/datasets']}><App/></MemoryRouter>)
  expect(screen.getByRole('heading', { name: 'Sign in to DataPrecept' })).toBeTruthy()
  expect(fetcher).not.toHaveBeenCalled()
  fireEvent.change(screen.getByLabelText('Workspace name'), { target: { value: 'test-workspace' } })
  fireEvent.change(screen.getByLabelText('Access token'), { target: { value: testToken } })
  fireEvent.click(screen.getByRole('button', { name: 'Sign in' }))

  expect(await screen.findByRole('heading', { name: 'Dataset library' })).toBeTruthy()
  expect(screen.queryByRole('button', { name: 'Upload dataset' })).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: 'Sign out' }))
  expect(screen.getByRole('heading', { name: 'Sign in to DataPrecept' })).toBeTruthy()
})

it('waits for real dataset limits and displays the enterprise limit', async () => {
  let resolveLimits!: (response: Response) => void
  const pending = new Promise<Response>(resolve => { resolveLimits = resolve })
  vi.stubGlobal('fetch', vi.fn(async (url: string) => url.endsWith('/capabilities') ? pending
    : Response.json({ items: [], total: 0, page: 1, status: 'ok' })))
  render(<MemoryRouter initialEntries={['/workspace/datasets']}><App/></MemoryRouter>)
  const file = new File(['record_id,toxicity\nr1,0.4\n'], 'large.csv', { type: 'text/csv' })
  Object.defineProperty(file, 'size', { value: 406_000_024 })
  fireEvent.change(screen.getByLabelText('Choose CSV or JSONL dataset'), { target: { files: [file] } })
  const submit = screen.getByRole<HTMLButtonElement>('button', { name: 'Upload dataset' })
  expect(submit.disabled).toBe(true)
  expect(screen.queryByText(/50,000 rows/)).toBeNull()
  resolveLimits(Response.json({ upload_limits: {
    max_upload_bytes: 1024 ** 3, max_records: 10_000_000, max_text_characters: 10000,
  } }))
  expect(await screen.findByText(/1 GiB · 10,000,000 rows/)).toBeTruthy()
  expect(submit.disabled).toBe(false)
})

it('uses the dataset name and links straight to review for the latest completed run', async () => {
  vi.stubGlobal('fetch', vi.fn(async (url: string) => {
    if (url.includes('/datasets?')) return Response.json({ items: [{ id: 'dataset-1', original_filename: 'example.csv' }], total: 1 })
    if (url.includes('/analyses?')) return Response.json({ items: [{ id: 'run-1', dataset_id: 'dataset-1', status: 'COMPLETED', mode: 'EXACT', created_at: '2026-01-01T00:00:00Z' }], total: 1 })
    return Response.json({ items: [], status: 'ok' })
  }))
  render(<MemoryRouter initialEntries={['/workspace']}><App/></MemoryRouter>)
  expect((await screen.findByRole('link', { name: /example.csv/ })).getAttribute('href')).toBe('/workspace/runs/run-1')
  expect(screen.getByRole('link', { name: /Review the latest completed run/ }).getAttribute('href')).toBe('/workspace/review?run=run-1')
})

it('explains an unavailable service and recovers the current upload limits on retry', async () => {
  let requests = 0
  vi.stubGlobal('fetch', vi.fn(async (url: string) => {
    if (!url.endsWith('/capabilities')) return Response.json({ items: [], total: 0, status: 'ok' })
    if (++requests === 1) return new Response('Bad Gateway', { status: 502 })
    return Response.json({ upload_limits: {
      max_upload_bytes: 1024 ** 3, max_records: 10_000_000, max_text_characters: 10000,
    } })
  }))
  render(<MemoryRouter initialEntries={['/workspace/datasets']}><App/></MemoryRouter>)
  expect(await screen.findByText('The workspace service is temporarily unavailable. Try again in a moment.')).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: 'TRY AGAIN' }))
  expect(await screen.findByText(/1 GiB · 10,000,000 rows/)).toBeTruthy()
})

it('leaves a blank search in place and finds Downloads using export terminology', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => Response.json({ items: [], total: 0, status: 'ok' })))
  render(<MemoryRouter initialEntries={['/workspace/analysis']}><App/></MemoryRouter>)
  const search = screen.getByRole('textbox', { name: 'Search workspace tools' })
  fireEvent.keyDown(search, { key: 'Enter' })
  expect(screen.getByRole('heading', { name: 'Analysis' })).toBeTruthy()
  fireEvent.change(search, { target: { value: 'xyz' } })
  expect(screen.getByText(/No matching pages/)).toBeTruthy()
  fireEvent.change(search, { target: { value: 'export' } })
  fireEvent.keyDown(search, { key: 'Enter' })
  expect(await screen.findByRole('heading', { name: 'Run downloads' })).toBeTruthy()
})
