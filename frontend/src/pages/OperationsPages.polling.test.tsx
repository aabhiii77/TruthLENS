/** @vitest-environment jsdom */
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { StrictMode } from 'react'
import { MemoryRouter, Route, Routes, useNavigate } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { AnalysisPage, ResultsPage } from './OperationsPages'

const run = (status: string) => ({
  run_id: 'run-1', status, requested_mode: 'EXACT', dataset_id: 'ds-1',
  previous_guideline_id: 'g1', updated_guideline_id: 'g2', created_at: '2026-01-01T00:00:00Z',
  started_at: null, completed_at: null,
  progress: { stage: status, processed_records: 3, total_records: 10, percent: 30 },
  total_records: 10, processed_records: 3, warning_summary: [], error_summary: null,
})
const response = (body: unknown) => new Response(JSON.stringify(body), { status: 200 })
const renderRun = () => render(<MemoryRouter initialEntries={['/runs/run-1']}><Routes><Route path="/runs/:id" element={<ResultsPage/>}/></Routes></MemoryRouter>)
const deferred = <T,>() => { let resolve!: (value:T)=>void; let reject!: (reason?:unknown)=>void; const promise=new Promise<T>((yes,no)=>{resolve=yes;reject=no}); return {promise,resolve,reject} }
afterEach(() => { cleanup(); vi.useRealTimers(); vi.unstubAllGlobals() })

it('carries the explicitly selected updated guideline across the analysis link', async () => {
  const compare = vi.fn()
  vi.stubGlobal('fetch', vi.fn(async (url: string, options?: RequestInit) => {
    if (url.endsWith('/guidelines')) return response({ items: [
      { guideline_id: 'old', version: 'v1' },
      { guideline_id: 'other', version: 'v2' },
      { guideline_id: 'chosen', version: 'v3' },
    ] })
    if (url.endsWith('/guidelines/compare')) {
      compare(JSON.parse(String(options?.body)))
      return response({
        comparison: { change_type: 'THRESHOLD_EXPANSION', direction: 'expansion' },
        compatible_analysis_modes: ['EXACT'], required_annotation_evidence: ['toxicity'], warnings: [],
      })
    }
    if (url.endsWith('/capabilities')) return response({ analysis_modes: ['AUTO', 'EXACT'], unavailable_models: [] })
    return response({ items: [] })
  }))
  render(<MemoryRouter initialEntries={['/workspace/analysis?previous=old&updated=chosen']}><AnalysisPage /></MemoryRouter>)
  await screen.findByText('Scores used: toxicity')
  expect((screen.getByLabelText('Previous guideline') as HTMLSelectElement).value).toBe('old')
  expect((screen.getByLabelText('Updated guideline') as HTMLSelectElement).value).toBe('chosen')
  expect(compare).toHaveBeenCalledExactlyOnceWith({ previous_guideline_id: 'old', updated_guideline_id: 'chosen' })
})

describe('analysis polling lifecycle', () => {
  it('directs users to History for an analysis the API cannot find', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({
      error_code: 'RESOURCE_NOT_FOUND', message: 'Analysis_run was not found',
    }), { status: 404 })))
    renderRun()
    expect(await screen.findByText(/Open History to choose another run/)).toBeTruthy()
    expect(screen.getByRole('link', { name: 'History' }).getAttribute('href')).toBe('/workspace/runs')
    expect(screen.queryByText(/Analysis_run/)).toBeNull()
  })

  it('polls active states to completion, renders backend progress, and stops', async () => {
    vi.useFakeTimers()
    const states = ['QUEUED', 'VALIDATING', 'RUNNING', 'COMPLETED']
    const calls: string[] = []
    vi.stubGlobal('fetch', vi.fn(async (url: string) => {
      calls.push(url)
      if (url.includes('/analyses/run-1?') || url.endsWith('/analyses/run-1')) return response(run(states.shift() ?? 'COMPLETED'))
      if (url.includes('/summary')) return response({})
      return response({ items: [], total: 0, page: 1, page_size: 20 })
    }))
    renderRun()
    await act(async () => {})
    expect(screen.getByText('Analysis status: QUEUED')).toBeTruthy()
    for (const status of ['VALIDATING', 'RUNNING', 'COMPLETED']) {
      await act(async () => { await vi.advanceTimersByTimeAsync(1500) })
      expect(screen.getByText('Analysis status: ' + status)).toBeTruthy()
      if (status === 'RUNNING') expect(screen.getByText(/3 of 10 records/)).toBeTruthy()
    }
    expect(screen.getByText('Total records')).toBeTruthy()
    const statusCalls = calls.filter(url => url.endsWith('/analyses/run-1'))
    await act(async () => { await vi.advanceTimersByTimeAsync(10000) })
    expect(calls.filter(url => url.endsWith('/analyses/run-1'))).toHaveLength(statusCalls.length)
    expect(calls.some(url => url.includes('/summary'))).toBe(true)
  })

  it.each(['FAILED', 'CANCELLED', 'INTERRUPTED'])('stops polling at %s', async status => {
    vi.useFakeTimers()
    const fetchMock = vi.fn(async (url: string) => url.endsWith('/analyses/run-1') ? response(run(status)) : response({ items: [], total: 0, page: 1, page_size: 20 }))
    vi.stubGlobal('fetch', fetchMock)
    renderRun()
    await act(async () => {})
    expect(screen.getByText('Analysis status: ' + status)).toBeTruthy()
    const count = fetchMock.mock.calls.filter(([url]) => String(url).endsWith('/analyses/run-1')).length
    await act(async () => { await vi.advanceTimersByTimeAsync(12000) })
    expect(fetchMock.mock.calls.filter(([url]) => String(url).endsWith('/analyses/run-1'))).toHaveLength(count)
  })

  it('never overlaps slow status requests and schedules the next poll after settlement', async () => {
    vi.useFakeTimers()
    const pending=deferred<Response>(), calls:string[]=[]
    vi.stubGlobal('fetch',vi.fn((url:string)=>{calls.push(url);return url.endsWith('/analyses/run-1')?pending.promise:Promise.resolve(response({items:[],total:0,page:1,page_size:20}))}))
    renderRun(); await act(async()=>{})
    await act(async()=>{await vi.advanceTimersByTimeAsync(6000)})
    expect(calls.filter(url=>url.endsWith('/analyses/run-1'))).toHaveLength(1)
    await act(async()=>pending.resolve(response(run('RUNNING'))))
    expect(screen.getByText('Analysis status: RUNNING')).toBeTruthy()
    await act(async()=>{await vi.advanceTimersByTimeAsync(1499)})
    expect(calls.filter(url=>url.endsWith('/analyses/run-1'))).toHaveLength(1)
    await act(async()=>{await vi.advanceTimersByTimeAsync(1)})
    expect(calls.filter(url=>url.endsWith('/analyses/run-1'))).toHaveLength(2)
  })

  it.each(['RUNNING','COMPLETED','rejects'])('ignores obsolete analysis A response when navigating to B (%s)', async outcome=>{
    vi.useFakeTimers()
    const a=deferred<Response>(), calls:string[]=[]
    vi.stubGlobal('fetch',vi.fn((url:string)=>{calls.push(url);if(url.endsWith('/analyses/run-A'))return a.promise;if(url.endsWith('/analyses/run-B'))return Promise.resolve(response({...run('RUNNING'),run_id:'run-B',progress:{stage:'B current',processed_records:7,total_records:10,percent:70}}));return Promise.resolve(response({items:[],total:0,page:1,page_size:20}))}))
    function Nav(){const nav=useNavigate();return <button onClick={()=>nav('/runs/run-B')}>Go B</button>}
    render(<MemoryRouter initialEntries={['/runs/run-A']}><Nav/><Routes><Route path="/runs/:id" element={<ResultsPage/>}/></Routes></MemoryRouter>)
    await act(async()=>{})
    fireEvent.click(screen.getByRole('button',{name:'Go B'})); await act(async()=>{})
    expect(screen.getByText('B current · 7 of 10 records')).toBeTruthy()
    if(outcome==='rejects') await act(async()=>a.reject(new Error('obsolete failure')))
    else await act(async()=>a.resolve(response({...run(outcome),run_id:'run-A',progress:{stage:'A stale',processed_records:99,total_records:100,percent:99}})))
    expect(screen.getByText('Analysis status: RUNNING')).toBeTruthy()
    expect(screen.getByText('B current · 7 of 10 records')).toBeTruthy()
    expect(screen.queryByText(/obsolete failure/)).toBeNull()
    await act(async()=>{await vi.advanceTimersByTimeAsync(1500)})
    expect(calls.filter(url=>url.endsWith('/analyses/run-B')).length).toBeGreaterThan(1)
    expect(calls.some(url=>url.endsWith('/analyses/run-A'))).toBe(true)
    expect(screen.queryByText(/A stale/)).toBeNull()
    expect(screen.queryByText(/matching records/)).toBeNull()
  })

  it('clears the scheduled timer when unmounted after an active response', async()=>{
    vi.useFakeTimers()
    const status=vi.fn(async()=>response(run('RUNNING')))
    vi.stubGlobal('fetch',vi.fn((url:string)=>url.endsWith('/analyses/run-1')?status():Promise.resolve(response({items:[],total:0,page:1,page_size:20}))))
    const view=renderRun(); await act(async()=>{})
    expect(status).toHaveBeenCalledTimes(1)
    view.unmount()
    await act(async()=>{await vi.advanceTimersByTimeAsync(12000)})
    expect(status).toHaveBeenCalledTimes(1)
  })

  it.each(['resolve','reject'])('aborts a pending request and ignores late %s after unmount',async outcome=>{
    vi.useFakeTimers()
    const pending=deferred<Response>(), signals:AbortSignal[]=[]
    const fetchMock=vi.fn((url:string,init?:RequestInit)=>{if(url.endsWith('/analyses/run-1')){signals.push(init?.signal as AbortSignal);return pending.promise}return Promise.resolve(response({items:[],total:0,page:1,page_size:20}))})
    vi.stubGlobal('fetch',fetchMock)
    const view=renderRun(); await act(async()=>{})
    const before=fetchMock.mock.calls.map(([url])=>String(url))
    expect(signals).toHaveLength(1); view.unmount()
    expect(signals[0].aborted).toBe(true)
    if(outcome==='resolve') await act(async()=>pending.resolve(response(run('COMPLETED'))))
    else await act(async()=>pending.reject(new Error('late request failure')))
    await act(async()=>{await vi.advanceTimersByTimeAsync(12000)})
    expect(fetchMock.mock.calls.filter(([url])=>String(url).endsWith('/analyses/run-1'))).toHaveLength(1)
    const after=fetchMock.mock.calls.map(([url])=>String(url))
    expect(after.filter(url=>url.includes('/summary'))).toHaveLength(before.filter(url=>url.includes('/summary')).length)
    expect(after.filter(url=>url.includes('/results'))).toHaveLength(before.filter(url=>url.includes('/results')).length)
  })

  it('cleans up StrictMode effect replay while keeping one active polling loop',async()=>{
    vi.useFakeTimers()
    const signals:AbortSignal[]=[], requests:{signal:AbortSignal,state:string}[]=[]
    let maxLivePending=0
    vi.stubGlobal('fetch',vi.fn((url:string,init?:RequestInit)=>{if(url.endsWith('/analyses/run-1')){const signal=init?.signal as AbortSignal;signals.push(signal);const request:{signal:AbortSignal,state:string}={signal,state:'pending'};requests.push(request);maxLivePending=Math.max(maxLivePending,requests.filter(item=>item.state==='pending'&&!item.signal.aborted).length);return Promise.resolve(response(run('RUNNING'))).then(value=>{request.state='fulfilled';return value})}return Promise.resolve(response({items:[],total:0,page:1,page_size:20}))}))
    render(<StrictMode><MemoryRouter initialEntries={['/runs/run-1']}><Routes><Route path="/runs/:id" element={<ResultsPage/>}/></Routes></MemoryRouter></StrictMode>)
    await act(async()=>{})
    expect(signals.length).toBeGreaterThanOrEqual(2)
    expect(signals[0].aborted).toBe(true)
    expect(maxLivePending).toBeLessThanOrEqual(1)
    await act(async()=>{await vi.advanceTimersByTimeAsync(1500)})
    expect(requests.filter(request=>request.state==='pending'&&!request.signal.aborted)).toHaveLength(0)
    expect(requests.filter(request=>request.state==='fulfilled').length).toBeGreaterThanOrEqual(2)
  })

  it('recovers from a rejected status request on the existing four-second delay',async()=>{
    vi.useFakeTimers()
    const status=vi.fn()
      .mockRejectedValueOnce(new Error('temporary network failure'))
      .mockResolvedValueOnce(response(run('RUNNING')))
      .mockResolvedValueOnce(response(run('COMPLETED')))
    vi.stubGlobal('fetch',vi.fn((url:string)=>url.endsWith('/analyses/run-1')?status():Promise.resolve(response({items:[],total:0,page:1,page_size:20}))))
    renderRun(); await act(async()=>{})
    expect(screen.getByText(/temporary network failure/)).toBeTruthy()
    expect(screen.queryByText('Analysis status: COMPLETED')).toBeNull()
    await act(async()=>{await vi.advanceTimersByTimeAsync(3999)})
    expect(status).toHaveBeenCalledTimes(1)
    await act(async()=>{await vi.advanceTimersByTimeAsync(1)})
    expect(screen.getByText('Analysis status: RUNNING')).toBeTruthy()
    expect(screen.queryByText(/Could not check run status/)).toBeNull()
    await act(async()=>{await vi.advanceTimersByTimeAsync(1500)})
    expect(screen.getByText('Analysis status: COMPLETED')).toBeTruthy()
    const total=status.mock.calls.length
    await act(async()=>{await vi.advanceTimersByTimeAsync(12000)})
    expect(status).toHaveBeenCalledTimes(total)
  })

  it.each([
    [{stage:'QUEUED'}, '0 of — records', false],
    [{stage:'RUNNING',processed_records:4,total_records:8,percent:null}, '4 of 8 records', false],
    [{stage:'RUNNING',processed_records:0,total_records:8,percent:0}, '0 of 8 records', true],
    [{stage:'RUNNING',processed_records:8,total_records:8,percent:100}, '8 of 8 records', true],
    [{stage:'COMPLETED'}, 'Analysis status: COMPLETED', false],
  ])('renders backend progress faithfully: %j',async(progress,expected,showPercent)=>{
    vi.useFakeTimers()
    const progressValue=progress as {stage:string;processed_records?:number;total_records?:number;percent?:number|null}
    vi.stubGlobal('fetch',vi.fn((url:string)=>url.endsWith('/analyses/run-1')?response({...run(progressValue.stage),progress:progressValue}):Promise.resolve(response({total_submitted_records:10,verified_affected_records:2,verified_unaffected_records:8,ml_ranked_records:0,actual_review_workload:1,items:[],total:0,page:1,page_size:20}))))
    renderRun();await act(async()=>{})
    expect(screen.getByText(expected)).toBeTruthy()
    expect(Boolean(screen.queryByText(/^\d+%$/))).toBe(showPercent)
    expect(Boolean(screen.getByText('Analysis status: ' + progressValue.stage))).toBe(true)
    if(progressValue.stage==='RUNNING'&&progressValue.percent===100) expect(screen.queryByText('Analysis status: COMPLETED')).toBeNull()
  })

  it('keeps FAILED status and backend error details; does not show completion',async()=>{
    vi.useFakeTimers()
    vi.stubGlobal('fetch',vi.fn((url:string)=>url.endsWith('/analyses/run-1')?response({...run('FAILED'),error_summary:{error_code:'ANALYSIS_FAILED',message:'worker failed'}}):Promise.resolve(new Response(JSON.stringify({error_code:'ARTIFACT_UNAVAILABLE',message:'Could not load results'}),{status:500}))))
    renderRun();await act(async()=>{})
    expect(screen.getByText('Analysis status: FAILED')).toBeTruthy()
    expect(screen.getByText(/worker failed/)).toBeTruthy()
    expect(screen.queryByText('Analysis status: COMPLETED')).toBeNull()
  })

  it('reports summary retrieval failure without fabricating metrics',async()=>{
    vi.useFakeTimers()
    vi.stubGlobal('fetch', vi.fn(async (url: string) => {
      if (url.endsWith('/analyses/run-1')) return response(run('COMPLETED'))
      if (url.endsWith('/summary')) return new Response(JSON.stringify({error_code: 'SUMMARY_UNAVAILABLE', message: 'summary unavailable'}), {status: 500})
      return response({items: [], total: 0, page: 1, page_size: 20})
    }))
    renderRun();await act(async()=>{})
    expect(screen.getByText('Analysis status: COMPLETED')).toBeTruthy()
    expect(screen.getByText('summary unavailable', {selector: 'p'})).toBeTruthy()
    expect(screen.queryByText('Total records')).toBeNull()
  })

  it('shows result retrieval failure instead of an empty successful result set',async()=>{
    vi.useFakeTimers()
    vi.stubGlobal('fetch',vi.fn((url:string)=>url.endsWith('/analyses/run-1')?response(run('COMPLETED')):url.includes('/summary')?Promise.resolve(response({total_submitted_records:10,verified_affected_records:2,verified_unaffected_records:8,ml_ranked_records:0,actual_review_workload:1})):Promise.resolve(new Response(JSON.stringify({error_code:'ARTIFACT_UNAVAILABLE',message:'results unavailable'}),{status:500}))))
    renderRun();await act(async()=>{})
    expect(screen.getByText('Analysis status: COMPLETED')).toBeTruthy()
    expect(screen.getByText('results unavailable')).toBeTruthy()
    expect(screen.queryByText(/matching records/)).toBeNull()
  })
})

describe('analysis submission errors', () => {
  it('shows a rejected submission, clears loading, avoids navigation and automatic retry, and permits manual retry', async () => {
    const submissionCalls: RequestInit[] = []
    const submissionResponses: ReturnType<typeof deferred<Response>>[] = []
    vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
      if (url.includes('/datasets?')) return response({
        items: [{ dataset_id: 'ds-1', original_filename: 'comments.csv', record_count: 3 }],
        total: 1, page: 1, page_size: 100,
      })
      if (url.endsWith('/guidelines')) return response({ items: [
        { guideline_id: 'g1', version: '1', sha256: 'one', created_at: '2026-01-01T00:00:00Z' },
        { guideline_id: 'g2', version: '2', sha256: 'two', created_at: '2026-01-02T00:00:00Z' },
      ] })
      if (url.endsWith('/capabilities')) return response({
        analysis_modes: ['AUTO', 'EXACT'], unavailable_models: [], rule_types: [], guideline_changes: [],
        available_ml_scenarios: [], dataset_formats: ['csv'],
        upload_limits: { max_upload_bytes: 1000, max_records: 10, max_text_characters: 100 },
        score_interpretation: '', semantic_migration: '', automatic_relabelling: '',
      })
      if (url.endsWith('/guidelines/compare')) return response({
        comparison: { change_type: 'UNCHANGED', direction: 'unchanged', changed_parameters: [], reason_codes: [] },
        compatible_analysis_modes: ['AUTO', 'EXACT'], compatible_ml_scenario: null,
        required_annotation_evidence: [], warnings: [], previous_checksum: 'one', updated_checksum: 'two',
      })
      if (url.endsWith('/analyses') && init?.method === 'POST') {
        submissionCalls.push(init)
        const pending = deferred<Response>()
        submissionResponses.push(pending)
        return pending.promise
      }
      throw new Error(`Unexpected request: ${init?.method ?? 'GET'} ${url}`)
    }))

    render(<MemoryRouter initialEntries={['/workspace/analysis']}>
      <Routes>
        <Route path="/workspace/analysis" element={<AnalysisPage />} />
        <Route path="/workspace/runs/:id" element={<div>Results route reached</div>} />
      </Routes>
    </MemoryRouter>)

    const dataset = await screen.findByLabelText('Dataset')
    await screen.findByRole('option', { name: /comments.csv/ })
    fireEvent.change(dataset, { target: { value: 'ds-1' } })
    fireEvent.change(screen.getByLabelText('Previous guideline'), { target: { value: 'g1' } })
    fireEvent.change(screen.getByLabelText('Updated guideline'), { target: { value: 'g2' } })
    const submit = screen.getByRole('button', { name: 'Start analysis' })

    fireEvent.click(submit)
    expect(submit.hasAttribute('disabled')).toBe(true)
    expect(submissionCalls).toHaveLength(1)
    await act(async () => submissionResponses[0].resolve(new Response(
      JSON.stringify({ error_code: 'DATASET_INVALID', message: 'Dataset failed validation' }), { status: 422 },
    )))

    expect(await screen.findByText('Dataset failed validation')).toBeTruthy()
    expect(submissionCalls).toHaveLength(1)
    expect(screen.getByRole('button', { name: 'Start analysis' }).hasAttribute('disabled')).toBe(false)
    expect(screen.queryByText('Results route reached')).toBeNull()
    expect(screen.queryByText(/run_id/i)).toBeNull()

    await new Promise(resolve => setTimeout(resolve, 30))
    expect(submissionCalls).toHaveLength(1)

    fireEvent.click(screen.getByRole('button', { name: 'Start analysis' }))
    expect(submissionCalls).toHaveLength(2)
    await act(async () => submissionResponses[1].resolve(new Response(
      JSON.stringify({ error_code: 'DATASET_INVALID', message: 'Dataset failed validation' }), { status: 422 },
    )))
    expect(await screen.findByText('Dataset failed validation')).toBeTruthy()
    expect(submissionCalls).toHaveLength(2)
    expect(screen.queryByText('Results route reached')).toBeNull()
  })
})
