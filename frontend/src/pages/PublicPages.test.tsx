/** @vitest-environment jsdom */
import { fireEvent, render, screen, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import { MethodologyPage } from './PublicPages'

describe('Methodology technical benchmarks', () => {
  it('starts collapsed and exposes the complete benchmark table when expanded', () => {
    render(<MemoryRouter><MethodologyPage /></MemoryRouter>)
    const title = screen.getByText('Technical Benchmark Results')
    const summary = title.closest('summary')
    const disclosure = title.closest('details')
    expect(summary).not.toBeNull()
    expect(disclosure?.open).toBe(false)

    fireEvent.click(summary as HTMLElement)
    expect(disclosure?.open).toBe(true)
    const table = within(disclosure as HTMLElement).getByRole('table')
    for (const value of ['0.1467', '0.5760', '0.0864', '0.2447', '45.16%', '100.00%', '38.64%', '58.97%']) {
      expect(within(table).getByText(value)).toBeTruthy()
    }
    expect(within(table).getByText('Toxicity threshold expansion')).toBeTruthy()
    expect(within(table).getByText('Identity attack threshold expansion')).toBeTruthy()

    fireEvent.click(summary as HTMLElement)
    expect(disclosure?.open).toBe(false)
  })
})
