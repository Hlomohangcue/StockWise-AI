import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import TrackingPanel from './TrackingPanel.jsx'
import { ApiError } from '../api/client.js'
import { inventoryApi } from '../api/inventory.js'

vi.mock('../api/inventory.js', () => ({
  inventoryApi: { activateProductTracking: vi.fn() },
}))

function product(overrides = {}) {
  return {
    id: 5,
    name: 'Tea',
    sku: 'SKU-5',
    unit: 'kg',
    tracking_started_at: null,
    tracking_activated_by_user_id: null,
    ...overrides,
  }
}

function activatedProduct() {
  return product({
    tracking_started_at: '2026-12-01T09:30:00',
    tracking_activated_by_user_id: 1,
  })
}

beforeEach(() => {
  inventoryApi.activateProductTracking.mockReset()
})

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

describe('TrackingPanel', () => {
  it('shows the not-activated state and the owner action when activation is allowed', () => {
    render(<TrackingPanel product={product()} canActivate />)
    expect(screen.getByRole('heading', { name: 'Demand tracking' })).not.toBeNull()
    expect(screen.getByText(/Tracking has not been activated for this product/)).not.toBeNull()
    expect(screen.getByRole('button', { name: 'Activate tracking' })).not.toBeNull()
  })

  it('hides the activation action for read-only (staff) users while still showing status', () => {
    render(<TrackingPanel product={product()} canActivate={false} />)
    expect(screen.getByText(/Tracking has not been activated for this product/)).not.toBeNull()
    expect(screen.queryByRole('button', { name: 'Activate tracking' })).toBeNull()
  })

  it('shows the already-activated server state without offering a new activation', () => {
    render(<TrackingPanel product={activatedProduct()} canActivate />)
    expect(screen.getByText(/Tracking active since 2026-12-01 09:30:00 UTC/)).not.toBeNull()
    expect(screen.queryByRole('button', { name: 'Activate tracking' })).toBeNull()
  })

  it('does not call the API when the owner cancels the confirmation', async () => {
    const user = userEvent.setup()
    vi.spyOn(window, 'confirm').mockReturnValue(false)
    render(<TrackingPanel product={product()} canActivate />)

    await user.click(screen.getByRole('button', { name: 'Activate tracking' }))
    expect(inventoryApi.activateProductTracking).not.toHaveBeenCalled()
  })

  it('activates once, disables the button while pending, and applies the server response', async () => {
    const user = userEvent.setup()
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    let resolveActivation
    inventoryApi.activateProductTracking.mockReturnValue(new Promise((resolve) => {
      resolveActivation = resolve
    })
    )
    const onActivated = vi.fn()
    render(<TrackingPanel product={product()} canActivate onActivated={onActivated} />)

    await user.click(screen.getByRole('button', { name: 'Activate tracking' }))
    expect(inventoryApi.activateProductTracking).toHaveBeenCalledTimes(1)
    expect(inventoryApi.activateProductTracking).toHaveBeenCalledWith(5)
    expect(screen.getByRole('button', { name: /Activating tracking/ })).toHaveProperty('disabled', true)

    resolveActivation(activatedProduct())
    await waitFor(() => expect(onActivated).toHaveBeenCalledTimes(1))
    expect(onActivated).toHaveBeenCalledWith(expect.objectContaining({
      id: 5,
      tracking_started_at: '2026-12-01T09:30:00',
    }))
    expect(await screen.findByText(/Tracking activated/)).not.toBeNull()
    expect(screen.getByText(/Tracking active since 2026-12-01 09:30:00 UTC/)).not.toBeNull()
    expect(screen.queryByRole('button', { name: 'Activate tracking' })).toBeNull()
  })

  it('shows a safe owner-only error when activation is forbidden', async () => {
    const user = userEvent.setup()
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    inventoryApi.activateProductTracking.mockRejectedValue(
      new ApiError(403, 'Owner access is required.'),
    )
    render(<TrackingPanel product={product()} canActivate />)

    await user.click(screen.getByRole('button', { name: 'Activate tracking' }))
    expect((await screen.findByRole('alert')).textContent).toMatch(/Only an owner can activate inventory tracking/)
    expect(screen.getByRole('button', { name: 'Activate tracking' })).toHaveProperty('disabled', false)
  })

  it('reports network failure without leaking internals and allows retry', async () => {
    const user = userEvent.setup()
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    inventoryApi.activateProductTracking
      .mockRejectedValueOnce(new ApiError(null, 'Unable to reach StockWise. Check your connection.', 'network'))
      .mockResolvedValueOnce(activatedProduct())
    render(<TrackingPanel product={product()} canActivate />)

    await user.click(screen.getByRole('button', { name: 'Activate tracking' }))
    expect((await screen.findByRole('alert')).textContent).toMatch(/Unable to reach StockWise/)

    await user.click(screen.getByRole('button', { name: 'Activate tracking' }))
    await waitFor(() => expect(inventoryApi.activateProductTracking).toHaveBeenCalledTimes(2))
    expect(await screen.findByText(/Tracking activated/)).not.toBeNull()
  })
})
