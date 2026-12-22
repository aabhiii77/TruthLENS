// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, expect, it, vi } from 'vitest'
import App from '../App'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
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

it('leaves a blank search in place and finds Downloads using export terminology', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => Response.json({ items: [], total: 0, status: 'ok' })))
  render(<MemoryRouter initialEntries={['/workspace/analysis']}><App/></MemoryRouter>)
  const search = screen.getByRole('textbox', { name: 'Search workspace tools' })
  fireEvent.keyDown(search, { key: 'Enter' })
  expect(screen.getByRole('heading', { name: 'Impact analysis' })).toBeTruthy()
  fireEvent.change(search, { target: { value: 'xyz' } })
  expect(screen.getByText(/No matching pages/)).toBeTruthy()
  fireEvent.change(search, { target: { value: 'export' } })
  fireEvent.keyDown(search, { key: 'Enter' })
  expect(await screen.findByRole('heading', { name: 'Run downloads' })).toBeTruthy()
})
