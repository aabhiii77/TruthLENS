import { useEffect, useState } from 'react'
import type { FormEvent, ReactNode } from 'react'
import { api } from '../../services/api/client'
import { setWorkspaceAccess, WorkspaceRoleContext } from '../../services/api/workspaceAuth'
import type { WorkspaceRole } from '../../services/api/workspaceAuth'
import { Button, Notice, Panel } from '../ui'

export function WorkspaceGate({ children }: { children: ReactNode }) {
  const [workspace, setWorkspace] = useState('')
  const [token, setToken] = useState('')
  const [identity, setIdentity] = useState<{ actor: string; role: WorkspaceRole } | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  useEffect(() => () => setWorkspaceAccess(null), [])

  async function signIn(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (busy) return
    setBusy(true)
    setError('')
    setWorkspaceAccess({ workspace: workspace.trim(), token: token.trim() })
    try {
      setIdentity(await api<{ actor: string; role: WorkspaceRole }>('/workspace/me'))
      setToken('')
    } catch (cause) {
      setWorkspaceAccess(null)
      setError(cause instanceof Error ? cause.message : 'Could not sign in.')
    } finally {
      setBusy(false)
    }
  }

  if (identity) {
    return <WorkspaceRoleContext.Provider value={identity.role}>
      <div className="workspace-session">
        <span>{workspace} · {identity.actor}</span>
        <Button variant="white" size="small" onClick={() => {
          setWorkspaceAccess(null)
          setIdentity(null)
        }}>Sign out</Button>
      </div>
      {children}
    </WorkspaceRoleContext.Provider>
  }
  return <main className="workspace-sign-in">
    <Panel>
      <h1>Sign in to DataPrecept</h1>
      <p>Enter the workspace name and access token from your administrator.</p>
      {error && <Notice tone="error">{error}</Notice>}
      <form onSubmit={event => void signIn(event)}>
        <div className="field">
          <label htmlFor="workspace-name">Workspace name</label>
          <input id="workspace-name" required autoComplete="organization" maxLength={63}
            value={workspace} onChange={event => setWorkspace(event.target.value)} />
        </div>
        <div className="field">
          <label htmlFor="workspace-token">Access token</label>
          <input id="workspace-token" type="password" required autoComplete="off" maxLength={512}
            value={token} onChange={event => setToken(event.target.value)} />
        </div>
        <Button type="submit" loading={busy}>Sign in</Button>
      </form>
    </Panel>
  </main>
}
