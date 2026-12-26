/** @vitest-environment jsdom */
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, expect, it, vi } from 'vitest'
import type { PolicyPreset } from '../types/api'
import { AnalysisPage, RunsPage } from './OperationsPages'

const ready: PolicyPreset = {
  id: 'toxicity-expansion',
  title: 'Toxicity threshold expansion',
  previous: { rule: {field: 'toxicity', operator: '>=', threshold: 0.5}, guideline_id: 'old', sha256: 'old-hash' },
  updated: { rule: {field: 'toxicity', operator: '>=', threshold: 0.3}, guideline_id: 'new', sha256: 'new-hash' },
  status: 'READY',
  conflicting_ids: [],
  ml_setting_1_available: true,
}
const schema = (hasScores: boolean) => ({ missing_counts: { toxicity: hasScores ? 0 : 2 }, text_available: true })
const data = (body: unknown, status = 200) => new Response(JSON.stringify(body), {status})
const renderAnalysis = () => render(<MemoryRouter><AnalysisPage/></MemoryRouter>)
const value = (label: string) => (screen.getByLabelText(label) as HTMLSelectElement).value

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  localStorage.clear()
})

function backend(options: {instance?: string; status?: PolicyPreset['status']; ml?: boolean; registered?: boolean} = {}) {
  let preset: PolicyPreset = options.status === 'NEEDS_CONFIRMATION'
    ? {...ready, status: options.status, previous: {...ready.previous, guideline_id: null, sha256: null}}
    : {...ready, status: options.status ?? 'READY',
       conflicting_ids: options.status === 'CONFLICT' ? ['old'] : []}
  let items = options.registered === false ? [] : [
    {guideline_id: 'old', sha256: 'old-hash', version: 'v1'},
    {guideline_id: 'new', sha256: 'new-hash', version: 'v2'},
  ]
  const activated = vi.fn()
  const submitted = vi.fn()
  vi.stubGlobal('fetch', vi.fn(async (url: string, request?: RequestInit) => {
    if (url.endsWith('/policy-presets')) return data({instance_id: options.instance ?? 'one', items: [preset]})
    if (url.endsWith('/activate')) {
      activated(JSON.parse(String(request?.body)))
      preset = ready
      items = [
        {guideline_id: 'old', sha256: 'old-hash', version: 'v1'},
        {guideline_id: 'new', sha256: 'new-hash', version: 'v2'},
      ]
      return data(ready)
    }
    if (url.includes('/datasets?')) return data({items: [
      {id: 'scores', original_filename: 'scores.csv', record_count: 2},
      {id: 'text', original_filename: 'text.csv', record_count: 2},
    ]})
    if (url.endsWith('/scores/schema')) return data(schema(true))
    if (url.endsWith('/text/schema')) return data(schema(false))
    if (url.endsWith('/capabilities')) return data({analysis_modes: ['AUTO', 'EXACT', 'ML_SETTING_1', 'REVIEW_ONLY']})
    if (url.endsWith('/guidelines')) return data({items})
    if (url.endsWith('/compare')) return data({
      comparison: {change_type: 'THRESHOLD_EXPANSION', direction: 'expansion'},
      previous_checksum: 'old-hash', updated_checksum: 'new-hash', required_annotation_evidence: ['toxicity'],
      compatible_analysis_modes: ['AUTO', 'EXACT', 'REVIEW_ONLY', ...(options.ml === false ? [] : ['ML_SETTING_1'])],
      warnings: [],
    })
    if (url.endsWith('/analyses') && request?.method === 'POST') {
      submitted(JSON.parse(String(request.body)))
      return data({message: 'Test submission observed.'}, 422)
    }
    throw new Error(`Unexpected URL: ${url}`)
  }))
  return {activated, submitted}
}

async function choosePreset() {
  await screen.findByRole('option', {name: 'Toxicity threshold expansion'})
  fireEvent.change(screen.getByLabelText('Policy change'), {target: {value: ready.id}})
}

it('reuses the pair across dataset changes and reload, recommends the method, and submits no runs until asked', async () => {
  const {activated, submitted} = backend()
  const view = renderAnalysis()
  await choosePreset()
  expect((await screen.findByRole('status', {name: 'Analysis method'})).textContent).toContain('Exact numerical analysis')
  fireEvent.change(screen.getByLabelText('Dataset'), {target: {value: 'text'}})
  await waitFor(() => expect(screen.getByRole('status', {name: 'Analysis method'}).textContent).toContain('ML review prioritization (text only)'))
  expect(value('Policy change')).toBe(ready.id)
  expect(activated).not.toHaveBeenCalled()
  expect(submitted).not.toHaveBeenCalled()

  view.unmount()
  renderAnalysis()
  await waitFor(() => expect(value('Policy change')).toBe(ready.id))
  expect((await screen.findByRole('status', {name: 'Analysis method'})).textContent).toContain('Exact numerical analysis')
  fireEvent.click(screen.getByRole('button', {name: 'Start analysis'}))
  await waitFor(() => expect(submitted).toHaveBeenCalledExactlyOnceWith({
    dataset_id: 'scores', previous_guideline_id: 'old', updated_guideline_id: 'new',
    mode: 'EXACT', review_budget: {type: 'percent', value: 0.2},
  }))
})

it('asks for one explicit registration and does not register again on reload', async () => {
  const {activated} = backend({status: 'NEEDS_CONFIRMATION', registered: false})
  const view = renderAnalysis()
  await choosePreset()
  await screen.findByText('The method is chosen when you start.')
  expect(activated).not.toHaveBeenCalled()
  fireEvent.click(screen.getByRole('button', {name: 'Start analysis'}))
  expect(await screen.findByText('Test submission observed.')).toBeTruthy()
  expect(activated).toHaveBeenCalledExactlyOnceWith({confirm: true})
  view.unmount()
  renderAnalysis()
  await waitFor(() => expect(value('Policy change')).toBe(ready.id))
  expect(activated).toHaveBeenCalledTimes(1)
})

it('discards deleted references in this backend and never restores preferences from another', async () => {
  const saved = JSON.stringify({previous: 'old', updated: 'new', previousChecksum: 'old-hash', updatedChecksum: 'new-hash', presetId: ready.id})
  const oldKey = 'truthlens.analysis-policy.v1.one'
  localStorage.setItem(oldKey, saved)
  backend({instance: 'two'})
  const view = renderAnalysis()
  await screen.findByRole('option', {name: 'Toxicity threshold expansion'})
  expect(value('Policy change')).toBe('')
  expect(localStorage.getItem(oldKey)).toBe(saved)
  view.unmount()

  backend({registered: false})
  renderAnalysis()
  await waitFor(() => expect(localStorage.getItem(oldKey)).toBeNull())
  expect(value('Policy change')).toBe('')
})

it('explains conflicts, preserves advanced modes, and recommends safe review without a matched model', async () => {
  let calls = backend({status: 'CONFLICT'})
  const view = renderAnalysis()
  await choosePreset()
  expect(await screen.findByText(/conflicts with a saved rule/)).toBeTruthy()
  expect(screen.queryByRole('button', {name: 'CONFIRM AND REGISTER POLICY'})).toBeNull()
  expect(calls.activated).not.toHaveBeenCalled()
  view.unmount()

  calls = backend({ml: false})
  renderAnalysis()
  await choosePreset()
  fireEvent.change(screen.getByLabelText('Dataset'), {target: {value: 'text'}})
  await waitFor(() => expect(screen.getByRole('status', {name: 'Analysis method'}).textContent).toContain('Human review only'))
  expect(screen.queryByRole('option', {name: 'ML review prioritization (text only)'})).toBeNull()
  fireEvent.click(screen.getByText('Advanced settings'))
  fireEvent.change(screen.getByLabelText('Analysis mode'), {target: {value: 'EXACT'}})
  expect((await screen.findByRole('status', {name: 'Analysis method'})).textContent).toContain('Exact numerical analysis')
  expect(calls.submitted).not.toHaveBeenCalled()
})

it('keeps budget controls together and shows history as a list with direct run links', async () => {
  backend()
  const form = renderAnalysis()
  const budget = screen.getByLabelText('Review budget type')
  const fraction = screen.getByLabelText('Review budget fraction')
  expect(budget.closest('.analysis-budget')).toBe(fraction.closest('.analysis-budget'))
  expect(budget.closest('.analysis-budget')).not.toBeNull()
  form.unmount()

  vi.stubGlobal('fetch', vi.fn(async () => data({
    total: 1,
    items: [{id: 'run-1', status: 'COMPLETED', dataset_id: 'dataset-reference', mode: 'EXACT', created_at: '2026-12-19T10:00:00Z'}],
  })))
  render(<MemoryRouter><RunsPage/></MemoryRouter>)
  const link = await screen.findByRole('link', {name: /^Analysis run/})
  expect(link.getAttribute('href')).toBe('/workspace/runs/run-1')
  expect(link.closest('li')).toBeTruthy()
  expect(screen.getByText('Exact numerical analysis', {exact: false})).toBeTruthy()
})
