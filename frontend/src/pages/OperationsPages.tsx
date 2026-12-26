import { useCallback, useContext, useEffect, useRef, useState } from 'react'
import type { FormEvent, ReactNode } from 'react'
import { Link, useLocation, useNavigate, useParams, useSearchParams } from 'react-router'
import { ArrowRight, Download, Play } from 'lucide-react'
import { Button, DeleteDialog, EmptyState, ErrorState, EvidenceDialog, Loading, Notice, PageHeading, Panel, StatusLabel } from '../components/ui'
import { WorkspaceBreadcrumb } from '../components/navigation/Navigation'
import { methodLabel, resultLabels, runDestination } from './runLabels'
import { useApiData } from '../hooks/useApiData'
import { readPolicy, recommendMode, savePolicy } from '../services/api/policyPreferences'
import { ApiError, api, apiPath, download } from '../services/api/client'
import { WorkspaceRoleContext } from '../services/api/workspaceAuth'
import type { AnalysisListItem, AnalysisMode, AnalysisRequest, Capabilities, Dataset, DatasetDetail, DatasetSchema, ExportType, GuidelineComparison, GuidelineMeta, ImpactResult, Page, PolicyPreset, PolicyPresetList, ReviewDecision, ReviewDecisionRequest, ReviewDecisionValue, ReviewItem, ReviewProgress, ReviewWriteResponse, Run, RunSummary, ThresholdRule } from '../types/api'

const dsid=(v:Dataset)=>v.dataset_id??v.id??''
const stateTone=(s:string)=>s==='COMPLETED'?'good':s==='FAILED'||s==='INTERRUPTED'?'bad':s==='RUNNING'?'review':'neutral'
const pretty=(s:string)=>s.replaceAll('_',' ')
function transitionLabel(value?: string | null) {
  const labels: Record<string, string> = {
    NEGATIVE_TO_POSITIVE: 'Negative → Positive',
    POSITIVE_TO_NEGATIVE: 'Positive → Negative',
    UNCHANGED_NEGATIVE: 'Negative → Negative',
    UNCHANGED_POSITIVE: 'Positive → Positive',
  }
  return value ? labels[value] ?? pretty(value) : '—'
}
function Field({label,children}:{label:string;children:ReactNode}){return <label className="field"><span>{label}</span>{children}</label>}
function usePage<T>(url:string | null){const [data,setData]=useState<T|null>(null),[error,setError]=useState(''),[loading,setLoading]=useState(true),[tick,setTick]=useState(0);const refresh=useCallback(()=>setTick(x=>x+1),[]);useEffect(()=>{if (!url) return; const c=new AbortController();setLoading(true);setError('');api<T>(url,{signal:c.signal}).then(value=>{if(!c.signal.aborted)setData(value)}).catch(e=>{if(!c.signal.aborted)setError(e instanceof Error?e.message:String(e))}).finally(()=>{if(!c.signal.aborted)setLoading(false)});return()=>c.abort()},[url,tick]);return{data,error,loading,refresh}}
function runPageUrl(run:string,page:number,size:number,filters=''){return `${apiPath.results(run)}?page=${page}&page_size=${size}${filters}`}

function comparePolicies(previous: string, updated: string, signal?: AbortSignal) {
  return api<GuidelineComparison>(apiPath.compare, {
    method: 'POST', body: { previous_guideline_id: previous, updated_guideline_id: updated }, signal,
  })
}

export function AnalysisPage() {
  const [search] = useSearchParams()
  const [datasetId, setDatasetId] = useState('')
  const [old, setOld] = useState('')
  const [updated, setUpdated] = useState('')
  const [presetId, setPresetId] = useState('')
  const [modeOverride, setModeOverride] = useState<AnalysisMode | null>(null)
  const [budget, setBudget] = useState('0.2')
  const [budgetType, setBudgetType] = useState<'percent' | 'absolute'>('percent')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [starting, setStarting] = useState(false)
  const pendingRequest = useRef<{body: string; key: string} | null>(null)
  const role = useContext(WorkspaceRoleContext)
  const canStart = role === 'admin' || role === 'maintainer'
  const nav = useNavigate()
  const datasets = usePage<Page<Dataset>>(`${apiPath.datasets}?page=1&page_size=100`)
  const guides = usePage<{items: GuidelineMeta[]}>(apiPath.guidelines)
  const caps = usePage<Capabilities>(apiPath.capabilities)
  const presets = usePage<PolicyPresetList>(apiPath.policyPresets)
  const preset = presets.data?.items.find(item => item.id === presetId)
  const instance = presets.data?.instance_id
  const initialized = useRef<string | undefined>(undefined)
  const routePair = useRef('')
  const requestedDataset = search.get('datasetId')
  const listedDataset = datasets.data?.items.find(item => dsid(item) === requestedDataset)
  const requestedDetail = usePage<DatasetDetail>(requestedDataset && !listedDataset && !!datasets.data ? apiPath.dataset(requestedDataset) : null)
  const requestedPrevious = search.get('previous')
  const requestedUpdated = search.get('updated')

  useEffect(() => {
    if (datasets.data && !datasetId) {
      const extra = requestedDetail.data && dsid(requestedDetail.data) === requestedDataset ? requestedDetail.data : null
      const dataset = requestedDataset ? listedDataset ?? extra : datasets.data.items[0]
      if (dataset) setDatasetId(dsid(dataset))
    }
  }, [datasets.data, datasetId, requestedDataset, listedDataset, requestedDetail.data])

  useEffect(() => {
    if (!guides.data || presets.loading || (!requestedPrevious && !requestedUpdated)) return
    const key = JSON.stringify([requestedPrevious, requestedUpdated])
    if (routePair.current === key) return
    routePair.current = key
    const exists = (id: string | null) => guides.data?.items.some(item => item.guideline_id === id)
    const matched = presets.data?.items.find(item => item.status === 'READY' &&
      item.previous.guideline_id === requestedPrevious && item.updated.guideline_id === requestedUpdated)
    setPresetId(matched?.id ?? '')
    setOld(requestedPrevious && exists(requestedPrevious) ? requestedPrevious : '')
    setUpdated(requestedUpdated && requestedUpdated !== requestedPrevious && exists(requestedUpdated) ? requestedUpdated : '')
  }, [guides.data, presets.data, presets.loading, requestedPrevious, requestedUpdated])

  useEffect(() => {
    if (!instance || !guides.data || !presets.data || initialized.current === instance) return
    const previousInstance = initialized.current
    initialized.current = instance
    if (requestedPrevious || requestedUpdated) return
    const saved = readPolicy(instance, guides.data.items)
    if (saved?.presetId) {
      const ready = presets.data.items.find(item => item.id === saved.presetId && item.status === 'READY')
      if (!ready || ready.previous.guideline_id !== saved.previous || ready.updated.guideline_id !== saved.updated) {
        savePolicy(instance, null)
        setPresetId('')
        setOld('')
        setUpdated('')
        return
      }
    }
    if (saved) {
      setPresetId(saved.presetId ?? '')
      setOld(saved.previous)
      setUpdated(saved.updated)
    } else if (previousInstance) {
      setPresetId('')
      setOld('')
      setUpdated('')
    }
  }, [instance, guides.data, presets.data, requestedPrevious, requestedUpdated])

  const [comparisonData, setComparisonData] = useState<{previous: string; updated: string; result: GuidelineComparison} | null>(null)
  const [comparisonError, setComparisonError] = useState('')
  useEffect(() => {
    setComparisonData(null)
    setComparisonError('')
    if (!old || !updated || old === updated) return
    const controller = new AbortController()
    comparePolicies(old, updated, controller.signal).then(result => {
      if (!controller.signal.aborted) setComparisonData({ previous: old, updated, result })
    }).catch(cause => {
      if (!controller.signal.aborted) setComparisonError(cause instanceof Error ? cause.message : 'Comparison unavailable.')
    })
    return () => controller.abort()
  }, [old, updated])
  const comparison = comparisonData?.previous === old && comparisonData.updated === updated ? comparisonData.result : null

  useEffect(() => {
    if (!instance || !comparison || comparisonError) return
    if (presetId && (preset?.previous.guideline_id !== old || preset.updated.guideline_id !== updated)) return
    savePolicy(instance, {
      previous: old, updated, previousChecksum: comparison.previous_checksum,
      updatedChecksum: comparison.updated_checksum, ...(presetId ? {presetId} : {}),
    })
  }, [instance, comparison, comparisonError, preset, presetId, old, updated])

  const schema = useApiData(async signal => {
    if (!datasetId || !presetId) return null
    return { datasetId, schema: await api<DatasetSchema>(apiPath.datasetSchema(datasetId), { signal }) }
  }, [datasetId, Boolean(presetId)])
  const evidence = schema.data?.datasetId === datasetId && !schema.loading && !schema.error ? schema.data.schema : null
  const recommended = comparison && evidence ? recommendMode(evidence, comparison) : null
  const mode = datasetId && old && updated && old !== updated
    ? modeOverride ?? (presetId ? recommended : 'AUTO')
    : null
  const methods = comparison?.compatible_analysis_modes ?? caps.data?.analysis_modes ??
    ['AUTO', 'EXACT', 'ML_SETTING_1', 'ML_SETTING_2', 'REVIEW_ONLY']
  const canRegister = preset?.status === 'NEEDS_CONFIRMATION' && !preset.conflicting_ids.length

  function selectPreset(item?: PolicyPreset) {
    setError('')
    setPresetId(item?.id ?? '')
    setModeOverride(null)
    setOld(item?.status === 'READY' ? item.previous.guideline_id ?? '' : '')
    setUpdated(item?.status === 'READY' ? item.updated.guideline_id ?? '' : '')
    if (!item && instance) savePolicy(instance, null)
  }

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (!readyToRun || busy || !canStart) return
    setBusy(true)
    setError('')
    try {
      let previous = old, next = updated, chosen = mode, checked = comparison
      if (preset && canRegister && evidence) {
        setStarting(true)
        const activated = await api<PolicyPreset>(apiPath.activatePolicyPreset(preset.id), {
          method: 'POST', body: { confirm: true },
        })
        previous = activated.previous.guideline_id ?? ''
        next = activated.updated.guideline_id ?? ''
        if (!previous || !next) throw Error('This policy could not be registered. Choose another policy.')
        checked = await comparePolicies(previous, next)
        chosen = modeOverride ?? recommendMode(evidence, checked)
        setOld(previous); setUpdated(next)
        presets.refresh(); guides.refresh()
      }
      if (!chosen || (checked && !checked.compatible_analysis_modes.includes(chosen))) {
        throw Error('Choose a method supported for this policy and dataset.')
      }
      const body: AnalysisRequest = {
        dataset_id: datasetId, previous_guideline_id: previous, updated_guideline_id: next,
        mode: chosen, review_budget: { type: budgetType, value: Number(budget) },
      }
      if (instance && checked) savePolicy(instance, { previous, updated: next, previousChecksum: checked.previous_checksum,
        updatedChecksum: checked.updated_checksum, ...(presetId ? {presetId} : {}) })
      const serialized = JSON.stringify(body)
      if (pendingRequest.current?.body !== serialized) pendingRequest.current = {body: serialized, key: crypto.randomUUID()}
      const result = await api<{run_id: string}>(apiPath.analyses, {
        method: 'POST', body, idempotencyKey: pendingRequest.current.key,
      })
      nav(`/workspace/runs/${result.run_id}`)
    } catch (cause) {
      setError(cause instanceof ApiError && cause.code === 'CAPACITY_EXCEEDED'
        ? 'The analysis queue is full. Check History and try again after a run finishes.'
        : cause instanceof Error ? cause.message : String(cause))
    } finally {
      setBusy(false)
      setStarting(false)
    }
  }

  function changeManual(role: 'previous' | 'updated', value: string) {
    setPresetId('')
    setModeOverride(null)
    if (role === 'previous') setOld(value)
    else setUpdated(value)
  }

  const readyToRun = !!datasetId && (Boolean(canRegister && evidence) ||
    (!!mode && !!old && !!updated && old !== updated && (!presetId || (!!comparison && !!evidence))))
  return <div className="workspace-page">
    <PageHeading title="Analysis"/>
    {!canStart && <Notice>You can view existing runs in <Link to="/workspace/runs">History</Link>.</Notice>}
    {canStart && <Panel className="analysis-form"><form className="stack" onSubmit={event => void submit(event)}>
      <div className="analysis-step">
        <Field label="Dataset"><select required value={datasetId} disabled={busy} onChange={event => setDatasetId(event.target.value)}>
          <option value="">Choose a dataset</option>{datasets.data?.items.map(item =>
            <option key={dsid(item)} value={dsid(item)}>{item.original_filename} · {item.record_count.toLocaleString()} records</option>)}
          {!listedDataset && requestedDetail.data && dsid(requestedDetail.data) === requestedDataset &&
            <option value={requestedDataset}>{requestedDetail.data.original_filename}</option>}
        </select></Field>
        {datasets.loading && <Loading label="Loading datasets…"/>}
        {datasets.error && <ErrorState message={datasets.error} retry={datasets.refresh}/>}
        {requestedDetail.error && <ErrorState message={requestedDetail.error} retry={requestedDetail.refresh}/>}
        <Link to="/workspace/datasets">Browse or upload datasets</Link>
      </div>
      <div className="analysis-step">
        <Field label="Policy change"><select value={presetId} disabled={busy} onChange={event =>
          selectPreset(presets.data?.items.find(item => item.id === event.target.value))}>
          <option value="">Choose a policy change</option>{presets.data?.items.map(item => <option key={item.id} value={item.id}>{item.title}</option>)}
        </select></Field>
        {presets.loading && <Loading label="Loading policies…"/>}
        {presets.error && <ErrorState message={presets.error} retry={presets.refresh}/>}
        {preset && <div className="policy-rules"><span><strong>Previous</strong> {ruleLabel(preset.previous.rule)}</span>
          <span><strong>Updated</strong> {ruleLabel(preset.updated.rule)}</span></div>}
        {preset && preset.status !== 'READY' && !canRegister && <Notice tone="warning">
          This policy conflicts with a saved rule. Choose a different policy or <Link to="/workspace/guidelines">inspect saved policies</Link>.
        </Notice>}
        {mode ? <p className="analysis-recommendation" role="status" aria-label="Analysis method"><strong>{modeOverride ? 'Method' : 'Recommended'}</strong> {methodLabel(mode)}</p>
          : canRegister && evidence ? <p>The method is chosen when you start.</p> : null}
        {(mode === 'ML_SETTING_1' || mode === 'ML_SETTING_2') && <p>Model rankings help prioritize review. A reviewer still decides what changes.</p>}
        {comparisonError && <Notice tone="error">{comparisonError}</Notice>}
        {schema.error && <ErrorState message={schema.error} retry={schema.refresh}/>}
      </div>
      <div className="analysis-step">
        <Button type="submit" loading={busy} disabled={!readyToRun} icon={<Play size={16}/>}>{starting ? 'Preparing policy…' : 'Start analysis'}</Button>
        {error && <Notice tone="error">{error}</Notice>}
      </div>
      <details className="policy-setup"><summary>Advanced settings</summary>
        <div className="panel-grid analysis-budget mt-16">
          <Field label="Review budget type"><select value={budgetType} disabled={busy} onChange={event => setBudgetType(event.target.value as 'percent' | 'absolute')}>
            <option value="percent">Fraction of records</option><option value="absolute">Record count</option>
          </select></Field>
          <Field label={budgetType === 'percent' ? 'Review budget fraction' : 'Review record count'}>
            <input required disabled={busy} type="number" min="0" max={budgetType === 'percent' ? '1' : undefined} step={budgetType === 'percent' ? '0.01' : '1'} value={budget} onChange={event => setBudget(event.target.value)}/>
          </Field>
        </div>
        <Field label="Previous guideline"><select value={old} disabled={busy} onChange={event => changeManual('previous', event.target.value)}>
          <option value="">Choose version</option>{guides.data?.items.map(item => <option key={item.guideline_id} value={item.guideline_id}>{item.guideline_id} · {item.version}</option>)}
        </select></Field>
        <Field label="Updated guideline"><select value={updated} disabled={busy} onChange={event => changeManual('updated', event.target.value)}>
          <option value="">Choose version</option>{guides.data?.items.map(item => <option key={item.guideline_id} value={item.guideline_id}>{item.guideline_id} · {item.version}</option>)}
        </select></Field>
        <Field label="Analysis mode"><select value={modeOverride ?? ''} disabled={busy} onChange={event => setModeOverride((event.target.value || null) as AnalysisMode | null)}>
          <option value="">Use recommended method</option>{methods.map(method => <option key={method} value={method}>{methodLabel(method)}</option>)}
        </select></Field>
        {comparison && <p>Scores used: {comparison.required_annotation_evidence.map(field => field.replaceAll('_', ' ')).join(', ') || 'None listed'}</p>}
        <Link to="/workspace/guidelines">Manage custom policies</Link>
      </details>
    </form></Panel>}
  </div>
}

function ruleLabel(rule: ThresholdRule) {
  return `${rule.field.replaceAll('_', ' ')} ${rule.operator === '>=' ? '≥' : rule.operator} ${rule.threshold.toFixed(2)}`
}

function ExactEvidence({ result }: { result: ImpactResult }) {
  const evidence = result.evidence_summary
  if (evidence?.evidence_type !== 'AGGREGATE_SCORE_RULE_EVALUATION') return null
  const scores = Array.isArray(evidence.attributes) ? evidence.attributes.flatMap((item: unknown) => {
    if (typeof item !== 'object' || item === null || !('attribute' in item) || !('supplied_score' in item)
        || typeof item.attribute !== 'string' || typeof item.supplied_score !== 'number') return []
    return [{ attribute: item.attribute, score: item.supplied_score }]
  }) : []
  function threshold(rule: unknown) {
    if (typeof rule !== 'object' || rule === null || !('field' in rule) || !('operator' in rule)
        || !('threshold' in rule) || typeof rule.field !== 'string' || typeof rule.operator !== 'string'
        || typeof rule.threshold !== 'number') return null
    return `${rule.field.replaceAll('_', ' ')} ${rule.operator === '>=' ? '≥' : rule.operator} ${rule.threshold}`
  }
  const previous = threshold(evidence.previous_rule)
  const updated = threshold(evidence.updated_rule)
  return <>
    {scores.map(({ attribute, score }) => <p key={attribute}><strong>Recorded {attribute.replaceAll('_', ' ')} score</strong> {score}</p>)}
    {previous && <p><strong>Previous rule</strong> {previous}</p>}
    {updated && <p><strong>Updated rule</strong> {updated}</p>}
  </>
}

export function RunsPage() {
  const [page, setPage] = useState(1)
  const [error, setError] = useState('')
  const [retrying, setRetrying] = useState('')
  const runs = usePage<Page<AnalysisListItem>>(apiPath.analyses + '?page=' + page + '&page_size=20')
  const datasets = usePage<Page<Dataset>>(apiPath.datasets + '?page=1&page_size=100')
  const notice = (useLocation().state as {notice?: string} | null)?.notice

  async function retry(id: string) {
    setError('')
    setRetrying(id)
    try {
      const result = await api<{ run_id: string }>(apiPath.retry(id), { method: 'POST' })
      navigate('/workspace/runs/' + encodeURIComponent(result.run_id))
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not start another run.')
    } finally {
      setRetrying('')
    }
  }
  const navigate = useNavigate()
  return <div className="workspace-page">
    <PageHeading title="History"
      actions={<Link className="button primary" to="/workspace/analysis">New analysis <ArrowRight size={16} aria-hidden="true"/></Link>}/>
    {error && <Notice tone="error">{error}</Notice>}
    {notice && <Notice tone="success">{notice}</Notice>}
    {runs.loading ? <Loading label="Loading runs…"/> : runs.error ? <ErrorState title="Could not load run history" message={runs.error} retry={runs.refresh}/>
      : runs.data?.items.length ? <Panel>
        <ul className="review-list">
          {runs.data.items.map(run => {
            const filename = run.dataset_name ?? datasets.data?.items.find(item => dsid(item) === run.dataset_id)?.original_filename
            const date = new Date(run.created_at).toLocaleString()
            return <li key={run.id}>
              <div className="review-item-heading">
                <Link className="run-link" to={'/workspace/runs/' + encodeURIComponent(run.id)}><strong>{filename ?? 'Analysis run'}</strong><span className="sr-only"> from {date}</span></Link>
                <StatusLabel tone={stateTone(run.status)}>{pretty(run.status)}</StatusLabel>
              </div>
              <p>{methodLabel(run.mode)} · <time dateTime={run.created_at}>{date}</time></p>
              {['FAILED', 'INTERRUPTED'].includes(run.status) && <div><Button variant="white" size="small" disabled={!!retrying} loading={retrying === run.id} onClick={() => void retry(run.id)}>Retry analysis</Button></div>}
            </li>
          })}
        </ul>
        <ReviewPagination page={page} total={runs.data.total} onPage={setPage}/>
      </Panel> : <EmptyState title="No analysis runs yet" message="Choose a dataset and a policy pair to start."
        action={<Link className="button primary" to="/workspace/analysis">Set up an analysis</Link>}/>}
  </div>
}

function ResultPageJump({page, total, select}: {page: number; total: number; select: (page: number) => void}) {
  const [target, setTarget] = useState(String(page))
  const last = Math.ceil(total / 20)
  if (last <= 1) return null
  return <form className="pagination" onSubmit={event => {
    event.preventDefault()
    const value = Number(target)
    if (Number.isInteger(value) && value >= 1 && value <= last) select(value)
  }}>
    <label htmlFor="result-page-number">Jump to page</label>
    <input id="result-page-number" aria-label="Result page number" type="number" min={1} max={last}
      value={target} onChange={event => setTarget(event.target.value)} required/>
    <Button type="submit" variant="white" size="small">Go</Button>
  </form>
}

const progressLabels: Record<string, string> = {
  QUEUED: 'Waiting to start', VALIDATING: 'Checking inputs', INPUT_VALIDATION: 'Checking inputs',
  RUNNING: 'Analyzing records', IMPACT_ANALYSIS: 'Analyzing records', OUTPUT_VERIFICATION: 'Verifying results',
  COMPLETED: 'Completed', FAILED: 'Failed', CANCELLED: 'Cancelled', INTERRUPTED: 'Interrupted',
}

export function ResultsPage() {
  const {id = ''} = useParams()
  const navigate = useNavigate()
  const role = useContext(WorkspaceRoleContext)
  const [filter, setFilter] = useState('')
  const [page, setPage] = useState(1)
  const [selected, setSelected] = useState<ImpactResult | null>(null)
  const [run, setRun] = useState<Run | null>(null)
  const [runError, setRunError] = useState('')
  const [notFound, setNotFound] = useState(false)
  const [actionBusy, setActionBusy] = useState(false)
  const [actionError, setActionError] = useState('')
  const [confirmDelete, setConfirmDelete] = useState(false)
  const current = run?.run_id === id ? run : null
  const completed = current?.status === 'COMPLETED'
  const summary = usePage<RunSummary>(completed ? apiPath.summary(id) : null)
  const url = runPageUrl(id, page, 20, filter ? '&impact_status=' + encodeURIComponent(filter) : '')
  const results = usePage<Page<ImpactResult>>(completed ? url : null)
  const dataset = usePage<DatasetDetail>(current?.dataset_id ? apiPath.dataset(current.dataset_id) : null)
  const filename = dataset.data && dsid(dataset.data) === current?.dataset_id ? dataset.data.original_filename : null

  useEffect(() => {
    let active = true, timer = 0, ctrl: AbortController | undefined
    setRun(null); setRunError(''); setNotFound(false); setPage(1); setFilter(''); setSelected(null); setConfirmDelete(false)
    const poll = async () => {
      ctrl = new AbortController()
      try {
        const value = await api<Run>(apiPath.analysis(id), {signal: ctrl.signal})
        if (!active) return
        setRun(value); setRunError('')
        if (!['COMPLETED', 'FAILED', 'INTERRUPTED', 'CANCELLED'].includes(value.status)) timer = window.setTimeout(() => void poll(), 1500)
      } catch (error) {
        if (!active || ctrl.signal.aborted) return
        setRunError(error instanceof Error ? error.message : String(error))
        if (error instanceof ApiError && error.status === 404) setNotFound(true)
        else timer = window.setTimeout(() => void poll(), 4000)
      }
    }
    void poll()
    return () => {active = false; window.clearTimeout(timer); ctrl?.abort()}
  }, [id])

  async function changeRun(action: 'cancel' | 'retry') {
    setActionBusy(true); setActionError('')
    try {
      const updated = await api<{run_id: string}>(apiPath[action](id), {method: 'POST'})
      if (action === 'retry') navigate('/workspace/runs/' + encodeURIComponent(updated.run_id))
      else setRun(await api<Run>(apiPath.analysis(id)))
    } catch (cause) {
      setActionError(cause instanceof Error ? cause.message : 'Could not update this analysis.')
    } finally {setActionBusy(false)}
  }

  async function remove() {
    const reply = await api<{cleanup_pending?: boolean} | undefined>(apiPath.analysis(id), {method: 'DELETE'})
    navigate('/workspace/runs', {replace: true, state: {notice: reply?.cleanup_pending
      ? 'Analysis removed. File cleanup is pending.' : 'Analysis results deleted.'}})
  }

  const progress = current?.progress
  const stats = summary.data ? [
    ['Total records', summary.data.total_submitted_records], ['Affected', summary.data.verified_affected_records],
    ['Unaffected', summary.data.verified_unaffected_records], ['Records requiring review', summary.data.review_candidate_records],
  ] as const : []
  return <div className="workspace-page">
    <PageHeading title={filename ?? 'Analysis run'} actions={<Link className="button white" to="/workspace/runs">History</Link>}/>
    {runError && (notFound ? <EmptyState title="Analysis unavailable" message="This analysis could not be found. Open History to choose another run."/>
      : <Notice tone="warning">Could not check run status. Retrying automatically. <Link to="/docs#local-startup">Connection help</Link>
        <details><summary>Connection details</summary><p>{runError}</p></details></Notice>)}
    {!current && !runError && <Loading label="Loading run status…"/>}
    {current && !completed && <Panel>
      <div className="panel-head"><div><span className="sr-only" role="status">Analysis status: {pretty(current.status)}</span>
        <h2>{progressLabels[current.status] ?? pretty(current.status)}</h2>
        <p>{progress && progressLabels[progress.stage] !== progressLabels[current.status] && (progressLabels[progress.stage] ?? progress.stage) + ' · '}
          {(progress?.processed_records ?? 0).toLocaleString()} of {progress?.total_records?.toLocaleString() ?? '—'} records</p></div>
        {typeof progress?.percent === 'number' && <strong className="metric-value">{Math.floor(progress.percent)}%</strong>}
      </div>
      {typeof progress?.percent === 'number' && <progress className="run-progress" aria-label="Analysis progress" value={progress.percent} max={100}/>}
      {current.error_summary && <Notice tone="error">{current.error_summary.message}</Notice>}
      {actionError && <Notice tone="error">{actionError}</Notice>}
      {current.can_cancel && <Button variant="white" loading={actionBusy} onClick={() => void changeRun('cancel')}>Cancel analysis</Button>}
      {current.can_retry && <Button loading={actionBusy} onClick={() => void changeRun('retry')}>Retry analysis</Button>}
    </Panel>}
    {completed && current && <>
      <div className="quick-links">
        <Link className="button primary" to={runDestination('review', id)}>Review results</Link>
        <Link className="button white" to={runDestination('exports', id)}>Download results</Link>
        {(role === 'admin' || role === 'maintainer') && <>
          <Link className="button white" to={'/workspace/analysis?datasetId=' + encodeURIComponent(current.dataset_id)}>Start another analysis</Link>
          <Button variant="white" onClick={() => setConfirmDelete(true)}>Delete results</Button>
        </>}
      </div>
      <span className="sr-only" role="status">Analysis status: COMPLETED</span>
      {summary.loading ? <Loading label="Loading summary…"/> : summary.error ? <ErrorState message={summary.error} retry={summary.refresh}/>
        : <dl className="result-stats">{stats.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value?.toLocaleString() ?? '—'}</dd></div>)}</dl>}
      <Panel>
        <div className="panel-head"><h2>Record results</h2><Field label="Result type"><select value={filter} onChange={event => {setFilter(event.target.value); setPage(1)}}>
          <option value="">All results</option>{Object.entries(resultLabels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </select></Field></div>
        {results.loading ? <Loading label="Loading records…"/> : results.error ? <ErrorState title="Could not load records" message={results.error} retry={results.refresh}/>
          : !results.data?.items.length ? <EmptyState title="No matching records" message="Choose another result type."/>
          : <>
            <div className="table-wrap" tabIndex={0} role="region" aria-label="Analysis record results">
              <table className="data-table compact-table"><thead><tr><th scope="col">Record</th><th scope="col">Result</th><th scope="col">Label change</th><th scope="col">Details</th></tr></thead>
                <tbody>{results.data.items.map(record => <tr key={record.record_id}><td>{record.record_id}</td>
                  <td><StatusLabel tone={record.impact_status === 'VERIFIED_AFFECTED' ? 'affected' : 'neutral'}>{resultLabels[record.impact_status]}</StatusLabel></td>
                  <td>{transitionLabel(record.verified_transition)}</td>
                  <td><Button variant="white" size="small" onClick={() => setSelected(record)} aria-label={'Inspect ' + record.record_id}>Inspect</Button></td>
                </tr>)}</tbody>
              </table>
            </div>
            <ReviewPagination page={page} total={results.data.total} onPage={setPage}/>
            <ResultPageJump key={page} page={page} total={results.data.total} select={setPage}/>
          </>}
      </Panel>
    </>}
    {current && <details className="policy-setup"><summary>Technical run details</summary><p>Run ID · <code>{id}</code></p>
      <p>Policies · <code>{current.previous_guideline_id}</code> → <code>{current.updated_guideline_id}</code></p></details>}
    {selected && <ReviewEvidence key={selected.record_id} recordId={selected.record_id} result={selected} runId={id} onClose={() => setSelected(null)}/>}
    {confirmDelete && <DeleteDialog title="Delete analysis results?" description="This removes the run, result files and download links from DataPrecept. The source dataset and downloaded copies stay in place. Runs with review decisions or a retention hold are kept." confirm={remove} onClose={() => setConfirmDelete(false)}/>}
  </div>
}

function CompletedRunPicker({ runId, onChange, disabled }: {
  runId: string
  onChange: (id: string) => void
  disabled: boolean
}) {
  const runs = usePage<Page<AnalysisListItem>>(apiPath.analyses + '?page=1&page_size=100')
  const completed = runs.data?.items.filter(run => run.status === 'COMPLETED') ?? []
  return <Panel>
    <Field label="Completed analysis run">
      <select value={runId} onChange={event => onChange(event.target.value)} disabled={disabled}>
        <option value="">Choose a run</option>
        {runId && !completed.some(run => run.id === runId) && <option value={runId}>Selected analysis</option>}
        {completed.map(run => <option key={run.id} value={run.id}>
          {run.dataset_name ?? methodLabel(run.mode)} · {new Date(run.created_at).toLocaleString()}
        </option>)}
      </select>
    </Field>
    {runs.loading && <Loading label="Loading recent runs…"/>}
    {runs.error && <ErrorState message={runs.error} retry={runs.refresh}/>}
    <div className="workflow-actions">
      {runId && <Link to={'/workspace/runs/' + encodeURIComponent(runId)}>Back to run results</Link>}
      <Link to="/workspace/runs">Browse run history</Link>
    </div>
  </Panel>
}

export function ReviewPage() {
  const [search, setSearch] = useSearchParams()
  const runId = search.get('run') ?? ''
  const [busy, setBusy] = useState('')
  return <div className="workspace-page">
    <PageHeading title="Review" description="Check each record before deciding whether its label should change."/>
    <CompletedRunPicker runId={runId} disabled={!!busy} onChange={id => setSearch(id ? {run: id} : {})}/>
    {runId ? <RunReview key={runId} runId={runId} busy={busy} setBusy={setBusy}/>
      : <EmptyState title="Choose a run to review" message="Select a completed run above or open one from Analysis history."/>}
  </div>
}

const reviewPageSize = 20

function ReviewPagination({ page, total, onPage }: { page: number; total: number; onPage: (page: number) => void }) {
  if (total <= reviewPageSize) return null
  return <div className="pagination">
    <span>Page {page} of {Math.ceil(total / reviewPageSize)} · {total} records</span>
    <div>
      <Button variant="white" size="small" disabled={page <= 1} onClick={() => onPage(page - 1)}>Previous</Button>
      <Button variant="white" size="small" disabled={page * reviewPageSize >= total} onClick={() => onPage(page + 1)}>Next</Button>
    </div>
  </div>
}

function RunReview({ runId, busy, setBusy }: { runId: string; busy: string; setBusy: (record: string) => void }) {
  const [proposalPage, setProposalPage] = useState(1)
  const [queuePage, setQueuePage] = useState(1)
  const [selected, setSelected] = useState<{id: string; result?: ImpactResult} | null>(null)
  const role = useContext(WorkspaceRoleContext)
  const canDecide = role === 'admin' || role === 'reviewer'
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')
  const [saved, setSaved] = useState<Record<string, ReviewDecisionValue>>({})
  const progress = usePage<ReviewProgress | null>(apiPath.reviewProgress(runId))
  const proposals = usePage<Page<ImpactResult>>(runPageUrl(runId, proposalPage, reviewPageSize, '&impact_status=VERIFIED_AFFECTED'))
  const queue = usePage<Page<ReviewItem>>(apiPath.reviewQueue(runId) + '?page=' + queuePage + '&page_size=' + reviewPageSize)

  async function decide(item: ReviewItem | ImpactResult, decision: ReviewDecisionValue, label?: 0 | 1) {
    if (busy || !canDecide) return
    setBusy(item.record_id)
    setError('')
    setNotice('')
    try {
      const history = await api<{items: ReviewDecision[]}>(apiPath.reviews(runId) + '?record_id=' + encodeURIComponent(item.record_id))
      const latest = history.items.at(-1)
      const body: ReviewDecisionRequest = {
        record_id: item.record_id, decision, ...(label === undefined ? {} : {updated_label: label}),
        expected_version: latest?.version ?? null, note: 'Reviewed in DataPrecept workspace',
      }
      const result = await api<ReviewWriteResponse>(apiPath.reviews(runId), {
        method: 'POST', body, idempotencyKey: crypto.randomUUID(),
      })
      setSaved(previous => ({ ...previous, [item.record_id]: result.decision }))
      setNotice('Decision saved for ' + item.record_id + '.')
      queue.refresh()
      progress.refresh()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause))
    } finally {
      setBusy('')
    }
  }

  return <>
    {error && <Notice tone="error">{error}</Notice>}
    {notice && <Notice tone="success">{notice}</Notice>}
    <Panel>
      <div className="panel-head">
        <h2>Review progress</h2>
        <Link className={`button ${progress.data?.approved ? 'primary' : 'white'}`} to={runDestination('exports', runId)}>Open downloads</Link>
      </div>
      {progress.loading ? <Loading label="Checking saved decisions…"/>
        : progress.error ? <ErrorState message={progress.error} retry={progress.refresh}/>
          : progress.data ? <dl className="review-progress" aria-label="Review counts" aria-live="polite">
            <div><dt>Requires review</dt><dd>{progress.data.total.toLocaleString()}</dd></div>
            <div><dt>Pending</dt><dd>{progress.data.pending.toLocaleString()}</dd></div>
            <div><dt>Completed</dt><dd>{progress.data.completed.toLocaleString()}</dd></div>
            <div><dt>Approved changes</dt><dd>{progress.data.approved.toLocaleString()}</dd></div>
            <div><dt>Deferred</dt><dd>{progress.data.deferred.toLocaleString()}</dd></div>
          </dl> : <p>Review totals are unavailable for this older analysis. You can still open records and save decisions.</p>}
    </Panel>
    <Panel>
      <div className="panel-head"><h2>Proposed changes</h2></div>
      {proposals.loading ? <Loading/> : proposals.error ? <ErrorState message={proposals.error} retry={proposals.refresh}/>
        : proposals.data?.items.length ? <ul className="review-list">
          {proposals.data.items.map(item => <li key={item.record_id}>
            <div className="review-item-heading"><strong className="record-id">{item.record_id}</strong>
              <Button variant="white" size="small" onClick={() => setSelected({id: item.record_id, result: item})}>View record</Button></div>
            <p>Previous label <strong>{item.computed_previous_label ?? item.previous_label ?? '—'}</strong> · Proposed label <strong>{item.proposed_updated_label ?? '—'}</strong></p>
            <p>The previous and updated rules assign different labels to the recorded scores.</p>
            {saved[item.record_id] && <p className="text-muted">Saved decision · {pretty(saved[item.record_id])}</p>}
            {canDecide && <div className="review-actions">
              <Button variant="coral" size="small" disabled={!!busy} loading={busy === item.record_id} onClick={() => void decide(item, 'APPROVE_PROPOSAL')}>Approve proposal</Button>
              <Button variant="white" size="small" disabled={!!busy} onClick={() => void decide(item, 'REJECT_PROPOSAL')}>Reject proposal</Button>
              <Button variant="white" size="small" disabled={!!busy} onClick={() => void decide(item, 'DEFER')}>Defer</Button>
            </div>}
            {canDecide && <details className="policy-setup"><summary>Assign a label manually</summary>
              <div className="review-actions">
                <Button variant="white" size="small" disabled={!!busy} onClick={() => void decide(item, 'ASSIGN_UPDATED_LABEL', 0)}>Assign label 0</Button>
                <Button variant="white" size="small" disabled={!!busy} onClick={() => void decide(item, 'ASSIGN_UPDATED_LABEL', 1)}>Assign label 1</Button>
              </div>
            </details>}
          </li>)}
        </ul> : <p className="text-muted">This run has no verified label changes to approve.</p>}
      <ReviewPagination page={proposalPage} total={proposals.data?.total ?? 0} onPage={setProposalPage}/>
    </Panel>
    <Panel>
      <div className="panel-head"><div><h2>Other records to review</h2><p>Model rankings help choose what to review first.</p></div></div>
      {queue.loading ? <Loading/> : queue.error ? <ErrorState message={queue.error} retry={queue.refresh}/>
        : queue.data?.items.length ? <ul className="review-list">
          {queue.data.items.map(item => <li key={item.record_id}>
            <div className="review-item-heading"><strong className="record-id">{item.record_id}</strong>
              <Button variant="white" size="small" onClick={() => setSelected({id: item.record_id})}>View record</Button></div>
            <p>{item.review_priority === 'MODEL_RANKED' ? 'Ranked by model' : 'Needs human review'} · {pretty(item.decision_status)}</p>
            {!!item.reason_codes.length && <details className="policy-setup"><summary>Why this record is here</summary><p>{item.reason_codes.map(pretty).join(', ')}</p></details>}
            {canDecide && <div className="review-actions">
              <Button variant="white" size="small" disabled={!!busy} loading={busy === item.record_id} onClick={() => void decide(item, 'DEFER')}>Defer</Button>
              <Button variant="white" size="small" disabled={!!busy} onClick={() => void decide(item, 'NEEDS_CONTEXT')}>Needs context</Button>
            </div>}
          </li>)}
        </ul> : <p className="text-muted">There are no other records in this review queue.</p>}
      <ReviewPagination page={queuePage} total={queue.data?.total ?? 0} onPage={setQueuePage}/>
    </Panel>
    {selected && <ReviewEvidence key={selected.id} recordId={selected.id} result={selected.result} runId={runId} onClose={() => setSelected(null)}/>}
  </>
}

function ReviewEvidence({ recordId, result, runId, onClose }: { recordId: string; result?: ImpactResult; runId: string; onClose: () => void }) {
  const param = '?record_id=' + encodeURIComponent(recordId)
  const history = usePage<{items: ReviewDecision[]}>(apiPath.reviews(runId) + param)
  const details = usePage<Page<ImpactResult>>(result ? null : apiPath.results(runId) + param)
  const source = useApiData<{text: string | null}>(signal => api(apiPath.analysis(runId) + '/original-record' + param,
    { signal, timeoutMs: 180000 }), [runId, recordId])
  const record = result ?? details.data?.items[0]
  const latest = history.data?.items.at(-1)
  return <EvidenceDialog title={'Record ' + recordId} onClose={onClose}>
    <h3>Original content</h3>
    {source.loading ? <Loading label="Finding the original record…"/> : source.error ? <ErrorState message={source.error} retry={source.refresh}/>
      : <p className="record-content">{source.data?.text || 'This record has no source text.'}</p>}
    {record ? <>
      <dl className="record-labels"><div><dt>Previous label</dt><dd>{record.computed_previous_label ?? record.previous_label ?? 'Unavailable'}</dd></div>
        <div><dt>Proposed label</dt><dd>{record.proposed_updated_label ?? 'No proposal'}</dd></div></dl>
      <h3>Reason</h3>
      {record.effective_method === 'EXACT_RULES' ? <><p>{resultLabels[record.impact_status]}</p><ExactEvidence result={record}/></>
        : <p>{record.effective_method === 'ML_RANKING' ? 'The model ranked this record for human review.' : 'There was not enough evidence to verify a label change.'}</p>}
      <details className="policy-setup"><summary>Technical evidence</summary><pre>{JSON.stringify(record.evidence_summary, null, 2)}</pre></details>
    </> : details.error ? <ErrorState message={details.error} retry={details.refresh}/> : <Loading label="Loading record details…"/>}
    {history.loading ? <Loading label="Loading the saved decision…"/> : history.error
      ? <ErrorState message={history.error} retry={history.refresh}/>
      : <p><strong>Latest decision</strong> {latest ? pretty(latest.decision) : 'No decision saved'}</p>}
  </EvidenceDialog>
}

export function ExportsPage() {
  const [search, setSearch] = useSearchParams()
  const runId = search.get('run') ?? ''
  const [busy, setBusy] = useState<ExportType | null>(null)
  return <div className="workspace-page">
    <WorkspaceBreadcrumb label="Exports"/>
    <PageHeading title="Run downloads" description="Download approved label changes or supporting evidence."/>
    <CompletedRunPicker runId={runId} disabled={!!busy} onChange={id => setSearch(id ? {run: id} : {})}/>
    {runId ? <RunDownloads key={runId} runId={runId} busy={busy} setBusy={setBusy}/>
      : <EmptyState title="Choose a run to download" message="Select a completed run above or open one from Analysis history."/>}
  </div>
}

const approvedPatch: ExportType = 'approved_migration_patch.csv'
const streamingExports: ExportType[] = ['impact_results.jsonl', 'review_queue.csv', 'migration_proposals.csv']

function RunDownloads({ runId, busy, setBusy }: {
  runId: string; busy: ExportType | null; setBusy: (type: ExportType | null) => void
}) {
  const types = usePage<{items: ExportType[]}>(apiPath.exportList(runId))
  const [error, setError] = useState('')
  async function get(type: ExportType, stream = false) {
    if (busy) return
    setBusy(type)
    setError('')
    try {
      await download(apiPath.exportFile(runId, type), 'dataprecept-' + runId.slice(0, 8) + '-' + type, undefined, stream)
    } catch (cause) {
      if (!(cause instanceof DOMException && cause.name === 'AbortError')) {
        setError(cause instanceof Error ? cause.message : String(cause))
      }
    } finally {
      setBusy(null)
    }
  }
  const other = types.data?.items.filter(type => type !== approvedPatch) ?? []
  return <div className="mt-16">
    {busy && <p role="status">Preparing your download…</p>}
    {error && <Notice tone="error">{error}</Notice>}
    {types.loading ? <Loading label="Loading downloads…"/> : types.error ? <ErrorState message={types.error} retry={types.refresh}/>
      : types.data?.items.length ? <>
        {types.data.items.includes(approvedPatch) && <Panel className="export-row">
          <div><h2>Approved label changes</h2><p>This CSV includes saved approvals and labels assigned by a reviewer. It contains only headers until a qualifying decision is saved.</p></div>
          <Button variant="coral" disabled={!!busy} loading={busy === approvedPatch} icon={<Download size={16}/>} onClick={() => void get(approvedPatch)}>Download approved CSV</Button>
        </Panel>}
        {!!other.length && <details className="panel policy-setup mt-16">
          <summary>Other reports and audit files</summary>
          {'showSaveFilePicker' in window && types.data.items.includes(approvedPatch) && <Button variant="white" size="small" disabled={!!busy} onClick={() => void get(approvedPatch, true)}>Save a large approved CSV</Button>}
          <ul className="review-list">{other.map(type => <li className="review-item-heading" key={type}>
            <strong className="record-id">{type}</strong>
            <div className="row-actions">
              <Button variant="white" size="small" disabled={!!busy} loading={busy === type} onClick={() => void get(type)}>Download {type}</Button>
              {'showSaveFilePicker' in window && streamingExports.includes(type) && <Button variant="white" size="small" disabled={!!busy} onClick={() => void get(type, true)}>Stream {type} to disk</Button>}
            </div>
          </li>)}</ul>
        </details>}
      </> : <EmptyState title="No downloads available" message="The server returned no files for this run."/>}
  </div>
}
