import { createContext } from 'react'

export type WorkspaceRole = 'admin' | 'maintainer' | 'reviewer' | 'reader'
export const WorkspaceRoleContext = createContext<WorkspaceRole>('admin')

let access: { workspace: string; token: string } | null = null

export function setWorkspaceAccess(next: typeof access) {
  access = next
}

export function workspaceHeaders(url: string, initial?: HeadersInit) {
  const headers = new Headers(initial)
  if (access) {
    if (new URL(url, window.location.href).origin !== window.location.origin) {
      throw new Error('Workspace sign-in requires a same-origin API.')
    }
    headers.set('Authorization', 'Bearer ' + access.token)
    headers.set('X-TruthLENS-Workspace', access.workspace)
  }
  return headers
}
