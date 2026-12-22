import { ArrowDownRight, ArrowRight, BookOpen, Braces, Database, FileCheck2, GitCompareArrows, Scale, TriangleAlert, Upload } from 'lucide-react'
import { Link } from 'react-router'
import { PublicFooter, PublicHeader } from '../components/navigation/Navigation'
import { Loading, Notice, Panel, StatusLabel } from '../components/ui'
import { useApiData } from '../hooks/useApiData'
import { api, apiPath } from '../services/api/client'
import type { Capabilities } from '../types/api'

const workflow = [
  { no: '01', icon: Upload, title: 'UPLOAD', subtitle: 'CHOOSE A FILE', text: 'Upload a file with a unique ID on each row. Check the preview.', foot: 'CSV / JSONL' },
  { no: '02', icon: GitCompareArrows, title: 'COMPARE', subtitle: 'CHOOSE TWO RULES', text: 'Pick a preset to see the old rule and the new rule together.', foot: 'VERSION 01 → 02' },
  { no: '03', icon: Scale, title: 'ANALYZE', subtitle: 'CHECK THE RESULTS', text: 'Use recorded scores to check for label changes, or rank candidates for review.', foot: 'EXACT / ML' },
  { no: '04', icon: FileCheck2, title: 'REVIEW', subtitle: 'SAVE YOUR DECISIONS', text: 'Inspect the evidence and download the changes you approve.', foot: 'APPROVED CSV' },
]

export function LandingPage() {
  const { data: caps, error, loading, refresh } = useApiData<Capabilities>((signal) => api(apiPath.capabilities, { signal }), [])
  return <><PublicHeader />
    <main id="main-content" tabIndex={-1}>
      <section className="hero"><div className="wrap hero-grid"><div className="hero-copy">
        <span className="eyebrow"><span className="state-dot" /> LOCAL DATASET MAINTENANCE WORKSPACE</span>
        <h1>Changing a label rule?<br /><span className="hero-highlight">See which labels change.</span></h1>
        <p>TruthLENS helps dataset maintainers compare two labeling rules. Check changes against existing scores, review the evidence, and export the changes you approve.</p>
        <div className="hero-actions"><Link className="button primary" to="/workspace/datasets">UPLOAD A DATASET <ArrowRight size={18} aria-hidden="true" /></Link><a className="button secondary" href="#workflow">HOW IT WORKS <ArrowDownRight size={17} aria-hidden="true" /></a></div>
      </div>
      <aside className="hero-side" aria-label="Illustrative guideline comparison example"><div className="policy-window"><div className="policy-top"><span>Illustrative rule change</span><Braces size={16} aria-hidden="true" /></div><div className="policy-row"><span>PREVIOUS</span><code>toxicity &gt;= 0.50</code></div><div className="policy-row"><span>UPDATED</span><code>toxicity &gt;= 0.30</code></div><div className="policy-result">SCORE 0.40 · LABEL 0 → 1</div></div><p className="text-muted no-margin mt-16" style={{ fontSize: 12 }}>At 0.40, the old rule gives label 0. The updated rule gives label 1. A reviewer decides whether to approve the change.</p></aside>
      </div></section>

      <section className="section" id="workflow"><div className="wrap"><div className="section-heading"><span className="kicker">THE OPERATOR WORKFLOW</span><h2>From upload to approved changes</h2><p>Use CSV or JSONL. Start with a saved policy pair or compare your own registered rules.</p></div>
        <div className="workflow-grid">{workflow.map(({ no, icon: Icon, title, subtitle, text, foot }) => <article className="workflow-card" key={no}><div className="workflow-head"><span className="step-tag">STEP {no}</span><span className="icon-square"><Icon size={22} aria-hidden="true" /></span></div><h3>{title}</h3><span className="subtitle">{subtitle}</span><p>{text}</p><div className="workflow-foot">{foot}</div></article>)}</div>
      </div></section>

      <section className="section" style={{ background: '#f4f1e7', borderBlock: '2px solid #181818' }}><div className="wrap"><div className="section-heading"><span className="kicker">SUPPORTED CAPABILITIES</span><h2>What TruthLENS can check</h2><p>Exact analysis uses recorded scores. ML can help decide which records to read first.</p></div>
        {loading && <Loading label="Checking the local backend capabilities…" />}{error && <Notice tone="warning"><p>Could not connect to the local API. <Link to="/docs#local-startup">Check local setup</Link>. <button className="text-button" onClick={refresh}>Retry</button></p></Notice>}
        <div className="cap-grid">
          <article className="cap-card"><Scale className="cap-icon" size={24} aria-hidden="true" /><h3>Exact label changes</h3><p>See how a supported rule change affects records that have the scores both rules need.</p><StatusLabel tone="good">SUPPORTED</StatusLabel></article>
          <article className="cap-card"><Database className="cap-icon" size={24} aria-hidden="true" /><h3>ML review ranking</h3><p>A compatible model can order a review queue. Its scores give neither probabilities nor proof of label errors.</p><StatusLabel tone="ml">PARTIALLY SUPPORTED</StatusLabel></article>
          <article className="cap-card"><TriangleAlert className="cap-icon" size={24} aria-hidden="true" /><h3>Free-text policy changes</h3><p>Evaluating policy changes written in free text remains unvalidated. Use supported score rules.</p><StatusLabel tone="review">UNVALIDATED</StatusLabel></article>
        </div>
        {caps && <details className="policy-setup mt-16"><summary>Local API details</summary><p>Methods reported by the API · {caps.analysis_modes.join(' · ')}.</p></details>}
      </div></section>
      <section className="section"><div className="wrap"><div className="callout"><div><span className="kicker">FIRST ANALYSIS</span><h2>Ready to try it?</h2><p>Follow the guide from your first upload to an approved CSV.</p></div><Link className="button primary" to="/docs">FIRST ANALYSIS GUIDE <ArrowRight size={17} /></Link></div></div></section>
    </main><PublicFooter /></>
}

export function MethodologyPage() {
  return <><PublicHeader /><main id="main-content" tabIndex={-1} className="content-page"><div className="wrap"><span className="kicker">SCIENTIFIC METHOD</span><h1 className="page-title">How TruthLENS checks a rule change</h1><p className="page-lead">Recorded scores can verify a label change under two rules. A model can help order the records you review.</p>
    <div className="cap-grid method-grid"><Panel><span className="kicker">01 · EXACT EVALUATION</span><h2>Exact rule checks</h2><p>Apply the old rule and the new rule to the same recorded scores. With the required scores, TruthLENS can show how each label was calculated.</p></Panel><Panel><span className="kicker">02 · INTELLIGENT PRIORITIZATION</span><h2>Model-ranked review</h2><p>A compatible model puts records in review order. Ranking scores give neither label decisions nor probabilities.</p></Panel><Panel><span className="kicker">03 · POLICY CONSTRAINTS</span><h2>Supported rule pairs</h2><p>Use a compatible rule pair and the input each method needs. Some models also require a previous label from the matching policy version.</p></Panel><Panel><span className="kicker">04 · HUMAN VALIDATION</span><h2>Human decisions</h2><p>People approve exact proposals or assign labels. Review decisions do not alter the source dataset.</p></Panel></div>
    <Panel className="evidence-summary"><h2>Controlled validation evidence</h2><p><strong>4,000</strong> records evaluated · <strong>207</strong> verified affected · <strong>3,793</strong> verified unaffected · <strong>0</strong> disagreements with the deterministic reference.</p><p>This Phase 5 check measured agreement with the reference rules on that sample. It provides no general model accuracy estimate.</p></Panel>
    <Panel className="boundary-grid"><h2>Validation boundaries</h2><p><strong>EXACT · SUPPORTED</strong> for compatible rules with complete evidence.</p><p><strong>ML · PARTIAL</strong>; A03 Setting 2 remains withheld, A05 has low support, and A01/A02 are dependent scenarios.</p><p><strong>SEMANTICS · UNVALIDATED.</strong> Track B is protocol ready; data is pending.</p><p>Automatic relabeling is disabled. Public deployment readiness is not validated.</p></Panel>
    <details className="benchmark-disclosure">
      <summary className="benchmark-summary"><span className="benchmark-copy"><strong>Technical Benchmark Results</strong><span>Explore the measured performance of our impact detection models on controlled validation data.</span></span><span className="benchmark-toggle"><span className="toggle-label-closed">VIEW BENCHMARKS</span><span className="toggle-label-open">HIDE BENCHMARKS</span><span className="expand-mark" aria-hidden="true">⌄</span></span></summary>
      <div className="benchmark-reveal"><div className="benchmark-content">
        <div className="benchmark-explanations"><p>These figures come from bounded validation on numerical rule changes. A01 and A02 share records. Check the misses at your review budget before drawing conclusions.</p><p><strong>Average precision</strong> measures how effectively the model ranks affected records ahead of unaffected records.</p><p><strong>Recall at 20% review budget</strong> is the percentage of affected records identified when 20% of eligible records are selected for review.</p></div>
        <div className="table-wrap" role="region" aria-label="Technical benchmark results" tabIndex={0}><table className="method-table"><thead><tr><th>Scenario</th><th>Input features</th><th>Average precision</th><th>Recall at 20% review budget</th><th>Interpretation</th></tr></thead><tbody>
          <tr><td><span>Toxicity threshold expansion</span><small className="scenario-id">A01</small></td><td>Setting 2: Text + previous label</td><td className="mono">0.1467</td><td className="mono"><span title="Original value: 0.4516">45.16%</span></td><td>Setting 2 uses prior-label features. Score is an uncalibrated ranking; dependent on A02.</td></tr>
          <tr><td><span>Toxicity threshold contraction</span><small className="scenario-id">A02</small></td><td>Setting 2: Text + previous label</td><td className="mono">0.5760</td><td className="mono"><span title="Original value: 1.0000">100.00%</span></td><td>Controlled result; dependent on A01.</td></tr>
          <tr><td><span>Insult threshold expansion</span><small className="scenario-id">A03</small></td><td>Setting 1: Text only</td><td className="mono">0.0864</td><td className="mono"><span title="Original value: 0.3864">38.64%</span></td><td>Setting 2 model is withheld pending additional validation.</td></tr>
          <tr><td><span>Identity attack threshold expansion</span><small className="scenario-id">A04</small></td><td>Setting 2: Text + previous label</td><td className="mono">0.2447</td><td className="mono"><span title="Original value: 0.5897">58.97%</span></td><td>Scenario-specific review ranking; score is uncalibrated.</td></tr>
        </tbody></table></div>
        <p className="benchmark-notice"><strong>Controlled validation only.</strong> Results are not production performance guarantees. Average precision is not accuracy. Model scores are uncalibrated.</p>
      </div></div>
    </details>
  </div></main><PublicFooter /></>
}

export function DocumentationPage() {
  const { data: caps, loading, error, refresh } = useApiData<Capabilities>((signal) => api(apiPath.capabilities, { signal }), [])
  return <>
    <PublicHeader />
    <main id="main-content" tabIndex={-1} className="content-page">
      <div className="wrap docs-guide">
        <span className="kicker">QUICK START</span>
        <h1 className="page-title">Your first analysis</h1>
        <p className="page-lead">TruthLENS helps you see which dataset labels would change under a new rule. You review proposed changes and download the ones a person has approved.</p>

        <Panel>
          <ol className="docs-steps">
            <li>
              <h2>Upload a dataset</h2>
              <p>In <Link to="/workspace/datasets">Datasets</Link>, choose a CSV or JSONL file and select <strong>Validate &amp; upload</strong>. Give each row a unique ID. After upload, check the preview and select <strong>Use dataset in analysis</strong>.</p>
            </li>
            <li>
              <h2>Choose a policy</h2>
              <p>A policy is a rule for assigning a label. In <strong>Impact analysis</strong>, choose a preset to load the previous and updated rules together. Check both rules. Select <strong>Confirm and register policy</strong> if prompted.</p>
              <aside className="docs-example" aria-label="Policy change example">
                <h3>Example · Lower a toxicity cutoff</h3>
                <p>The old rule gives label 1 at <strong>0.50 or higher</strong>. The new rule gives label 1 at <strong>0.30 or higher</strong>. A row scored <strong>0.40</strong> would change from label <strong>0 to 1</strong>.</p>
              </aside>
            </li>
            <li>
              <h2>Run the analysis</h2>
              <p>Check the recommended method. Exact analysis compares the rules using scores in your file. When a compatible model is available, ML can help order a review queue. Select <strong>Queue analysis</strong> and wait for <strong>Completed</strong>.</p>
            </li>
            <li>
              <h2>Review the results</h2>
              <p>Select <strong>Review this run</strong>. Use <strong>Inspect evidence</strong> to see why an exact label would change, then approve or reject the proposal. ML rankings suggest which rows to look at first. A ranking gives neither a probability nor proof that a label is wrong. A person must approve or explicitly assign a label before it can appear in the approved CSV.</p>
            </li>
            <li>
              <h2>Download approved changes</h2>
              <p>Select <strong>Open downloads</strong>, then <strong>Download approved CSV</strong>. The file contains saved approvals and labels assigned by a reviewer. If there are no such decisions, it contains only column headers. Your original dataset stays unchanged.</p>
              <p><Link to="/workspace/runs">Open Analysis history</Link> to return to a previous run.</p>
            </li>
          </ol>
        </Panel>

        <details className="panel policy-setup mt-16">
          <summary>File columns and advanced settings</summary>
          <p>Use <code>record_id</code> for row IDs, or map another column under <strong>Custom column names</strong>. For exact analysis, include the score columns both rules use. ML ranking needs text and a compatible model.</p>
          <p>In <strong>Advanced settings</strong>, you can choose two registered policy versions, change the method, or adjust the review budget. TruthLENS compares supported rule structures. Free-text policy changes are outside its tested scope.</p>
          <h2>Methods reported by the backend</h2>
          {loading ? <Loading/> : error ? <Notice tone="warning"><p>{error} <button className="text-button" onClick={refresh}>Retry</button></p></Notice>
            : <ul>{caps?.analysis_modes.map(mode => <li key={mode}><code>{mode}</code></li>)}</ul>}
        </details>
        <div className="mt-16" id="local-startup">
          <h2>Local API unavailable?</h2>
          <p>Start the local API from the repository root with <code>uv run --no-sync truthlens serve</code> after installing the API dependencies. Keep it on this computer, then return to the workspace and try again.</p>
        </div>
        <details className="panel policy-setup mt-16">
          <summary>Local API reference</summary>
          <p>The API has no sign-in. Use it on this computer only. These links require the local backend to be running.</p>
          <div className="hero-actions">
            <a className="button secondary" href="http://127.0.0.1:8000/docs" target="_blank" rel="noreferrer"><BookOpen size={17} aria-hidden="true"/> Backend API docs</a>
            <a className="button white" href="http://127.0.0.1:8000/openapi.json" target="_blank" rel="noreferrer"><Braces size={17} aria-hidden="true"/> OpenAPI JSON</a>
          </div>
        </details>
      </div>
    </main>
    <PublicFooter />
  </>
}


export function NotFoundPage() {
  return <><PublicHeader /><main id="main-content" tabIndex={-1} className="content-page"><div className="wrap"><span className="kicker">404 · ROUTE NOT FOUND</span><h1 className="page-title">Page not found</h1><p className="page-lead">Check the address, or return to the home page or workspace.</p><div className="hero-actions"><Link className="button primary" to="/">GO HOME</Link><Link className="button secondary" to="/workspace">OPEN WORKSPACE</Link></div></div></main><PublicFooter /></>
}
