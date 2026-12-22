import { useEffect, useId, useRef } from 'react'
import type { ButtonHTMLAttributes, PropsWithChildren, ReactNode } from 'react'
import { AlertTriangle, CheckCircle2, LoaderCircle } from 'lucide-react'

type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: 'primary' | 'secondary' | 'white' | 'coral' | 'danger'
  size?: 'default' | 'small'
  loading?: boolean
  icon?: ReactNode
}

export function Button({ variant = 'primary', size = 'default', loading = false, icon, children, className = '', disabled, ...props }: ButtonProps) {
  return (
    <button className={`button ${variant} ${size === 'small' ? 'small' : ''} ${className}`} disabled={disabled || loading} {...props}>
      {loading ? <LoaderCircle aria-hidden="true" size={16} /> : icon}
      {children}
    </button>
  )
}

export function Panel({ children, className = '' }: PropsWithChildren<{ className?: string }>) {
  return <section className={`panel ${className}`}>{children}</section>
}

export function EvidenceDialog({ title, onClose, children }: PropsWithChildren<{ title: ReactNode; onClose: () => void }>) {
  const dialog = useRef<HTMLDialogElement>(null)
  const titleId = useId()
  useEffect(() => {
    const element = dialog.current
    if (!element) return
    if (!element.open) element.showModal()
    // Removing the dialog on unmount also dismisses it. Closing it here would
    // emit a close event during StrictMode's development effect replay.
  }, [])
  return <dialog ref={dialog} className="evidence-dialog" aria-labelledby={titleId} onClose={onClose}>
    <div className="panel-head"><h2 id={titleId}>{title}</h2><Button variant="white" size="small" onClick={() => dialog.current?.close()}>CLOSE</Button></div>
    {children}
  </dialog>
}

export function PageHeading({ eyebrow, title, description, actions }: { eyebrow: string; title: string; description?: string; actions?: ReactNode }) {
  return (
    <div className="page-head">
      <div>
        <span className="kicker">{eyebrow}</span>
        <h1>{title}</h1>
        {description && <p>{description}</p>}
      </div>
      {actions && <div className="head-actions">{actions}</div>}
    </div>
  )
}

export function Breadcrumbs({ items }: { items: { label: string; to?: string }[] }) {
  return (
    <nav className="breadcrumbs" aria-label="Breadcrumb">
      {items.map((item, index) => (
        <span key={`${item.label}-${index}`}>
          {index > 0 && <span aria-hidden="true">/</span>}{' '}
          {item.to ? <a href={item.to}>{item.label}</a> : <span aria-current="page">{item.label}</span>}
        </span>
      ))}
    </nav>
  )
}

export function StatusLabel({ children, tone = 'neutral' }: PropsWithChildren<{ tone?: 'neutral' | 'affected' | 'ml' | 'review' | 'good' | 'bad' }>) {
  return <span className={`status-label ${tone}`}>{children}</span>
}

export function Notice({ tone = 'info', children }: PropsWithChildren<{ tone?: 'info' | 'warning' | 'error' | 'success' }>) {
  const Icon = tone === 'error' || tone === 'warning' ? AlertTriangle : CheckCircle2
  return <div className={`notice ${tone}`} role={tone === 'error' ? 'alert' : 'status'}><Icon size={18} aria-hidden="true" /><div>{children}</div></div>
}

export function Loading({ label = 'Loading…' }: { label?: string }) {
  return <div className="loading" role="status"><span className="loading-mark" aria-hidden="true" />{label}</div>
}

export function ErrorState({ title = 'The request could not be completed', message, retry }: { title?: string; message: string; retry?: () => void }) {
  return <section className="error-panel" role="alert"><h2>{title}</h2><p>{message}</p>{retry && <div className="mt-16"><Button variant="white" size="small" onClick={retry}>TRY AGAIN</Button></div>}</section>
}

export function EmptyState({ title, message, action }: { title: string; message: string; action?: ReactNode }) {
  return <div className="empty-state"><h2>{title}</h2><p>{message}</p>{action}</div>
}

export function MonoValue({ children }: PropsWithChildren) {
  return <span className="mono">{children}</span>
}

export function Humanize({ value }: { value: string }) {
  return <>{value.replaceAll('_', ' ').toLowerCase()}</>
}
