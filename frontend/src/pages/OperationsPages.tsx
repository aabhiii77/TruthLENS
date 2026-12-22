import { useCallback, useEffect, useRef, useState } from 'react'
import type { FormEvent, ReactNode } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router'
import { ArrowRight, Download, Play } from 'lucide-react'
import { Button, EmptyState, ErrorState, EvidenceDialog, Loading, Notice, PageHeading, Panel, StatusLabel } from '../components/ui'
import { WorkspaceBreadcrumb } from '../components/navigation/Navigation'
import { methodLabel, resultLabels, reviewQueueLabels, runDestination } from './runLabels'
import { useApiData } from '../hooks/useApiData'
import { readPolicy, recommendMode, savePolicy } from '../services/api/policyPreferences'
import { api, apiPath, download } from '../services/api/client'
import type { AnalysisListItem, AnalysisMode, AnalysisRequest, Capabilities, Dataset, DatasetDetail, DatasetSchema, ExportType, GuidelineComparison, GuidelineMeta, ImpactResult, Page, PolicyPreset, PolicyPresetList, ReviewDecision, ReviewDecisionRequest, ReviewDecisionValue, ReviewItem, ReviewWriteResponse, Run, RunSummary, ThresholdRule } from '../types/api'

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
  const [activating, setActivating] = useState(false)
  const [error, setError] = useState('')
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
  const requestedPrevious = search.get('previous')
  const requestedUpdated = search.get('updated')

  useEffect(() => {
    if (datasets.data && !datasetId) {
      const requested = datasets.data.items.find(item => dsid(item) === requestedDataset)
      const dataset = requested ?? datasets.data.items[0]
      if (dataset) setDatasetId(dsid(dataset))
    }
  }, [datasets.data, datasetId, requestedDataset])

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
    api<GuidelineComparison>(apiPath.compare, {
      method: 'POST', body: { previous_guideline_id: old, updated_guideline_id: updated }, signal: controller.signal,
    }).then(result => {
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

  function selectPreset(item?: PolicyPreset) {
    setError('')
    setPresetId(item?.id ?? '')
    setModeOverride(null)
    setOld(item?.status === 'READY' ? item.previous.guideline_id ?? '' : '')
    setUpdated(item?.status === 'READY' ? item.updated.guideline_id ?? '' : '')
    if (!item && instance) savePolicy(instance, null)
  }

  async function activatePreset() {
    if (!preset || preset.status !== 'NEEDS_CONFIRMATION' || activating) return
    setActivating(true)
    setError('')
    try {
      const activated = await api<PolicyPreset>(apiPath.activatePolicyPreset(preset.id), {
        method: 'POST', body: { confirm: true },
      })
      selectPreset(activated)
      presets.refresh()
      guides.refresh()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Unable to register this policy.')
      presets.refresh()
    } finally {
      setActivating(false)
    }
  }

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (!mode || !old || !updated || old === updated || !datasetId || busy ||
        (presetId && (!comparison || !evidence))) return
    setBusy(true)
    setError('')
    try {
      if (comparison && !comparison.compatible_analysis_modes.includes(mode)) {
        throw Error(`The selected method is unavailable for this pair. Supported methods: ${comparison.compatible_analysis_modes.join(', ')}.`)
      }
      const body: AnalysisRequest = {
        dataset_id: datasetId, previous_guideline_id: old, updated_guideline_id: updated,
        mode, review_budget: { type: budgetType, value: Number(budget) },
      }
      const result = await api<{run_id: string}>(apiPath.analyses, {
        method: 'POST', body, idempotencyKey: crypto.randomUUID(),
      })
      nav(`/workspace/runs/${result.run_id}`)
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause))
    } finally {
      setBusy(false)
    }
  }

  function changeManual(role: 'previous' | 'updated', value: string) {
    setPresetId('')
    setModeOverride(null)
    if (role === 'previous') setOld(value)
    else setUpdated(value)
  }

  const readyToRun = !!mode && !!old && !!updated && old !== updated && !!datasetId &&
    (!presetId || (!!comparison && !!evidence))
  return <div className="workspace-page">
    <WorkspaceBreadcrumb label="New analysis"/>
    <PageHeading eyebrow="IMPACT ANALYSIS" title="Impact analysis" description="Choose a dataset and policy pair, then confirm how to assess the change."/>
    <div className="content-grid">
      <Panel><form className="form-grid" onSubmit={event => void submit(event)}>
        <Field label="Validated dataset"><select required value={datasetId} onChange={event => setDatasetId(event.target.value)}>
          <option value="">Choose dataset</option>{datasets.data?.items.map(item =>
            <option key={dsid(item)} value={dsid(item)}>{item.original_filename} · {item.record_count.toLocaleString()} records</option>)}
        </select></Field>
        {datasets.loading && <Loading label="Loading datasets…"/>}
        {datasets.error && <ErrorState message={datasets.error} retry={datasets.refresh}/>}
        <p className="full no-margin">{datasets.data?.items.length ? 'Need a different file? ' : 'Start with a validated dataset. '}
          <Link to="/workspace/datasets">Upload a dataset</Link></p>
        <Field label="Policy preset"><select value={presetId} disabled={activating} onChange={event =>
          selectPreset(presets.data?.items.find(item => item.id === event.target.value))}>
          <option value="">Choose a preset</option>{presets.data?.items.map(item => <option key={item.id} value={item.id}>{item.title}</option>)}
        </select></Field>
        {!preset && <p className="full no-margin">Choose a preset to load both rules, or pick registered versions in Advanced settings.</p>}
        {presets.error && <ErrorState message={presets.error} retry={presets.refresh}/>}
        {preset && <div className="policy-setup full">
          <p><strong>Previous rule</strong> {ruleLabel(preset.previous.rule)}</p>
          <p><strong>Updated rule</strong> {ruleLabel(preset.updated.rule)}</p>
          <p>Each cutoff is the score at which the rule assigns label 1.</p>
          {preset.conflicting_ids.length > 0 && <Notice tone="warning">
            A registered version uses a different rule. Existing versions are preserved. {preset.status === 'READY'
              ? 'This preset uses matching registered rules.'
              : <>Inspect the conflict in <Link to="/workspace/guidelines">Guidelines</Link> or choose another policy.</>}
          </Notice>}
          {preset.status === 'NEEDS_CONFIRMATION' && <div>
            <p>{preset.ml_setting_1_available
              ? 'Review both rules, then save these versions to use the compatible model.'
              : 'Review both rules, then save these versions to use this preset. You only need to do this once.'}</p>
            <Button type="button" variant="white" loading={activating} onClick={() => void activatePreset()}>CONFIRM AND REGISTER POLICY</Button>
          </div>}
        </div>}
        <div className="policy-setup full"><strong>Analysis method</strong><p>{mode ? methodLabel(mode) : 'Select a dataset and confirm the policy to see an available method.'}</p>
          {mode === 'EXACT' && <p>Compare both rules against the scores in your file. Review any proposed changes before exporting them.</p>}
          {(mode === 'ML_SETTING_1' || mode === 'ML_SETTING_2') && <p>Rank records for review. Scores show review priority and do not estimate a probability or verify a label change.</p>}
          {mode === 'REVIEW_ONLY' && <p>Put unresolved records in a queue for people to assess.</p>}
        </div>
        {schema.error && <ErrorState message={schema.error} retry={schema.refresh}/>}
        <details className="policy-setup full"><summary>Advanced settings</summary>
        <div className="panel-grid analysis-budget mt-16">
          <Field label="Review budget type"><select value={budgetType} onChange={event => setBudgetType(event.target.value as 'percent' | 'absolute')}>
            <option value="percent">Fraction of records</option><option value="absolute">Record count</option>
          </select></Field>
          <Field label={budgetType === 'percent' ? 'Review budget fraction' : 'Review record count'}>
            <input required type="number" min="0" max={budgetType === 'percent' ? '1' : undefined} step={budgetType === 'percent' ? '0.01' : '1'} value={budget} onChange={event => setBudget(event.target.value)}/>
          </Field>
        </div>
          <p>For example, 0.2 selects up to 20% of records for the review queue.</p>
          <Field label="Previous guideline"><select value={old} disabled={activating} onChange={event => changeManual('previous', event.target.value)}>
            <option value="">Choose version</option>{guides.data?.items.map(item => <option key={item.guideline_id} value={item.guideline_id}>{item.guideline_id} · {item.version}</option>)}
          </select></Field>
          <Field label="Updated guideline"><select value={updated} disabled={activating} onChange={event => changeManual('updated', event.target.value)}>
            <option value="">Choose version</option>{guides.data?.items.map(item => <option key={item.guideline_id} value={item.guideline_id}>{item.guideline_id} · {item.version}</option>)}
          </select></Field>
          <Field label="Analysis mode"><select value={modeOverride ?? ''} onChange={event => setModeOverride((event.target.value || null) as AnalysisMode | null)}>
            <option value="">Use recommended method</option>
            {methods.map(method => <option key={method} value={method}>{method}</option>)}
          </select></Field>
          <Link to="/workspace/guidelines">Manage custom and historical policies</Link>
        </details>
        {error && <div className="full"><Notice tone="error">{error}</Notice></div>}
        <div className="field full"><Button type="submit" loading={busy} disabled={!readyToRun || activating} icon={<Play size={16}/>}>QUEUE ANALYSIS</Button>
          {(old || updated || presetId) && <Button type="button" variant="white" disabled={activating} onClick={() => selectPreset()}>RESET POLICY</Button>}
        </div>
      </form></Panel>
      <Panel><span className="kicker">COMPARISON PREVIEW</span>
        {comparison ? <><h2>{pretty(comparison.comparison.change_type)} · {pretty(comparison.comparison.direction)}</h2><p>Scores your file needs · {comparison.required_annotation_evidence.map(field => field.replaceAll('_', ' ')).join(', ') || 'None listed'}</p>
          {comparison.warnings.map(warning => <Notice key={warning} tone="warning">{warning}</Notice>)}</>
          : <p>Choose a registered policy pair to check compatibility.</p>}
        <Notice tone="info">ML scores are uncalibrated review rankings. Automatic relabeling is disabled.</Notice>
        {comparisonError && <Notice tone="error">{comparisonError}</Notice>}
      </Panel>
    </div>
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
    <WorkspaceBreadcrumb label="Analysis history"/>
    <PageHeading eyebrow="PAST ANALYSES" title="Analysis history"
      description="Find a run by dataset, date and method. Open it to see results, review decisions or downloads."
      actions={<Link className="button primary" to="/workspace/analysis">New analysis <ArrowRight size={16} aria-hidden="true"/></Link>}/>
    {error && <Notice tone="error">{error}</Notice>}
    {runs.loading ? <Loading label="Loading runs…"/> : runs.error ? <ErrorState title="Could not load run history" message={runs.error} retry={runs.refresh}/>
      : runs.data?.items.length ? <Panel>
        <ul className="review-list">
          {runs.data.items.map(run => {
            const filename = datasets.data?.items.find(item => dsid(item) === run.dataset_id)?.original_filename
            const date = new Date(run.created_at).toLocaleString()
            return <li key={run.id}>
              <div className="review-item-heading">
                <Link className="run-link" to={'/workspace/runs/' + encodeURIComponent(run.id)}><strong>{filename ?? 'Analysis run'}</strong><span className="sr-only"> from {date}</span></Link>
                <StatusLabel tone={stateTone(run.status)}>{pretty(run.status)}</StatusLabel>
              </div>
              <p>{methodLabel(run.mode)} · <time dateTime={run.created_at}>{date}</time></p>
              <details className="policy-setup"><summary>Run details</summary><p>Run ID · <code>{run.id}</code></p><p>Dataset ID · <code>{run.dataset_id}</code></p></details>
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

export function ResultsPage(){const {id=''}=useParams();const [filter,setFilter]=useState(''),[page,setPage]=useState(1),[selected,setSelected]=useState<ImpactResult|null>(null),[run,setRun]=useState<Run|null>(null),[runError,setRunError]=useState('');const current = run?.run_id === id ? run : null
const navigate = useNavigate()
const [actionBusy, setActionBusy] = useState(false)
const [actionError, setActionError] = useState('')
async function changeRun(action: 'cancel' | 'retry') {
  setActionBusy(true)
  setActionError('')
  try {
    const updated = await api<{run_id: string}>(apiPath[action](id), { method: 'POST' })
    if (action === 'retry') navigate('/workspace/runs/' + encodeURIComponent(updated.run_id))
    else setRun(await api<Run>(apiPath.analysis(id)))
  } catch (cause) {
    setActionError(cause instanceof Error ? cause.message : 'Could not update this run.')
  } finally { setActionBusy(false) }
}
const completed = current?.status === 'COMPLETED'
const summary=usePage<RunSummary>(completed ? apiPath.summary(id) : null)
const url=runPageUrl(id,page,20,filter?'&impact_status='+encodeURIComponent(filter):'')
const results=usePage<Page<ImpactResult>>(completed ? url : null)
const dataset = usePage<DatasetDetail>(current?.dataset_id ? apiPath.dataset(current.dataset_id) : null)
const filename = dataset.data && dsid(dataset.data) === current?.dataset_id ? dataset.data.original_filename : null
useEffect(()=>{let active=true,timer=0;let ctrl:AbortController|undefined;setRun(null);setRunError('');const poll=async()=>{ctrl=new AbortController();try{const value=await api<Run>(apiPath.analysis(id),{signal:ctrl.signal});if(!active)return;setRun(value);setRunError('');if(!['COMPLETED','FAILED','INTERRUPTED','CANCELLED'].includes(value.status))timer=window.setTimeout(()=>void poll(),1500)}catch(e){if(active&&!ctrl.signal.aborted){setRunError(e instanceof Error?e.message:String(e));timer=window.setTimeout(()=>void poll(),4000)}}};void poll();return()=>{active=false;window.clearTimeout(timer);ctrl?.abort()}},[id])
return <div className="workspace-page"><WorkspaceBreadcrumb label="Run details"/><PageHeading eyebrow="RUN INSPECTOR" title={filename ?? 'Analysis run'} description="Follow progress here or return to this run from History. Open the evidence to see how a result was reached." actions={<Link className="button white" to="/workspace/runs">Run history</Link>}/>{runError&&<Notice tone="warning">Could not check run status. TruthLENS will try again. If this continues, check that the local API is running. <Link to="/docs#local-startup">Local setup help</Link><details><summary>Connection details</summary><p>{runError}</p></details></Notice>}{!current && !runError && <Loading label="Loading run status…"/>}{current&&<Panel><div className="panel-head"><div><span className="kicker">CURRENT STATE</span><span className="sr-only" role="status">Analysis status: {pretty(current.status)}</span><h2><StatusLabel tone={stateTone(current.status)}>{pretty(current.status)}</StatusLabel></h2><p>{current.progress?.stage??current.status} · {current.progress?.processed_records??'—'} of {current.progress?.total_records??'—'} records</p></div><div>{typeof current.progress?.percent==='number'&&<strong className="metric-value">{current.status === 'COMPLETED' ? 100 : Math.floor(current.progress.percent)}%</strong>}</div></div>{current.error_summary&&<Notice tone="error">{current.error_summary.error_code}: {current.error_summary.message}</Notice>}{actionError && <Notice tone="error">{actionError}</Notice>}{current.can_cancel && <Button variant="white" loading={actionBusy} onClick={() => void changeRun('cancel')}>Cancel analysis</Button>}{current.can_retry && <Button loading={actionBusy} onClick={() => void changeRun('retry')}>Retry analysis</Button>}<details className="policy-setup mt-16"><summary>Run details</summary><p>Run ID · <code>{id}</code></p><p>Policy versions · <code>{current.previous_guideline_id}</code> → <code>{current.updated_guideline_id}</code></p></details></Panel>}{current?.status==='COMPLETED'&&<>
    <div className="quick-links">
      <Link className="button secondary" to={runDestination('review', id)}>Review this run</Link>
      <Link className="button white" to={runDestination('exports', id)}>Download outputs</Link>
    </div>
    <Notice>Exact results show what the old and new rules give for recorded scores. ML rankings only help order the review queue. Approved decisions are saved separately from the dataset.</Notice>
    {summary.error&&<Notice tone="warning">Summary unavailable: {summary.error}</Notice>}{summary.data&&<div className="stats-grid">{[['Submitted',summary.data.total_submitted_records],['Verified affected',summary.data.verified_affected_records],['Verified unaffected',summary.data.verified_unaffected_records],['ML ranked',summary.data.ml_ranked_records],['Review workload',summary.data.actual_review_workload]].map(([label,value])=><Panel key={label}><span className="kicker">{label}</span><div className="metric-value">{Number(value).toLocaleString()}</div></Panel>)}</div>}<Panel><div className="panel-head"><div><h2>Record results</h2><p>Choose a result type or open a record to see the evidence.</p></div><Field label="Result type"><select value={filter} onChange={e=>{setFilter(e.target.value);setPage(1)}}><option value="">All results</option>{Object.entries(resultLabels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></Field></div>{results.loading?<Loading/>:results.error?<ErrorState title="Could not load records" message={results.error} retry={results.refresh}/>:!results.data?.items.length?<EmptyState title="No matching records" message="Choose another result type to see more records."/>:<><div className="table-wrap impact-table-wrap" tabIndex={0} role="region" aria-label="Analysis record results"><table className="data-table impact-table"><thead><tr><th>Record ID</th><th>Result</th><th>Method</th><th>Transition</th><th>Review queue</th><th>Evidence</th></tr></thead><tbody>{results.data?.items.map(r=><tr key={r.record_id}><td className="mono record-id">{r.record_id}</td><td><StatusLabel tone={r.impact_status==='VERIFIED_AFFECTED'?'affected':r.impact_status.startsWith('ML_')?'ml':'neutral'}>{resultLabels[r.impact_status]}</StatusLabel></td><td>{r.effective_method === 'EXACT_RULES' ? 'Exact rules' : r.effective_method === 'ML_RANKING' ? 'ML ranking' : 'Insufficient evidence'}</td><td>{transitionLabel(r.verified_transition)}</td><td>{reviewQueueLabels[r.review_status]}</td><td><Button variant="white" size="small" onClick={()=>setSelected(r)}>INSPECT</Button></td></tr>)}</tbody></table></div><div className="pagination"><span>{results.data.total} matching {results.data.total === 1 ? 'record' : 'records'} · Page {page}</span><Button variant="white" size="small" disabled={page<=1} onClick={()=>setPage(page-1)}>PREVIOUS</Button><Button variant="white" size="small" disabled={!results.data||page*20>=results.data.total} onClick={()=>setPage(page+1)}>NEXT</Button></div><ResultPageJump key={page} page={page} total={results.data.total} select={setPage}/></>}</Panel></>}{selected&&<EvidenceDialog title={<>Evidence · <span className="mono">{selected.record_id}</span></>} onClose={()=>setSelected(null)}><p><strong>Impact:</strong> {resultLabels[selected.impact_status]} · <strong>Method:</strong> {selected.effective_method}</p><p><strong>Proposed updated label:</strong> {selected.proposed_updated_label??'None'}</p>{selected.model_id&&<p><strong>Model:</strong> <span className="mono">{selected.model_id}</span> · uncalibrated ranking score {selected.ranking_score??'—'}</p>}<p><strong>Verified transition:</strong> {transitionLabel(selected.verified_transition)}</p><ExactEvidence result={selected}/><details><summary>Technical evidence</summary><pre>{JSON.stringify({ verified_transition: selected.verified_transition, evidence: selected.evidence_summary },null,2)}</pre></details>{selected.effective_method === 'ML_RANKING' && <p>Use the ranking to decide which records to review first. It gives neither a probability nor proof of a label error.</p>}</EvidenceDialog>}{current?.status==='FAILED'&&<Link className="button secondary" to="/workspace/runs">REVIEW RUN HISTORY</Link>}</div>}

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
        {runId && !completed.some(run => run.id === runId) && <option value={runId}>Linked run · {runId.slice(0, 12)}</option>}
        {completed.map(run => <option key={run.id} value={run.id}>
          {new Date(run.created_at).toLocaleString()} · {methodLabel(run.mode)} · {run.id.slice(0, 8)}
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
    <WorkspaceBreadcrumb label="Human review"/>
    <PageHeading eyebrow="OPERATOR WORKFLOW" title="Human review"
      description="Check the evidence and save a decision. Approved labels are available as a separate download."
      actions={runId && <Link className="button white" to={runDestination('exports', runId)}>Open downloads</Link>}/>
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
  const [selected, setSelected] = useState<ImpactResult | null>(null)
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')
  const [saved, setSaved] = useState<Record<string, ReviewDecisionValue>>({})
  const proposals = usePage<Page<ImpactResult>>(runPageUrl(runId, proposalPage, reviewPageSize, '&impact_status=VERIFIED_AFFECTED'))
  const queue = usePage<Page<ReviewItem>>(apiPath.reviewQueue(runId) + '?page=' + queuePage + '&page_size=' + reviewPageSize)

  async function decide(item: ReviewItem | ImpactResult, decision: ReviewDecisionValue, label?: 0 | 1) {
    if (busy) return
    setBusy(item.record_id)
    setError('')
    setNotice('')
    try {
      const history = await api<{items: ReviewDecision[]}>(apiPath.reviews(runId) + '?record_id=' + encodeURIComponent(item.record_id))
      const latest = history.items.at(-1)
      const body: ReviewDecisionRequest = {
        record_id: item.record_id, decision, ...(label === undefined ? {} : {updated_label: label}),
        expected_version: latest?.version ?? null, note: 'Reviewed in TruthLENS local workspace',
      }
      const result = await api<ReviewWriteResponse>(apiPath.reviews(runId), {
        method: 'POST', body, idempotencyKey: crypto.randomUUID(),
      })
      setSaved(previous => ({ ...previous, [item.record_id]: result.decision }))
      setNotice('Decision saved for ' + item.record_id + '.')
      queue.refresh()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause))
    } finally {
      setBusy('')
    }
  }

  return <>
    {error && <Notice tone="error">{error}</Notice>}
    {notice && <Notice tone="success">{notice} <Link to={runDestination('exports', runId)}>Open downloads</Link></Notice>}
    <Panel>
      <div className="panel-head"><div><h2>Verified exact proposals</h2><p>Check the rule evidence before approving a label change.</p></div></div>
      {proposals.loading ? <Loading/> : proposals.error ? <ErrorState message={proposals.error} retry={proposals.refresh}/>
        : proposals.data?.items.length ? <ul className="review-list">
          {proposals.data.items.map(item => <li key={item.record_id}>
            <div className="review-item-heading"><strong className="record-id">{item.record_id}</strong>
              <Button variant="white" size="small" onClick={() => setSelected(item)}>Inspect evidence</Button></div>
            <p>Label {item.computed_previous_label ?? item.previous_label ?? '—'} → {item.proposed_updated_label ?? '—'} · {transitionLabel(item.verified_transition)}</p>
            {saved[item.record_id] && <p className="text-muted">Saved decision · {pretty(saved[item.record_id])}</p>}
            <div className="review-actions">
              <Button variant="coral" size="small" disabled={!!busy} loading={busy === item.record_id} onClick={() => void decide(item, 'APPROVE_PROPOSAL')}>Approve proposal</Button>
              <Button variant="white" size="small" disabled={!!busy} onClick={() => void decide(item, 'REJECT_PROPOSAL')}>Reject proposal</Button>
            </div>
            <details className="policy-setup"><summary>Assign a label manually</summary>
              <div className="review-actions">
                <Button variant="white" size="small" disabled={!!busy} onClick={() => void decide(item, 'ASSIGN_UPDATED_LABEL', 0)}>Assign label 0</Button>
                <Button variant="white" size="small" disabled={!!busy} onClick={() => void decide(item, 'ASSIGN_UPDATED_LABEL', 1)}>Assign label 1</Button>
              </div>
            </details>
          </li>)}
        </ul> : <p className="text-muted">This run has no verified label changes to approve.</p>}
      <ReviewPagination page={proposalPage} total={proposals.data?.total ?? 0} onPage={setProposalPage}/>
    </Panel>
    <Panel>
      <div className="panel-head"><div><h2>Selected records for review</h2><p>Records selected for human attention. ML rankings indicate review priority only.</p></div></div>
      {queue.loading ? <Loading/> : queue.error ? <ErrorState message={queue.error} retry={queue.refresh}/>
        : queue.data?.items.length ? <ul className="review-list">
          {queue.data.items.map(item => <li key={item.record_id}>
            <strong className="record-id">{item.record_id}</strong>
            <p>{item.review_priority === 'MODEL_RANKED' ? 'Ranked by model' : 'Needs human review'} · {pretty(item.decision_status)}</p>
            {!!item.reason_codes.length && <details className="policy-setup"><summary>Why this record is here</summary><p>{item.reason_codes.map(pretty).join(', ')}</p></details>}
            <div className="review-actions">
              <Button variant="white" size="small" disabled={!!busy} loading={busy === item.record_id} onClick={() => void decide(item, 'DEFER')}>Defer</Button>
              <Button variant="white" size="small" disabled={!!busy} onClick={() => void decide(item, 'NEEDS_CONTEXT')}>Needs context</Button>
            </div>
          </li>)}
        </ul> : <p className="text-muted">There are no other records in this review queue.</p>}
      <ReviewPagination page={queuePage} total={queue.data?.total ?? 0} onPage={setQueuePage}/>
    </Panel>
    {selected && <ReviewEvidence result={selected} runId={runId} onClose={() => setSelected(null)}/>}
  </>
}

function ReviewEvidence({ result, runId, onClose }: { result: ImpactResult; runId: string; onClose: () => void }) {
  const history = usePage<{items: ReviewDecision[]}>(apiPath.reviews(runId) + '?record_id=' + encodeURIComponent(result.record_id))
  const latest = history.data?.items.at(-1)
  return <EvidenceDialog title={<>Evidence · <span className="mono">{result.record_id}</span></>} onClose={onClose}>
    <p>Previous label {result.computed_previous_label ?? result.previous_label ?? '—'} · Proposed label {result.proposed_updated_label ?? '—'}</p>
    <ExactEvidence result={result}/>
    {history.loading ? <Loading label="Loading the saved decision…"/> : history.error
      ? <ErrorState message={history.error} retry={history.refresh}/>
      : <p><strong>Latest decision</strong> {latest ? pretty(latest.decision) : 'No decision saved'}</p>}
    <details className="policy-setup"><summary>Technical evidence</summary>
      <pre>{JSON.stringify(result.evidence_summary, null, 2)}</pre>
    </details>
  </EvidenceDialog>
}

export function ExportsPage() {
  const [search, setSearch] = useSearchParams()
  const runId = search.get('run') ?? ''
  const [busy, setBusy] = useState<ExportType | null>(null)
  return <div className="workspace-page">
    <WorkspaceBreadcrumb label="Exports"/>
    <PageHeading eyebrow="AUDIT OUTPUTS" title="Run downloads"
      description="Download approved label changes or supporting evidence."
      actions={runId && <Link className="button white" to={runDestination('review', runId)}>Open review</Link>}/>
    <CompletedRunPicker runId={runId} disabled={!!busy} onChange={id => setSearch(id ? {run: id} : {})}/>
    {runId ? <RunDownloads key={runId} runId={runId} busy={busy} setBusy={setBusy}/>
      : <EmptyState title="Choose a run to download" message="Select a completed run above or open one from Analysis history."/>}
  </div>
}

const approvedPatch: ExportType = 'approved_migration_patch.csv'

function RunDownloads({ runId, busy, setBusy }: {
  runId: string; busy: ExportType | null; setBusy: (type: ExportType | null) => void
}) {
  const types = usePage<{items: ExportType[]}>(apiPath.exportList(runId))
  const [error, setError] = useState('')
  async function get(type: ExportType) {
    if (busy) return
    setBusy(type)
    setError('')
    try {
      await download(apiPath.exportFile(runId, type), 'truthlens-' + runId.slice(0, 8) + '-' + type)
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
          <ul className="review-list">{other.map(type => <li className="review-item-heading" key={type}>
            <strong className="record-id">{type}</strong>
            <Button variant="white" size="small" disabled={!!busy} loading={busy === type} onClick={() => void get(type)}>Download {type}</Button>
          </li>)}</ul>
        </details>}
      </> : <EmptyState title="No downloads available" message="The server returned no files for this run."/>}
  </div>
}
