/** @vitest-environment jsdom */
import { describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { Button, DeleteDialog, EvidenceDialog, StatusLabel } from './ui'
import { PublicHeader, Wordmark } from './navigation/Navigation'
import { ApiError } from '../services/api/client'

describe('shared accessible UI', () => {
  it('renders the exact permanent wordmark as text', () => {
    render(<Wordmark />)
    expect(screen.getByText('DataPrecept')).toBeTruthy()
  })

  it('exposes disabled and status states to the DOM', () => {
    render(<><Button disabled>QUEUE ANALYSIS</Button><StatusLabel tone="affected">VERIFIED AFFECTED</StatusLabel></>)
    expect(screen.getByRole('button', { name: 'QUEUE ANALYSIS' }).hasAttribute('disabled')).toBe(true)
    expect(screen.getByText('VERIFIED AFFECTED')).toBeTruthy()
  })

  it('exposes a named native modal and delegates closing to the dialog', () => {
    const old = Object.getOwnPropertyDescriptors(HTMLDialogElement.prototype)
    const showModal = vi.fn(function (this: HTMLDialogElement) { this.open = true })
    const close = vi.fn(function (this: HTMLDialogElement) {
      this.open = false
      this.dispatchEvent(new Event('close'))
    })
    Object.defineProperties(HTMLDialogElement.prototype, {
      showModal: { value: showModal, configurable: true },
      close: { value: close, configurable: true },
    })
    try {
      const onClose = vi.fn()
      const view = render(<EvidenceDialog title="Evidence for record 1" onClose={onClose}>Rule evidence</EvidenceDialog>)
      const dialog = screen.getByRole('dialog', { name: 'Evidence for record 1' })
      expect(showModal).toHaveBeenCalledOnce()
      fireEvent.click(within(dialog).getByRole('button', { name: 'Close' }))
      expect(close).toHaveBeenCalledOnce()
      expect(onClose).toHaveBeenCalledOnce()
      view.unmount()
    } finally {
      for (const key of ['showModal', 'close'] as const) {
        if (old[key]) Object.defineProperty(HTMLDialogElement.prototype, key, old[key])
        else Reflect.deleteProperty(HTMLDialogElement.prototype, key)
      }
    }
  })

  it('collapses the public mobile navigation on Escape and restores toggle focus', () => {
    const view = render(<MemoryRouter><PublicHeader /></MemoryRouter>)
    const toggle = screen.getByRole('button', { name: 'Open navigation menu' })
    expect(document.getElementById(toggle.getAttribute('aria-controls') ?? '')?.hidden).toBe(true)
    fireEvent.click(toggle)
    const menu = screen.getByRole('navigation', { name: 'Mobile navigation' })
    expect(toggle.getAttribute('aria-expanded')).toBe('true')
    fireEvent.keyDown(within(menu).getByRole('link', { name: 'Help' }), { key: 'Escape' })
    expect(toggle.getAttribute('aria-expanded')).toBe('false')
    expect(document.activeElement).toBe(toggle)
    view.unmount()
  })

  it('explains a linked dataset and links to history when deletion is blocked', async () => {
    const prototype = HTMLDialogElement.prototype
    const old = Object.getOwnPropertyDescriptor(prototype, 'showModal')
    Object.defineProperty(prototype, 'showModal', { configurable: true, value(this: HTMLDialogElement) { this.open = true } })
    try {
      const confirm = vi.fn(async () => { throw new ApiError(409, { error_code: 'ANALYSIS_HISTORY_EXISTS', message: 'Backend message' }) })
      const view = render(<MemoryRouter><DeleteDialog title="Delete dataset?" description="Your original file stays in place." confirm={confirm} onClose={() => {}}/></MemoryRouter>)
      fireEvent.click(screen.getByRole('button', { name: 'Delete permanently' }))
      const alert = await screen.findByRole('alert')
      expect(alert.textContent).toContain('This dataset is linked to an analysis')
      expect(within(alert).getByRole('link', { name: 'Open History' }).getAttribute('href')).toBe('/workspace/runs')
      expect(confirm).toHaveBeenCalledOnce()
      view.unmount()
    } finally {
      if (old) Object.defineProperty(prototype, 'showModal', old)
      else Reflect.deleteProperty(prototype, 'showModal')
    }
  })
})
