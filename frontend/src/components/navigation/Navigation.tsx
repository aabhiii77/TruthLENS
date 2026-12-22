import { useEffect, useRef, useState } from 'react'
import { Link, NavLink, Outlet, useLocation, useNavigate } from 'react-router'
import { Activity, BookOpen, ChevronRight, Database, FileDown, GitCompareArrows, History, Home, Menu, Search, ShieldCheck, X } from 'lucide-react'
import { api, apiPath } from '../../services/api/client'

const publicLinks = [
  { label: 'PRODUCT', to: '/' },
  { label: 'HOW IT WORKS', to: '/#workflow' },
  { label: 'METHODOLOGY', to: '/methodology' },
  { label: 'DOCUMENTATION', to: '/docs' },
]

export function Wordmark() {
  return <span className="wordmark" aria-label="TruthLENS"><span>TruthLENS</span></span>
}

export function PublicHeader() {
  const [open, setOpen] = useState(false)
  const toggle = useRef<HTMLButtonElement>(null)
  return (
    <header className="topbar" onKeyDown={(event) => {
      if (event.key === 'Escape' && open) { setOpen(false); toggle.current?.focus() }
    }}>
      <a className="skip-link" href="#main-content">Skip to content</a>
      <div className="wrap public-nav">
        <Link to="/" aria-label="TruthLENS home"><Wordmark /></Link>
        <nav className="public-links" aria-label="Main navigation">
          {publicLinks.map((item) => item.to.includes('#')
            ? <a key={item.to} className="nav-button" href={item.to} onClick={() => setOpen(false)}>{item.label}</a>
            : <NavLink key={item.to} onClick={() => setOpen(false)} className={({ isActive }) => `nav-button ${isActive ? 'active' : ''}`} to={item.to}>{item.label}</NavLink>)}
          <NavLink onClick={() => setOpen(false)} className={({ isActive }) => `nav-button workspace-link ${isActive ? 'active' : ''}`} to="/workspace"><Activity size={16} aria-hidden="true" /> WORKSPACE</NavLink>
        </nav>
        <button ref={toggle} className="mobile-toggle" type="button" aria-label={open ? 'Close navigation menu' : 'Open navigation menu'} aria-expanded={open} aria-controls="public-mobile-menu" onClick={() => setOpen((v) => !v)}>{open ? <X /> : <Menu />}</button>
      </div>
      <nav id="public-mobile-menu" hidden={!open} className="mobile-public-menu" aria-label="Mobile navigation">
        {publicLinks.map((item) => item.to.includes('#')
          ? <a key={item.to} className="nav-button" href={item.to} onClick={() => setOpen(false)}>{item.label}</a>
          : <NavLink key={item.to} onClick={() => setOpen(false)} className="nav-button" to={item.to}>{item.label}</NavLink>)}
        <NavLink onClick={() => setOpen(false)} className="nav-button workspace-link" to="/workspace">WORKSPACE <ChevronRight size={16} /></NavLink>
      </nav>
    </header>
  )
}

const workspaceLinks = [
  { label: 'Overview', to: '/workspace', icon: Home, end: true, keywords: 'home workspace' },
  { label: 'Datasets', to: '/workspace/datasets', icon: Database, keywords: 'upload csv jsonl file preview' },
  { label: 'Policies', to: '/workspace/guidelines', icon: GitCompareArrows, keywords: 'rules guidelines compare' },
  { label: 'Impact analysis', to: '/workspace/analysis', icon: Activity, keywords: 'new start preset' },
  { label: 'Run history', to: '/workspace/runs', icon: History, keywords: 'results previous runs' },
  { label: 'Human review', to: '/workspace/review', icon: ShieldCheck, keywords: 'queue approve evidence decision' },
  { label: 'Downloads', to: '/workspace/exports', icon: FileDown, keywords: 'export patch approved csv' },
  { label: 'Documentation', to: '/docs', icon: BookOpen, keywords: 'help guide instructions' },
]

function ToolSearch() {
  const [value, setValue] = useState('')
  const navigate = useNavigate()
  const query = value.trim().toLowerCase()
  const matches = query ? workspaceLinks.filter(tool =>
    query.split(/\s+/).every(word => (tool.label.toLowerCase() + ' ' + tool.keywords).includes(word))) : []
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault()
        document.querySelector<HTMLInputElement>('[data-tool-search]')?.focus()
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])
  return <div className="tool-search"><Search size={16} aria-hidden="true" /><input data-tool-search aria-label="Search workspace tools" placeholder="Find a tool…" value={value} onChange={(event) => setValue(event.target.value)} onKeyDown={(event) => {
    if (event.key === 'Enter' && matches[0]) { navigate(matches[0].to); setValue('') }
    if (event.key === 'Escape' && value) { event.preventDefault(); setValue('') }
  }} /><kbd aria-hidden="true">CTRL / ⌘ K</kbd>{query && <div className="tool-search-results">
    {matches.length ? <nav aria-label="Matching workspace tools">{matches.slice(0, 5).map(tool =>
      <Link key={tool.to} to={tool.to} onClick={() => setValue('')}>{tool.label}<ChevronRight size={14} aria-hidden="true"/></Link>)}</nav>
      : <p role="status">No matching pages. Try “upload”, “review” or “downloads”.</p>}
  </div>}</div>
}

export function WorkspaceLayout() {
  const [menuOpen, setMenuOpen] = useState(false)
  const menuToggle = useRef<HTMLButtonElement>(null)
  const main = useRef<HTMLElement>(null)
  const { pathname } = useLocation()
  const lastPath = useRef(pathname)
  useEffect(() => {
    if (lastPath.current === pathname) return
    lastPath.current = pathname
    main.current?.focus()
  }, [pathname])
  const [online, setOnline] = useState<boolean | null>(null)
  useEffect(() => {
    const controller = new AbortController()
    api<{ status: string }>(apiPath.health, { signal: controller.signal, timeoutMs: 5000 }).then(() => setOnline(true)).catch(() => setOnline(false))
    return () => controller.abort()
  }, [])
  return <div className="site-shell" onKeyDown={(event) => {
    if (event.key === 'Escape' && menuOpen && !event.defaultPrevented) {
      setMenuOpen(false)
      menuToggle.current?.focus()
    }
  }}>
    <a className="skip-link" href="#main-content">Skip to content</a>
    <header className="workspace-top">
      <div className="workspace-top-left">
        <button ref={menuToggle} className="hamburger" type="button" aria-label="Toggle workspace navigation" aria-expanded={menuOpen} aria-controls="workspace-sidebar" onClick={() => setMenuOpen((v) => !v)}>{menuOpen ? <X /> : <Menu />}</button>
        <Link to="/workspace" aria-label="TruthLENS workspace home"><Wordmark /></Link>
      </div>
      <div className="workspace-top-right">
        <ToolSearch />
        <div className="backend-state" aria-live="polite"><span className={`state-dot ${online === false ? 'offline' : ''}`} /><span className="backend-label">{online === null ? 'Checking API' : online ? 'API connected' : 'API offline'}</span><span className="sr-only">{online === null ? 'Checking API connection' : online ? 'Backend connected' : 'Backend unavailable'}</span></div>
      </div>
    </header>
    <div className="workspace-grid">
      {menuOpen && <button className="mobile-sidebar-overlay" aria-label="Close workspace menu" tabIndex={-1} type="button" onClick={() => { setMenuOpen(false); menuToggle.current?.focus() }} />}
      <aside id="workspace-sidebar" className={`sidebar ${menuOpen ? 'open' : ''}`} aria-label="Workspace navigation">
        <p className="sidebar-label">ENGINEERING WORKSPACE</p>
        {workspaceLinks.map(({ label, to, icon: Icon, end }) => <NavLink key={to} end={end} to={to} onClick={() => setMenuOpen(false)} className={({ isActive }) => `side-link ${isActive ? 'active' : ''}`}><Icon size={17} aria-hidden="true" /><span>{label}</span></NavLink>)}
        <hr className="side-divider" />
        <div className="sidebar-note"><strong>LOCAL OPERATOR TOOL</strong><p className="no-margin mt-16">Analysis scores are rankings, not probabilities. Human review remains required.</p><Link className="run-link" to="/methodology">Read methodology</Link></div>
      </aside>
      <main id="main-content" className="workspace-content" tabIndex={-1} ref={main}><Outlet /></main>
    </div>
  </div>
}

export function PublicLayout() {
  return <><PublicHeader /><main id="main-content" tabIndex={-1}><Outlet /></main></>
}

export function PublicFooter() {
  return <footer className="footer"><div className="wrap footer-row"><div><Link to="/" aria-label="TruthLENS home"><Wordmark /></Link><p className="footer-note">Compare labeling rules and review the changes they suggest.</p></div><nav className="footer-links" aria-label="Footer navigation"><Link to="/methodology">Methodology</Link><Link to="/docs">Documentation</Link><Link to="/workspace">Workspace</Link><a href="http://127.0.0.1:8000/docs" target="_blank" rel="noreferrer">Backend API</a></nav></div></footer>
}

export function WorkspaceBreadcrumb({ label }: { label: string }) {
  const location = useLocation()
  const segments = location.pathname.split('/').filter(Boolean).slice(1)
  return <nav className="breadcrumbs" aria-label="Breadcrumb"><Link to="/workspace">Workspace</Link>{segments.length > 0 && <ChevronRight size={13} aria-hidden="true" />}<span aria-current="page">{label}</span></nav>
}

