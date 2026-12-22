// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router'
import { afterEach, expect, it, vi } from 'vitest'
import { ExportsPage, ReviewPage } from './OperationsPages'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

it('opens review and downloads for the same linked run outside the picker list', async () => {
  const fetcher = vi.fn(async (url: string) => {
    if (url.endsWith('/old-run/exports')) {
      return Response.json({ items: ['summary.json', 'approved_migration_patch.csv'] })
    }
    if (url.includes('/old-run/results?') || url.includes('/old-run/review-queue?') || url.includes('/analyses?')) {
      return Response.json({ items: [], total: 0, page: 1, page_size: 20 })
    }
    throw Error('Unexpected request ' + url)
  })
  vi.stubGlobal('fetch', fetcher)
  render(<MemoryRouter initialEntries={['/workspace/review?run=old-run']}>
    <Routes>
      <Route path="/workspace/review" element={<ReviewPage/>}/>
      <Route path="/workspace/exports" element={<ExportsPage/>}/>
    </Routes>
  </MemoryRouter>)
  expect(await screen.findByText('This run has no verified label changes to approve.')).toBeTruthy()
  fireEvent.click(screen.getByRole('link', { name: 'Open downloads' }))
  expect(await screen.findByRole('button', { name: 'Download approved CSV' })).toBeTruthy()
  expect((screen.getByRole('combobox', { name: 'Completed analysis run' }) as HTMLSelectElement).value).toBe('old-run')
  expect(screen.getByRole('link', { name: 'Back to run results' }).getAttribute('href')).toBe('/workspace/runs/old-run')
})
