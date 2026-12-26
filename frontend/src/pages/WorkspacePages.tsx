import { useContext, useEffect, useId, useRef, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router'
import { ArrowRight, GitCompareArrows, Plus, RefreshCw, Trash2, Upload } from 'lucide-react'
import { Button, DeleteDialog, EmptyState, ErrorState, Loading, Notice, PageHeading, Panel, StatusLabel } from '../components/ui'
import { WorkspaceBreadcrumb } from '../components/navigation/Navigation'
import { runDestination } from './runLabels'
import { useApiData } from '../hooks/useApiData'
import { api, apiPath, uploadDataset } from '../services/api/client'
import { WorkspaceRoleContext } from '../services/api/workspaceAuth'
import type { AnalysisListItem, AnnotationField, Capabilities, Dataset, DatasetDetail, DatasetSchema, DatasetUploadResponse, Guideline, GuidelineComparison, GuidelineMeta, Page, RuleOperator, RuleType } from '../types/api'

const pageSize = 20
const datasetIdOf = (dataset: Dataset) => dataset.dataset_id ?? dataset.id ?? ''

function RunState({ run }: { run: Pick<AnalysisListItem, 'status'> }) {
  const tone = run.status === 'COMPLETED' ? 'good' : run.status === 'FAILED' || run.status === 'INTERRUPTED' ? 'bad' : run.status === 'RUNNING' ? 'review' : 'neutral'
  return <StatusLabel tone={tone}>{run.status.replaceAll('_', ' ')}</StatusLabel>
}

function DateValue({ value }: { value?: string | null }) {
  return value ? <time dateTime={value}>{new Date(value).toLocaleString()}</time> : <span className="text-muted">—</span>
}

export function WorkspaceOverviewPage() {
  const datasets = useApiData<Page<Dataset>>(signal => api(apiPath.datasets + '?page=1&page_size=20', { signal }), [])
  const runs = useApiData<Page<AnalysisListItem>>(signal => api(apiPath.analyses + '?page=1&page_size=20', { signal }), [])
  const recent = runs.data?.items ?? []
  const latestCompleted = recent.find(run => run.status === 'COMPLETED')
  const name = (run: AnalysisListItem) => run.dataset_name ??
    datasets.data?.items.find(item => datasetIdOf(item) === run.dataset_id)?.original_filename ?? 'Analysis run'
  return <div className="workspace-page">
    <PageHeading title="Overview" description="Compare labeling rules and review the changes they suggest."/>
    {datasets.loading ? <Loading label="Loading workspace…"/> : datasets.error ? <ErrorState message={datasets.error} retry={datasets.refresh}/>
      : <Panel className="welcome-panel">
        <h2>{datasets.data?.total ? 'Ready to compare policies' : 'Start with a dataset'}</h2>
        <p>{datasets.data?.total ? 'Choose a dataset and the policy change you want to check.' : 'Upload a CSV or JSONL file with a unique ID for each record.'}</p>
        {datasets.data?.total ? <Link className="button primary" to="/workspace/analysis">Start analysis <ArrowRight size={16}/></Link>
          : <Link className="button primary" to="/workspace/datasets">Upload a dataset <ArrowRight size={16}/></Link>}
      </Panel>}
    <Panel>
      <div className="panel-head"><h2>Recent analyses</h2><Link to="/workspace/runs">View history</Link></div>
      {runs.loading ? <Loading label="Loading analyses…"/> : runs.error ? <ErrorState message={runs.error} retry={runs.refresh}/>
        : recent.length ? <ul className="simple-list">{recent.slice(0, 5).map(run => <li key={run.id} className="list-row">
          <Link to={'/workspace/runs/' + encodeURIComponent(run.id)}><strong>{name(run)}</strong> · <DateValue value={run.created_at}/></Link>
          <RunState run={run}/>
        </li>)}</ul> : <EmptyState title="No analyses yet" message="Your analyses will appear here."/>}
      {latestCompleted && <Link className="button white small" to={runDestination('review', latestCompleted.id)}>Review the latest completed run</Link>}
    </Panel>
  </div>
}

function Metric({ label, value, note, tone = '' }: { label: string; value: number | string; note: string; tone?: string }) {
  return <article className={`metric-card ${tone}`}><span className="metric-label">{label}</span><strong className="metric-value">{value}</strong><span className="metric-note">{note}</span></article>
}

export function DatasetsPage() {
  const [page, setPage] = useState(1)
  const [query, setQuery] = useState('')
  const [validation, setValidation] = useState('')
  const [toDelete, setToDelete] = useState<Dataset | null>(null)
  const role = useContext(WorkspaceRoleContext)
  const canManage = role === 'admin' || role === 'maintainer'
  const [file, setFile] = useState<File | null>(null)
  const [recordColumn, setRecordColumn] = useState('record_id')
  const [textColumn, setTextColumn] = useState('text')
  const [busy, setBusy] = useState(false)
  const [transfer, setTransfer] = useState(0)
  const uploadController = useRef<AbortController | null>(null)
  useEffect(() => () => uploadController.current?.abort(), [])
  const [notice, setNotice] = useState<{ tone: 'info'|'success'|'error'; text: string } | null>(null)
  const inputRef = useRef<HTMLInputElement>(null)
  const capability = useApiData<Capabilities>((signal) => api(apiPath.capabilities, { signal }), [])
  const datasets = useApiData<Page<Dataset>>((signal) => api(`${apiPath.datasets}?page=${page}&page_size=${pageSize}&q=${encodeURIComponent(query)}&validation=${validation}`, { signal }), [page, query, validation])
  const navigate = useNavigate()
  const limits = capability.loading || capability.error ? undefined : capability.data?.upload_limits
  const upload = async (selected = file) => {
    if (!limits) return
    if (!selected) { setNotice({ tone: 'error', text: 'Choose a CSV or JSONL file first.' }); return }
    const extension = selected.name.split('.').pop()?.toLowerCase()
    if (!['csv','jsonl'].includes(extension ?? '')) { setNotice({ tone: 'error', text: 'Only CSV and JSONL files are accepted.' }); return }
    if (selected.size > limits.max_upload_bytes) { setNotice({ tone: 'error', text: `The file exceeds the current backend limit of ${formatBytes(limits.max_upload_bytes)}.` }); return }
    const mapping: Record<string,string> = {}
    if (recordColumn.trim() && recordColumn !== 'record_id') mapping.record_id = recordColumn.trim()
    if (textColumn.trim() && textColumn !== 'text') mapping.text = textColumn.trim()
    const body = new FormData()
    body.append('file', selected)
    if (Object.keys(mapping).length) body.append('field_mapping', JSON.stringify(mapping))
    if (uploadController.current) return
    const controller = new AbortController()
    uploadController.current = controller
    setBusy(true); setTransfer(0); setNotice(null)
    try {
      const created = await uploadDataset<DatasetUploadResponse>(body, setTransfer, controller.signal)
      setNotice({ tone: 'success', text: `Validated ${created.record_count.toLocaleString()} records. Checksum ${created.sha256.slice(0,16)}…` })
      setFile(null); if (inputRef.current) inputRef.current.value = ''
      datasets.refresh()
      navigate(`/workspace/datasets/${created.dataset_id}`)
    } catch (error) {
      setNotice(error instanceof DOMException && error.name === 'AbortError'
        ? { tone: 'info', text: 'Upload cancelled. Select Upload dataset to try again.' }
        : { tone: 'error', text: error instanceof Error ? error.message : 'Upload failed. Select Upload dataset to retry.' })
    }
    finally { uploadController.current = null; setBusy(false) }
  }
  const remove = async (dataset: Dataset) => {
    const reply = await api<{cleanup_pending?: boolean} | undefined>(apiPath.dataset(datasetIdOf(dataset)), { method: 'DELETE' })
    setToDelete(null)
    setNotice({ tone: 'success', text: reply?.cleanup_pending ? 'Dataset removed. File cleanup is pending.' : 'Dataset deleted.' })
    if (page > 1 && datasets.data?.items.length === 1) setPage(page - 1)
    else datasets.refresh()
  }
  return <div className="workspace-page"><PageHeading title="Dataset library"/>
    {notice && <Notice tone={notice.tone}><p>{notice.text}</p></Notice>}
    {canManage && <Panel><div className="panel-head"><div><h2>Upload dataset</h2>
      {limits ? <p>Backend limit: {formatBytes(limits.max_upload_bytes)} · {limits.max_records.toLocaleString()} rows · text up to {limits.max_text_characters.toLocaleString()} characters.</p>
        : capability.loading ? <p role="status">Checking backend upload limits…</p>
          : <ErrorState title="Upload limits unavailable" message={capability.error ?? 'The backend did not provide upload limits.'} retry={capability.refresh}/>}
      </div></div>
      <div className="upload-zone" onDragOver={(event) => { event.preventDefault(); event.currentTarget.classList.add('dragging') }} onDragLeave={(event) => event.currentTarget.classList.remove('dragging')} onDrop={(event) => { event.preventDefault(); event.currentTarget.classList.remove('dragging'); const dropped = event.dataTransfer.files[0]; if (dropped) setFile(dropped) }}>
        <div><Upload size={28} aria-hidden="true"/><h3>{file ? file.name : 'Drop a dataset here'}</h3><p className="text-muted">CSV or JSONL files only.</p><input ref={inputRef} type="file" accept=".csv,.jsonl,text/csv,application/json" aria-label="Choose CSV or JSONL dataset" onChange={(event) => setFile(event.target.files?.[0] ?? null)}/>{file && <p className="mono">{formatBytes(file.size)} · {file.name.split('.').pop()?.toUpperCase()}</p>}<Button onClick={() => void upload()} loading={busy} disabled={!file || !limits}>Upload dataset</Button></div>
      </div>
      {busy && <div className="mt-16">
        <p role="status">{transfer < 100 ? 'Uploading file · ' + transfer + '%' : 'Upload received. Checking dataset…'}</p>
        {transfer < 100 && <><progress aria-label="Upload progress" value={transfer} max={100}/>
          <Button variant="white" size="small" onClick={() => uploadController.current?.abort()}>Cancel upload</Button></>}
      </div>}
      <details className="policy-setup mt-16"><summary>Custom column names</summary><div className="form-grid mt-16"><div className="field"><label htmlFor="record-column">Record ID source column</label><input id="record-column" value={recordColumn} onChange={(event) => setRecordColumn(event.target.value)} maxLength={128}/><small>Enter the exact column name, including capitalization. Each row needs a unique ID.</small></div><div className="field"><label htmlFor="text-column">Text source column</label><input id="text-column" value={textColumn} onChange={(event) => setTextColumn(event.target.value)} maxLength={128}/><small>Leave these fields as they are if your file uses record_id and text.</small></div></div></details>
    </Panel>}
    <Panel><div className="panel-head"><h2>Uploaded datasets</h2><Button variant="white" size="small" onClick={datasets.refresh} icon={<RefreshCw size={15}/>}>Refresh</Button></div>
      <div className="table-filters">
        <label className="field">Search datasets<input type="search" value={query} maxLength={255} onChange={event => {setQuery(event.target.value); setPage(1)}}/></label>
        <label className="field">Validation<select value={validation} onChange={event => {setValidation(event.target.value); setPage(1)}}><option value="">All statuses</option><option value="valid">Ready</option><option value="other">Needs attention</option></select></label>
      </div>
      {datasets.loading ? <Loading label="Loading datasets…"/> : datasets.error ? <ErrorState message={datasets.error} retry={datasets.refresh}/>
        : datasets.data?.items.length ? <div className="table-wrap" tabIndex={0} role="region" aria-label="Uploaded datasets"><table className="data-table compact-table">
          <thead><tr><th scope="col">Dataset</th><th scope="col">Size</th><th scope="col">Records</th><th scope="col">Validation</th><th scope="col">Actions</th></tr></thead>
          <tbody>{datasets.data.items.map(dataset => <DatasetRow key={datasetIdOf(dataset)} dataset={dataset} canManage={canManage} onDelete={() => setToDelete(dataset)}/>)}</tbody>
        </table></div> : <EmptyState title={query || validation ? 'No matching datasets' : 'No datasets yet'} message={query || validation ? 'Change the search or filter.' : 'Upload a file to start.'}/>}
      {!datasets.loading && datasets.data && datasets.data.total > pageSize && <Pagination page={page} pageSize={pageSize} total={datasets.data.total} onPage={setPage}/>}
    </Panel>
    {toDelete && <DeleteDialog title={`Delete ${toDelete.original_filename}?`} description="This removes the uploaded copy from DataPrecept. A dataset linked to an analysis is kept. Your original file stays in place." confirm={() => remove(toDelete)} onClose={() => setToDelete(null)}/>}
  </div>
}

function DatasetRow({ dataset, canManage, onDelete }: { dataset: Dataset; canManage: boolean; onDelete: () => void }) {
  const id = datasetIdOf(dataset)
  const valid = dataset.validation_status === 'VALID'
  return <tr><td><Link to={`/workspace/datasets/${id}`}>{dataset.original_filename}</Link></td><td>{formatBytes(dataset.size_bytes)}</td><td>{dataset.record_count.toLocaleString()}</td>
    <td><StatusLabel tone={valid ? 'good' : 'review'}>{valid ? 'Ready' : 'Needs attention'}</StatusLabel></td>
    <td><div className="row-actions">{canManage && valid && <Link className="button white small" to={`/workspace/analysis?datasetId=${encodeURIComponent(id)}`}>Start analysis</Link>}
      {canManage && <Button variant="white" size="small" aria-label={`Delete ${dataset.original_filename}`} icon={<Trash2 size={15}/>} onClick={onDelete}>Delete</Button>}</div></td></tr>
}

export function DatasetDetailsPage() {
  const { id = '' } = useParams()
  const [includeText, setIncludeText] = useState(false)
  const dataset = useApiData<DatasetDetail>((signal) => api(apiPath.dataset(id), { signal }), [id])
  const schema = useApiData<DatasetSchema>((signal) => api(apiPath.datasetSchema(id), { signal }), [id])
  const preview = useApiData<{ items: Record<string, unknown>[]; warning?: string | null }>((signal) => api(apiPath.datasetPreview(id, 10, includeText), { signal }), [id, includeText])
  if (dataset.loading) return <div className="workspace-page"><WorkspaceBreadcrumb label="Dataset details"/><Loading/></div>
  if (dataset.error || !dataset.data) return <div className="workspace-page"><WorkspaceBreadcrumb label="Dataset details"/><ErrorState message={dataset.error ?? 'Dataset was not found.'} retry={dataset.refresh}/></div>
  const item = dataset.data
  const schemaObject = schema.data
  const sourceFields = schemaObject ? [...new Set([...schemaObject.columns, ...Object.keys(schemaObject.missing_counts)])] : []
  const typeNames: Record<string, string> = {str: 'Text', int: 'Whole number', float: 'Number', bool: 'Boolean'}
  return <div className="workspace-page"><WorkspaceBreadcrumb label="Dataset details"/><PageHeading eyebrow="DATASET INSPECTION" title={item.original_filename} description="Check the available scores before starting an analysis. Source text stays hidden until you choose to show it." actions={<Link className="button primary" to={`/workspace/analysis?datasetId=${encodeURIComponent(id)}`}>Start analysis <ArrowRight size={16}/></Link>}/>
    <div className="metric-grid"><Metric label="Record count" value={item.record_count.toLocaleString()} note="Validated rows"/><Metric label="Source size" value={formatBytes(item.size_bytes)} note="Original uploaded bytes"/><Metric label="Validation" value={item.validation_status} note="Backend result" tone="highlight"/><Metric label="Available scores" value={item.available_evidence?.length ?? 0} note={item.available_evidence?.join(', ') || 'None reported'} tone="coral"/></div>
    <Panel><div className="panel-head"><div><h2>Dataset preview</h2><p>At most 10 rows are shown here. Check that the rows and scores match your file.</p></div><label className="toggle-label"><input type="checkbox" checked={includeText} onChange={(event) => setIncludeText(event.target.checked)}/> Show source text</label></div>{includeText && <Notice tone="warning"><p>Source text may contain offensive or sensitive material.</p></Notice>}{preview.loading ? <Loading/> : preview.error ? <ErrorState message={preview.error} retry={preview.refresh}/> : preview.data?.items.length ? <div className="table-wrap mt-16" tabIndex={0} role="region" aria-label="Dataset preview"><table className="data-table"><thead><tr><th>Record ID</th><th>Previous label</th><th>Scores</th>{includeText && <th>Source text</th>}</tr></thead><tbody>{preview.data.items.map((record, index) => <tr key={String(record.record_id ?? index)}><td className="record-id">{String(record.record_id ?? 'NOT_AVAILABLE')}</td><td>{String(record.previous_label ?? '—')}</td><td className="mono">{formatValue(record.scores ?? Object.fromEntries(Object.entries(record).filter(([k]) => ['toxicity','severe_toxicity','obscene','threat','insult','identity_attack','sexual_explicit'].includes(k))))}</td>{includeText && <td className="source-text">{String(record.text ?? '')}</td>}</tr>)}</tbody></table></div> : <EmptyState title="Preview unavailable" message="No preview records were returned by the backend."/>}</Panel>
    <details className="panel policy-setup mt-16">
      <summary>Fields and missing values</summary>
      <p>Check whether the file supplies the scores your policy uses.</p>
      {schema.loading ? <Loading label="Checking fields…"/> : schema.error ? <ErrorState title="Could not check fields" message={schema.error} retry={schema.refresh}/> :
        <><p>Score fields found · {schemaObject?.available_evidence.map(field => field.replaceAll('_', ' ')).join(', ') || 'None'}. {schemaObject?.text_available ? 'Text found.' : 'No text found.'}</p>
          <div className="table-wrap" tabIndex={0} role="region" aria-label="Dataset fields and missing values">
            <table className="data-table"><thead><tr><th scope="col">Field</th><th scope="col">Type found</th><th scope="col">Rows without a value</th></tr></thead>
              <tbody>{sourceFields.map(field => <tr key={field}><td><code>{field}</code></td><td>{schemaObject?.observed_types[field]?.map(type => typeNames[type] ?? type).join(', ') || '—'}</td><td>{schemaObject?.missing_counts[field] ?? '—'}</td></tr>)}</tbody>
            </table>
          </div></>}
    </details>
    <details className="panel mt-16"><summary>Technical source details</summary><div className="panel-head mt-16"><div><h2>Source metadata</h2><p>Checksum and registry metadata returned by the backend.</p></div></div><div className="evidence-grid"><EvidencePair label="Dataset identifier" value={id}/><EvidencePair label="Creation time" value={item.created_at}/><EvidencePair label="SHA-256" value={item.sha256}/><EvidencePair label="Available fields" value={item.available_fields?.join(', ') || 'NOT_AVAILABLE'}/></div>{item.warnings?.length ? <div className="stack mt-16">{item.warnings.map((warning) => <Notice tone="warning" key={warning}><p>{warning}</p></Notice>)}</div> : null}</details>
  </div>
}

function EvidencePair({ label, value }: { label: string; value: string }) { return <div className="evidence-item"><strong>{label}</strong><code>{value}</code></div> }
function formatValue(value: unknown): string { return typeof value === 'string' ? value : JSON.stringify(value) }
function formatBytes(value: number): string {
  if (value < 1024) return `${value} B`
  if (value < 1024 ** 2) return `${(value / 1024).toFixed(1)} KiB`
  if (value < 1024 ** 3) return `${(value / 1024 ** 2).toFixed(2)} MiB`
  return `${Number((value / 1024 ** 3).toFixed(2))} GiB`
}
function Pagination({ page, pageSize, total, onPage }: { page:number; pageSize:number; total:number; onPage:(page:number)=>void }) { return <div className="pagination"><span>Page {page} · {total.toLocaleString()} total</span><div><Button variant="white" size="small" disabled={page<=1} onClick={()=>onPage(page-1)}>PREVIOUS</Button><Button variant="white" size="small" disabled={page*pageSize>=total} onClick={()=>onPage(page+1)}>NEXT</Button></div></div> }

export function GuidelinesPage() {
  const list = useApiData<{ items: GuidelineMeta[] }>((signal) => api(apiPath.guidelines, { signal }), [])
  const caps = useApiData<Capabilities>((signal) => api(apiPath.capabilities, { signal }), [])
  const [selectedOld, setSelectedOld] = useState('')
  const [selectedNew, setSelectedNew] = useState('')
  const [compared, setCompared] = useState<{ previous: string; updated: string; result: GuidelineComparison } | null>(null)
  const comparison = compared && compared.previous === selectedOld && compared.updated === selectedNew
    ? compared.result : null
  const [compareBusy, setCompareBusy] = useState(false)
  const [compareError, setCompareError] = useState<string | null>(null)
  const [notice, setNotice] = useState<{ tone:'success'|'error'; text:string } | null>(null)
  const [registerBusy, setRegisterBusy] = useState(false)
  const navigate = useNavigate()
  const [ruleType, setRuleType] = useState<RuleType>('numerical_threshold')
  const [guidelineId, setGuidelineId] = useState('')
  const [version, setVersion] = useState('v1')
  const [target, setTarget] = useState<AnnotationField>('toxicity')
  const [title, setTitle] = useState('')
  const [description, setDescription] = useState('')
  const [field, setField] = useState<AnnotationField>('toxicity')
  const [operator, setOperator] = useState<RuleOperator>('>=')
  const [threshold, setThreshold] = useState('0.5')
  const [secondField, setSecondField] = useState<AnnotationField>('insult')
  const [secondOperator, setSecondOperator] = useState<RuleOperator>('>=')
  const [secondThreshold, setSecondThreshold] = useState('0.5')
  const [rationale, setRationale] = useState('')
  const annotationFields = ['toxicity','severe_toxicity','obscene','threat','insult','identity_attack','sexual_explicit']
  const register = async (event: React.FormEvent) => {
    event.preventDefault(); setRegisterBusy(true); setNotice(null)
    const rule = ruleType === 'numerical_threshold'
      ? { field, operator, threshold: Number(threshold) }
      : { rules: [{ field, operator, threshold: Number(threshold) }, { field: secondField, operator: secondOperator, threshold: Number(secondThreshold) }] }
    const guideline: Guideline = { guideline_id: guidelineId.trim(), version: version.trim(), target_attribute: target, title: title.trim(), description: description.trim(), rule_type: ruleType, rule, missing_value_policy: 'not_evaluable', uncertain_case_policy: 'not_evaluable', change_rationale: rationale.trim(), provenance: { origin: 'DataPrecept local operator configuration' }, experimental_status: 'EXPERIMENTAL_NOT_HISTORICAL' }
    try { const result = await api<{ sha256: string }>(apiPath.guidelines, { method: 'POST', body: { guideline } }); setNotice({ tone:'success', text:`Guideline registered. SHA-256 ${result.sha256.slice(0,16)}…` }); setGuidelineId(''); setVersion('v1'); setTitle(''); setDescription(''); setRationale(''); list.refresh() }
    catch (error) { setNotice({ tone:'error', text:error instanceof Error ? error.message : 'Guideline registration failed.' }) }
    finally { setRegisterBusy(false) }
  }
  const compare = async () => {
    if (!selectedOld || !selectedNew || selectedOld === selectedNew) { setCompareError('Select two distinct registered guideline versions.'); return }
    setCompareBusy(true); setCompareError(null); setCompared(null)
    try { setCompared({ previous: selectedOld, updated: selectedNew, result: await api(apiPath.compare, { method:'POST', body:{ previous_guideline_id:selectedOld, updated_guideline_id:selectedNew } }) }) }
    catch (error) { setCompareError(error instanceof Error ? error.message : 'Guideline comparison failed.') }
    finally { setCompareBusy(false) }
  }
  const byId = (id: string) => list.data?.items.find((item) => item.guideline_id === id)
  const goAnalysis = () => navigate(`/workspace/analysis?previous=${encodeURIComponent(selectedOld)}&updated=${encodeURIComponent(selectedNew)}`)
  return <div className="workspace-page"><WorkspaceBreadcrumb label="Guidelines"/><PageHeading eyebrow="POLICY VERSIONING" title="Annotation policies" description="Compare saved rules or create a custom version. To start with a preset, go to Impact analysis." actions={<a className="button primary" href="#register-guideline">CREATE CUSTOM POLICY <ArrowRight size={16}/></a>}/>
    {notice && <Notice tone={notice.tone}><p>{notice.text}</p></Notice>}
    <Panel><div className="panel-head"><div><h2>Compare registered versions</h2><p>Choose the old rule and the new rule you want to compare.</p></div><GitCompareArrows size={22}/></div>
      {list.loading ? <Loading/> : list.error ? <ErrorState message={list.error} retry={list.refresh}/> : !list.data?.items.length ? <EmptyState title="No guideline versions registered" message="Choose a preset in Impact analysis or save a custom rule below."/> : <>
        <div className="form-grid"><FieldSelect label="Previous policy" value={selectedOld} onChange={setSelectedOld} options={list.data.items.filter((g) => g.guideline_id !== selectedNew).map((g) => ({ value:g.guideline_id, label:`${g.guideline_id} · ${g.version}` }))}/><FieldSelect label="Updated policy" value={selectedNew} onChange={setSelectedNew} options={list.data.items.filter((g) => g.guideline_id !== selectedOld).map((g) => ({ value:g.guideline_id, label:`${g.guideline_id} · ${g.version}` }))}/></div>
        <div className="mt-16"><Button onClick={() => void compare()} loading={compareBusy} icon={<GitCompareArrows size={16}/>}>COMPARE VERSIONS</Button></div>
        {compareError && <div className="mt-16"><Notice tone="error"><p>{compareError}</p></Notice></div>}
        {comparison && <><div className="comparison-grid mt-16"><GuidelineCard title="Previous version" meta={byId(selectedOld)} tone="old"/><GuidelineCard title="Updated version" meta={byId(selectedNew)} tone="updated"/></div><div className="metric-grid mt-16"><Metric label="Change classification" value={comparison.comparison.change_type.replaceAll('_',' ')} note={`Direction: ${comparison.comparison.direction}` } tone="highlight"/><Metric label="Required evidence" value={comparison.required_annotation_evidence.length} note={comparison.required_annotation_evidence.join(', ') || 'No rule evidence fields reported'}/><Metric label="Compatible model scenario" value={comparison.compatible_ml_scenario ?? 'NONE'} note="Exact registered rule pair only" tone="coral"/><Metric label="Analysis modes" value={comparison.compatible_analysis_modes.length} note={comparison.compatible_analysis_modes.join(' · ')}/></div>{comparison.warnings.map((warning) => <div className="mt-16" key={warning}><Notice tone="warning"><p>{warning}</p></Notice></div>)}<div className="mt-16"><Button onClick={goAnalysis} icon={<ArrowRight size={16}/>}>ANALYZE THIS CHANGE</Button></div></>}
      </>}
    </Panel>
    <Panel><div className="panel-head"><div><h2 id="register-guideline" tabIndex={-1}>Save a custom policy</h2><p>Use a score cutoff or combine two score rules. To change a saved rule, give the new version a different ID.</p></div></div>
      {caps.data && <p className="mono text-muted">Supported rule types: {caps.data.rule_types.join(' · ')}</p>}
      <form onSubmit={(event) => void register(event)} className="form-grid">
        <FieldInput label="Guideline ID" value={guidelineId} onChange={setGuidelineId} required placeholder="team_policy_v1" hint="3–64 lowercase letters, digits, underscore or hyphen; starts with a letter."/>
        <FieldInput label="Version" value={version} onChange={setVersion} required placeholder="v1"/>
        <FieldInput label="Title" value={title} onChange={setTitle} required placeholder="Toxicity threshold update"/>
        <FieldSelect label="Target attribute" value={target} onChange={(value) => setTarget(value as AnnotationField)} options={annotationFields.map((item) => ({value:item,label:item}))}/>
        <FieldInput label="Description" value={description} onChange={setDescription} required placeholder="Describe when the rule gives label 1."/>
        <FieldSelect label="Rule type" value={ruleType} onChange={(value) => setRuleType(value as RuleType)} options={(caps.data?.rule_types ?? ['numerical_threshold']).map((item) => ({value:item,label:item.replaceAll('_',' ')}))}/>
        <FieldSelect label="Score field" value={field} onChange={(value) => setField(value as AnnotationField)} options={annotationFields.map((item) => ({value:item,label:item}))}/>
        <div className="panel-grid"><FieldSelect label="Operator" value={operator} onChange={(value) => setOperator(value as RuleOperator)} options={['>=','>','<=','<','==','!='].map((v)=>({value:v,label:v}))}/><FieldInput label="Score cutoff" inputType="number" value={threshold} onChange={setThreshold} required min="0" max="1" step="0.001"/></div>
        {ruleType !== 'numerical_threshold' && <><FieldSelect label="Second rule field" value={secondField} onChange={(value) => setSecondField(value as AnnotationField)} options={annotationFields.map((item) => ({value:item,label:item}))}/><div className="panel-grid"><FieldSelect label="Second operator" value={secondOperator} onChange={(value) => setSecondOperator(value as RuleOperator)} options={['>=','>','<=','<','==','!='].map((v)=>({value:v,label:v}))}/><FieldInput label="Second threshold" inputType="number" value={secondThreshold} onChange={setSecondThreshold} required min="0" max="1" step="0.001"/></div></>}
        <FieldInput label="Why did the rule change?" value={rationale} onChange={setRationale} required placeholder="Document why this version is being registered."/>
        <div className="field full"><Button type="submit" loading={registerBusy} icon={<Plus size={16}/>}>SAVE POLICY VERSION</Button></div>
      </form>
    </Panel>
    <Panel><div className="panel-head"><div><h2>Registered versions</h2><p>Choose a saved rule as the previous policy for an analysis.</p></div><Button variant="white" size="small" onClick={list.refresh} icon={<RefreshCw size={15}/>}>REFRESH</Button></div>{list.data?.items.length ? <div className="list">{list.data.items.map((meta) => <div className="list-row" key={`${meta.guideline_id}-${meta.version}`}><div className="list-main"><strong>{meta.guideline_id} · {meta.version}</strong><small><DateValue value={meta.created_at}/></small><details className="policy-setup"><summary>Policy checksum</summary><small className="mono">{meta.sha256}</small></details></div><Link className="button white small" to={`/workspace/analysis?previous=${encodeURIComponent(meta.guideline_id)}`}>USE AS PREVIOUS POLICY</Link></div>)}</div> : <p className="text-muted">No versions returned.</p>}</Panel>
  </div>
}

function GuidelineCard({ title, meta, tone }: { title: string; meta?: GuidelineMeta; tone: 'old'|'updated' }) {
  const [item, setItem] = useState<Guideline | null>(null)
  useEffect(() => { if (!meta) { setItem(null); return } const controller = new AbortController(); api<{ guideline: Guideline }>(apiPath.guideline(meta.guideline_id), { signal:controller.signal }).then((result) => setItem(result.guideline)).catch(() => setItem(null)); return () => controller.abort() }, [meta])
  return <article className={`guideline-card ${tone}`}><span className="kicker">{title}</span><h3>{item?.title ?? meta?.guideline_id ?? 'Loading guideline'}</h3><p className="mono">{meta?.guideline_id} · {meta?.version}</p><p>{item?.description ?? 'Full declarative rule information is shown when retrieved.'}</p>{item && <div className="rule-box">
    <p>{item.rule_type === 'logical_conjunction' ? 'Both conditions must match.' : item.rule_type === 'logical_disjunction' ? 'At least one condition must match.' : 'The label becomes 1 when this condition matches.'}</p>
    {('rules' in item.rule ? item.rule.rules : [item.rule]).map((rule, index) => <p key={index}>
      {rule.field.replaceAll('_', ' ')} {rule.operator === '>=' ? '≥' : rule.operator === '<=' ? '≤' : rule.operator} {rule.threshold}
    </p>)}
    <details className="policy-setup"><summary>Technical rule definition</summary><code>{JSON.stringify(item.rule)}</code></details>
  </div>}</article>
}

function FieldInput({ label, value, onChange, required = false, hint, placeholder, inputType = 'text', min, max, step }: { label: string; value: string; onChange: (value: string)=>void; required?: boolean; hint?: string; placeholder?: string; inputType?: string; min?: string; max?: string; step?: string }) {
  const id = useId()
  return <div className="field"><label htmlFor={id}>{label}</label><input id={id} type={inputType} value={value} onChange={(event)=>onChange(event.target.value)} required={required} aria-describedby={hint ? id + "-hint" : undefined} placeholder={placeholder} min={min} max={max} step={step}/>{hint && <small id={id + "-hint"}>{hint}</small>}</div>
}
function FieldSelect({ label, value, onChange, options }: { label:string; value:string; onChange:(value:string)=>void; options:{value:string;label:string}[] }) {
  const id = useId()
  return <div className="field"><label htmlFor={id}>{label}</label><select id={id} value={value} onChange={(event)=>onChange(event.target.value)}><option value="">Select {label.toLowerCase()}</option>{options.map((option)=><option key={option.value} value={option.value}>{option.label}</option>)}</select></div>
}
