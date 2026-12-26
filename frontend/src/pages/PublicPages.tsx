import { ArrowRight } from 'lucide-react'
import { Link } from 'react-router'
import { PublicFooter, PublicHeader } from '../components/navigation/Navigation'
import { Panel } from '../components/ui'

export function LandingPage() {
  return <><PublicHeader/>
    <main id="main-content" tabIndex={-1}>
      <section className="hero"><div className="wrap hero-grid compact-hero">
        <div className="hero-copy">
          <p className="hero-category">Dataset Governance &amp; Policy Intelligence</p>
          <h1>Review the impact of a <span className="hero-highlight">labeling change.</span></h1>
          <p>DataPrecept helps teams identify, review and manage dataset changes when labeling policies evolve.</p>
          <div className="hero-actions"><Link className="button primary" to="/workspace">Open dashboard <ArrowRight size={18} aria-hidden="true"/></Link><Link className="button white" to="/docs">Quick start</Link></div>
        </div>
        <aside className="policy-window" aria-label="Example label change">
          <div className="policy-top">Example policy change</div>
          <div className="policy-row"><span>Previous toxicity cutoff</span><strong>0.50</strong></div>
          <div className="policy-row"><span>Updated toxicity cutoff</span><strong>0.30</strong></div>
          <div className="policy-result">A score of 0.40 moves from label 0 to 1.</div>
        </aside>
      </div></section>
      <section className="section landing-workflow" id="workflow"><div className="wrap">
        <h2>From dataset to approved changes</h2>
        <ol className="workflow-steps">
          <li><strong>Upload a dataset</strong><p>Start with a CSV or JSONL file.</p></li>
          <li><strong>Choose a policy change</strong><p>Check the previous and updated rules, then start the analysis.</p></li>
          <li><strong>Review and export</strong><p>Decide which changes to keep and download the approved CSV.</p></li>
        </ol>
      </div></section>
    </main><PublicFooter/></>
}

export function MethodologyPage() {
  return <><PublicHeader /><main id="main-content" tabIndex={-1} className="content-page"><div className="wrap"><span className="kicker">SCIENTIFIC METHOD</span><h1 className="page-title">How DataPrecept checks a rule change</h1><p className="page-lead">Recorded scores can verify a label change under two rules. A model can help order the records you review.</p>
    <div className="cap-grid method-grid"><Panel><span className="kicker">01 · EXACT EVALUATION</span><h2>Exact rule checks</h2><p>Apply the old rule and the new rule to the same recorded scores. With the required scores, DataPrecept shows how each label was calculated.</p></Panel><Panel><span className="kicker">02 · INTELLIGENT PRIORITIZATION</span><h2>Model-ranked review</h2><p>A compatible model puts records in review order. Ranking scores give neither label decisions nor probabilities.</p></Panel><Panel><span className="kicker">03 · POLICY CONSTRAINTS</span><h2>Supported rule pairs</h2><p>Use a compatible rule pair and the input each method needs. Some models also require a previous label from the matching policy version.</p></Panel><Panel><span className="kicker">04 · HUMAN VALIDATION</span><h2>Human decisions</h2><p>People approve exact proposals or assign labels. Review decisions do not alter the source dataset.</p></Panel></div>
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
  return <><PublicHeader/>
    <main id="main-content" tabIndex={-1} className="content-page">
      <div className="wrap docs-guide">
        <h1 className="page-title">Help</h1>
        <section aria-labelledby="quick-start"><h2 id="quick-start">Quick start</h2>
          <ol className="docs-steps">
            <li>Upload your file in <Link to="/workspace/datasets">Datasets</Link> and confirm the preview.</li>
            <li>In <Link to="/workspace/analysis">Analysis</Link>, choose a dataset and a policy change. Select <strong>Start analysis</strong>.</li>
            <li>When the run completes, choose <strong>Review results</strong>. Check the record and save your decision.</li>
            <li>Choose <strong>Download results</strong> and save the approved CSV.</li>
          </ol>
        </section>
        <section aria-labelledby="formats"><h2 id="formats">Supported files</h2>
          <p>Upload CSV or JSONL with one unique <code>record_id</code> per row. You can map another ID or text column in Datasets. Exact checks need the score columns used by both rules. The upload screen shows your workspace limits.</p>
        </section>
        <section aria-labelledby="questions"><h2 id="questions">Frequently asked questions</h2>
          <details className="policy-setup"><summary>How do I choose a method?</summary><p>DataPrecept recommends exact analysis when the file has the required scores. If a compatible model is available, it can prioritize review. Model rankings do not verify label changes.</p></details>
          <details className="policy-setup"><summary>What does the approved CSV contain?</summary><p>It contains changes approved or assigned by a reviewer. It stays separate from the uploaded dataset.</p></details>
          <details className="policy-setup"><summary>Why can’t I delete a run or dataset?</summary><p>Runs with saved decisions, retry dependencies or a retention hold are kept. Datasets linked to any analysis are also kept.</p></details>
          <details className="policy-setup" id="local-startup"><summary>Why can’t the workspace connect?</summary><p>Check that the local API and frontend are running, then reload the page.</p></details>
        </section>
        <section aria-labelledby="developers"><h2 id="developers">Developer resources</h2>
          <div className="quick-links"><Link to="/methodology">Methods and benchmarks</Link><a href="https://github.com/aabhiii77/DataPrecept/tree/main/docs">Developer documentation</a></div>
        </section>
      </div>
    </main><PublicFooter/></>
}

export function NotFoundPage() {
  return <><PublicHeader /><main id="main-content" tabIndex={-1} className="content-page"><div className="wrap"><h1 className="page-title">Page not found</h1><p className="page-lead">Check the address, or return to the home page or workspace.</p><div className="hero-actions"><Link className="button primary" to="/">GO HOME</Link><Link className="button secondary" to="/workspace">OPEN WORKSPACE</Link></div></div></main><PublicFooter /></>
}
