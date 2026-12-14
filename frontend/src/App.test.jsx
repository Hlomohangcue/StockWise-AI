import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import App from './App.jsx'
import { AuthProvider } from './auth/AuthProvider.jsx'
import { useAuth } from './auth/useAuth.js'
import { ApiError, authApi, SESSION_EXPIRED_EVENT } from './api/client.js'
import { inventoryApi } from './api/inventory.js'
import { salesApi } from './api/sales.js'
import { reorderApi } from './api/reorder.js'
import { PENDING_SALE_STORAGE_KEY } from './components/salesSubmissionCoordination.js'

vi.mock('./api/client.js', () => {
  class MockApiError extends Error {
    constructor(status, detail, kind = 'http') {
      super(detail)
      this.name = 'ApiError'
      this.status = status
      this.detail = detail
      this.kind = kind
    }
  }

  return {
    ApiError: MockApiError,
    SESSION_EXPIRED_EVENT: 'stockwise:session-expired',
    authApi: {
      login: vi.fn(),
      me: vi.fn(),
      logout: vi.fn(),
      changePassword: vi.fn(),
    },
    apiRequest: vi.fn(),
  }
})

vi.mock('./api/inventory.js', () => ({
  PRODUCT_PAGE_SIZE: 20,
  MOVEMENT_PAGE_SIZE: 20,
  inventoryApi: {
    listProducts: vi.fn(),
    getProduct: vi.fn(),
    getBalance: vi.fn(),
    getProductMovements: vi.fn(),
    listMovements: vi.fn(),
    createProduct: vi.fn(),
    updateProduct: vi.fn(),
    deactivateProduct: vi.fn(),
    receiveStock: vi.fn(),
    issueStock: vi.fn(),
    adjustStock: vi.fn(),
    activateProductTracking: vi.fn(),
  },
}))

vi.mock('./api/sales.js', () => ({
  SALE_PAGE_SIZE: 20,
  salesApi: {
    listSales: vi.fn(),
    getSale: vi.fn(),
    createSale: vi.fn(),
  },
}))

vi.mock('./api/reorder.js', () => ({
  REORDER_PAGE_SIZE: 20,
  reorderApi: {
    listReorderRecommendations: vi.fn(),
    getReorderRecommendation: vi.fn(),
  },
}))

function SessionRefreshButton() {
  const { restoreSession } = useAuth()
  return (
    <button type="button" onClick={restoreSession}>
      Recheck session
    </button>
  )
}

function SessionExpiryButton() {
  return (
    <button
      type="button"
      onClick={() => window.dispatchEvent(new Event(SESSION_EXPIRED_EVENT))}
    >
      Expire session
    </button>
  )
}

function renderApp(path = '/') {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <AuthProvider>
        <App />
        <SessionRefreshButton />
        <SessionExpiryButton />
      </AuthProvider>
    </MemoryRouter>,
  )
}

function createLockManager() {
  const queues = new Map()
  return {
    request(name, _options, callback) {
      const previous = queues.get(name) || Promise.resolve()
      let release
      const gate = new Promise((resolve) => { release = resolve })
      const tail = previous.then(() => gate)
      queues.set(name, tail)
      return previous.then(() => callback({ name })).finally(() => {
        release()
        if (queues.get(name) === tail) queues.delete(name)
      })
    },
  }
}

function identity(role = 'owner', mustChangePassword = false) {
  return {
    user_id: role === 'owner' ? 1 : 2,
    email: `${role}@example.com`,
    role,
    must_change_password: mustChangePassword,
  }
}

function saleFixture() {
  return {
    id: 21,
    sold_at: '2026-12-10T10:30:00Z',
    reference: 'POS-21',
    total_amount: '25.00',
    created_at: '2026-12-10T10:30:00Z',
    items: [{
      id: 41,
      product_id: 5,
      product_sku: 'SKU-5',
      product_name: 'Tea',
      quantity: '2.500',
      unit_price: '10.00',
      line_total: '25.00',
      stock_movement_id: 61,
    }],
  }
}

function reorderItemFixture(overrides = {}) {
  return {
    product_id: 5,
    sku: 'SKU-5',
    name: 'Tea',
    unit: 'kg',
    is_active: true,
    tracking_started_at: '2026-11-20T09:00:00',
    as_of: '2026-12-11T14:01:59',
    window_start: '2026-12-01T14:01:59',
    window_end: '2026-12-11T14:01:59',
    elapsed_tracking_days: '21',
    total_sold_in_window: '40.000',
    average_daily_demand: '2',
    lead_time_days: 7,
    safety_stock: 5,
    configured_reorder_level: 10,
    calculated_reorder_point: '19',
    effective_reorder_point: '19',
    on_hand: '10.000',
    target_stock_level: '47',
    suggested_quantity: '37.000',
    actionable: true,
    reason: 'low_stock',
    ...overrides,
  }
}

function reorderPageFixture({
  items, total = items.length, page = 1, page_size = 20, has_next,
} = {}) {
  const total_pages = total === 0 ? 0 : Math.ceil(total / page_size)
  return {
    items,
    total,
    page,
    page_size,
    total_pages,
    has_next: has_next ?? (page < total_pages),
    has_previous: page > 1 && total_pages > 0,
    as_of: '2026-12-11T14:01:59',
  }
}

function movementPageFixture(items) {
  return {
    items,
    total: items.length,
    page: 1,
    page_size: 20,
    total_pages: items.length === 0 ? 0 : 1,
    has_next: false,
    has_previous: false,
  }
}

function salesPageFixture(items = []) {
  return {
    items,
    total: items.length,
    page: 1,
    page_size: 20,
    total_pages: items.length ? 1 : 0,
    has_next: false,
    has_previous: false,
  }
}

function savePendingSale(ownerUserId, status = 'conflict') {
  const marker = {
    version: 1,
    ownerUserId,
    idempotencyKey: 'sale-owner-transfer-recovery-key',
    payloadJson: JSON.stringify({
      items: [{ product_id: 5, quantity: '1.000', unit_price: '2.50' }],
    }),
    status,
  }
  const serialized = JSON.stringify(marker)
  localStorage.setItem(PENDING_SALE_STORAGE_KEY, serialized)
  return serialized
}

async function markTeaUnresolved(user) {
  authApi.me.mockResolvedValue(identity('owner'))
  inventoryApi.receiveStock.mockRejectedValueOnce(
    new ApiError(null, 'The operation outcome is uncertain.', 'uncertain'),
  )
  renderApp('/app/inventory/products/5')
  await screen.findByRole('heading', { name: 'Tea' })
  await user.type(screen.getByLabelText('Quantity'), '1.000')
  await user.click(screen.getByRole('button', { name: 'Review operation' }))
  await user.click(screen.getByRole('button', { name: 'Confirm receive' }))
  expect(await screen.findByText(/may already have been processed/)).not.toBeNull()
  expect(inventoryApi.receiveStock).toHaveBeenCalledTimes(1)
}

function useTwoProductCatalogue() {
  inventoryApi.listProducts.mockResolvedValue({
    items: [
      { id: 5, sku: 'SKU-5', name: 'Tea', category: 'Drinks', unit: 'kg', is_active: true },
      { id: 6, sku: 'SKU-6', name: 'Flour', category: 'Baking', unit: 'kg', is_active: true },
    ],
    total: 2,
    page: 1,
    page_size: 20,
    total_pages: 1,
    has_next: false,
    has_previous: false,
  })
  inventoryApi.getProduct.mockImplementation(async (id) => ({
    id: Number(id),
    sku: `SKU-${id}`,
    name: id === '6' ? 'Flour' : 'Tea',
    description: null,
    category: null,
    unit: 'kg',
    cost_price: '1.00',
    selling_price: '2.00',
    reorder_level: 0,
    safety_stock: 0,
    lead_time_days: 0,
    is_active: true,
  }))
  inventoryApi.getBalance.mockImplementation(async (id) => ({
    product_id: Number(id), sku: `SKU-${id}`, name: id === '6' ? 'Flour' : 'Tea',
    unit: 'kg', quantity_on_hand: `${id}.000`,
  }))
}

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  sessionStorage.clear()
  localStorage.clear()
  delete navigator.locks
})

beforeEach(() => {
  vi.clearAllMocks()
  sessionStorage.clear()
  localStorage.clear()
  Object.defineProperty(navigator, 'locks', { configurable: true, value: createLockManager() })
  authApi.me.mockRejectedValue(new ApiError(401, 'Authentication is required.'))
  inventoryApi.listProducts.mockResolvedValue({
    items: [], total: 0, page: 1, page_size: 20, total_pages: 0,
    has_next: false, has_previous: false,
  })
  inventoryApi.getBalance.mockResolvedValue({ quantity_on_hand: '0.000' })
  inventoryApi.getProduct.mockResolvedValue({
    id: 5,
    sku: 'SKU-5',
    name: 'Tea',
    description: 'Loose leaf tea',
    category: 'Drinks',
    unit: 'kg',
    cost_price: '14.25',
    selling_price: '19.99',
    reorder_level: 2,
    safety_stock: 1,
    lead_time_days: 5,
    is_active: true,
    tracking_started_at: null,
    tracking_activated_by_user_id: null,
  })
  inventoryApi.getProductMovements.mockResolvedValue({
    items: [], total: 0, page: 1, page_size: 20, total_pages: 0,
    has_next: false, has_previous: false,
  })
  inventoryApi.listMovements.mockResolvedValue(movementPageFixture([]))
  inventoryApi.activateProductTracking.mockResolvedValue({
    id: 5, sku: 'SKU-5', name: 'Tea', unit: 'kg',
    cost_price: '14.25', selling_price: '19.99',
    reorder_level: 2, safety_stock: 1, lead_time_days: 5, is_active: true,
    tracking_started_at: '2026-12-11T09:00:00', tracking_activated_by_user_id: 1,
  })
  inventoryApi.createProduct.mockResolvedValue({ id: 5 })
  inventoryApi.updateProduct.mockResolvedValue({
    id: 5, sku: 'SKU-5', name: 'Tea', description: 'Loose leaf tea', category: 'Drinks',
    unit: 'kg', cost_price: '14.25', selling_price: '19.99', reorder_level: 2,
    safety_stock: 1, lead_time_days: 5, is_active: true,
  })
  inventoryApi.deactivateProduct.mockResolvedValue({ is_active: false })
  inventoryApi.receiveStock.mockResolvedValue({
    balance: { quantity_on_hand: '0.125', unit: 'kg' },
    movement: { movement_type: 'RECEIVE', quantity: '0.125', quantity_before: '0.000', quantity_after: '0.125' },
  })
  inventoryApi.issueStock.mockResolvedValue({
    balance: { quantity_on_hand: '0.000', unit: 'kg' },
    movement: { movement_type: 'ISSUE', quantity: '0.125', quantity_before: '0.125', quantity_after: '0.000' },
  })
  inventoryApi.adjustStock.mockResolvedValue({
    balance: { quantity_on_hand: '0.000', unit: 'kg' }, movement: null,
  })
  salesApi.listSales.mockResolvedValue(salesPageFixture())
  salesApi.getSale.mockResolvedValue(saleFixture())
  salesApi.createSale.mockResolvedValue(saleFixture())
  reorderApi.listReorderRecommendations.mockResolvedValue(reorderPageFixture({ items: [] }))
  reorderApi.getReorderRecommendation.mockResolvedValue(reorderItemFixture())
})

describe('StockWise authentication and access control', () => {
  it.each(['owner', 'staff'])('%s can open the shared inventory catalogue', async (role) => {
    authApi.me.mockResolvedValue(identity(role))
    renderApp('/app/inventory')

    expect(await screen.findByRole('heading', { name: 'Product catalogue' })).not.toBeNull()
    expect(screen.getByRole('link', { name: 'Inventory' })).not.toBeNull()
  })

  it('shows product administration only to owners and blocks staff direct form routes', async () => {
    authApi.me.mockResolvedValue(identity('staff'))
    renderApp('/app/inventory')
    expect(await screen.findByRole('heading', { name: 'Product catalogue' })).not.toBeNull()
    expect(screen.queryByRole('link', { name: 'Add product' })).toBeNull()
    cleanup()

    renderApp('/app/inventory/products/new')
    expect(await screen.findByRole('heading', { name: 'Inventory overview' })).not.toBeNull()
    expect(inventoryApi.createProduct).not.toHaveBeenCalled()
  })

  it('allows an owner to create a valid product and returns to its details', async () => {
    const user = userEvent.setup()
    authApi.me.mockResolvedValue(identity('owner'))
    renderApp('/app/inventory/products/new')

    await user.type(await screen.findByLabelText('SKU'), 'NEW-1')
    await user.type(screen.getByLabelText('Name'), 'Green tea')
    await user.type(screen.getByLabelText('Unit'), 'kg')
    await user.type(screen.getByLabelText('Cost price'), '12.30')
    await user.type(screen.getByLabelText('Selling price'), '15.40')
    await user.click(screen.getByRole('button', { name: 'Create product' }))

    await waitFor(() => expect(inventoryApi.createProduct).toHaveBeenCalledWith({
      sku: 'NEW-1', name: 'Green tea', description: null, category: null, unit: 'kg',
      cost_price: '12.30', selling_price: '15.40', reorder_level: null,
      safety_stock: null, lead_time_days: null, is_active: true,
    }))
    expect(await screen.findByRole('heading', { name: 'Tea' })).not.toBeNull()
  })

  it('validates the product creation fields without calling the API', async () => {
    const user = userEvent.setup()
    authApi.me.mockResolvedValue(identity('owner'))
    renderApp('/app/inventory/products/new')
    await screen.findByRole('heading', { name: 'Add product' })
    await user.click(screen.getByRole('button', { name: 'Create product' }))
    expect(await screen.findByRole('alert', { name: 'Validation errors' })).not.toBeNull()
    const sku = screen.getByLabelText('SKU')
    expect(sku.getAttribute('aria-invalid')).toBe('true')
    expect(sku.getAttribute('aria-describedby')).toBe('product-sku-error')
    expect(document.getElementById('product-sku-error').textContent).toMatch(/SKU is required/)
    expect(document.activeElement).toBe(sku)
    await user.tab()
    expect(document.activeElement).toBe(screen.getByLabelText('Name'))
    expect(inventoryApi.createProduct).not.toHaveBeenCalled()
  })

  it('clears corrected product field errors and focuses the first invalid decimal field', async () => {
    const user = userEvent.setup()
    authApi.me.mockResolvedValue(identity('owner'))
    renderApp('/app/inventory/products/new')
    await user.type(await screen.findByLabelText('SKU'), 'TEA-1')
    await user.type(screen.getByLabelText('Name'), 'Tea')
    await user.type(screen.getByLabelText('Unit'), 'kg')
    await user.type(screen.getByLabelText('Cost price'), '1.234')
    await user.type(screen.getByLabelText('Selling price'), '2.00')
    await user.click(screen.getByRole('button', { name: 'Create product' }))

    const cost = screen.getByLabelText('Cost price')
    expect(cost.getAttribute('aria-invalid')).toBe('true')
    expect(cost.getAttribute('aria-describedby')).toBe('product-cost_price-error')
    expect(document.getElementById('product-cost_price-error').textContent).toMatch(/2 decimal places/)
    expect(document.activeElement).toBe(cost)
    await user.clear(cost)
    await user.type(cost, '1.23')
    expect(cost.getAttribute('aria-invalid')).toBeNull()
    expect(cost.getAttribute('aria-describedby')).toBeNull()
    expect(screen.queryByText(/Cost price must be/)).toBeNull()
  })

  it('shows a missing product error instead of offering an empty edit form', async () => {
    authApi.me.mockResolvedValue(identity('owner'))
    inventoryApi.getProduct.mockRejectedValue(new ApiError(404, 'Product not found.'))
    renderApp('/app/inventory/products/999/edit')
    expect(await screen.findByRole('heading', { name: 'Product unavailable' })).not.toBeNull()
    expect(screen.queryByRole('button', { name: 'Save changes' })).toBeNull()
  })

  it('handles server validation details and session expiry during product creation', async () => {
    const user = userEvent.setup()
    authApi.me.mockResolvedValue(identity('owner'))
    inventoryApi.createProduct.mockRejectedValueOnce(new ApiError(422, 'selling_price: Ensure this value is greater than or equal to 0.'))
    renderApp('/app/inventory/products/new')
    await user.type(await screen.findByLabelText('SKU'), 'VALID-1')
    await user.type(screen.getByLabelText('Name'), 'Valid product')
    await user.type(screen.getByLabelText('Unit'), 'each')
    await user.type(screen.getByLabelText('Cost price'), '1.20')
    await user.type(screen.getByLabelText('Selling price'), '2.30')
    await user.click(screen.getByRole('button', { name: 'Create product' }))
    expect(await screen.findByText(/server rejected one or more values/)).not.toBeNull()
    const sellingPrice = screen.getByLabelText('Selling price')
    expect(sellingPrice.getAttribute('aria-invalid')).toBe('true')
    expect(sellingPrice.getAttribute('aria-describedby')).toBe('product-selling_price-error')
    expect(document.getElementById('product-selling_price-error').textContent).toMatch(/greater than or equal to 0/)
    inventoryApi.createProduct.mockRejectedValueOnce(new ApiError(401, 'Authentication is required.'))
    await user.click(screen.getByRole('button', { name: 'Create product' }))
    expect(await screen.findByText(/Your session has expired/)).not.toBeNull()
    window.dispatchEvent(new Event(SESSION_EXPIRED_EVENT))
    expect(await screen.findByRole('heading', { name: 'Welcome back' })).not.toBeNull()
  })

  it('submits only changed edit fields and sends null to clear nullable values', async () => {
    const user = userEvent.setup()
    authApi.me.mockResolvedValue(identity('owner'))
    renderApp('/app/inventory/products/5/edit')
    await screen.findByDisplayValue('Tea')
    await user.clear(screen.getByLabelText('Name'))
    await user.type(screen.getByLabelText('Name'), 'Green tea')
    await user.clear(screen.getByLabelText('Description'))
    await user.click(screen.getByRole('button', { name: 'Save changes' }))
    await waitFor(() => expect(inventoryApi.updateProduct).toHaveBeenCalledWith('5', {
      name: 'Green tea', description: null,
    }))
  })

  it('displays duplicate SKU and locked unit conflicts without dropping the unit change', async () => {
    const user = userEvent.setup()
    authApi.me.mockResolvedValue(identity('owner'))
    inventoryApi.updateProduct.mockRejectedValueOnce(new ApiError(409, 'A product with this SKU already exists.'))
      .mockRejectedValueOnce(new ApiError(409, 'Product unit cannot be changed after inventory history exists.'))
    renderApp('/app/inventory/products/5/edit')
    await screen.findByDisplayValue('Tea')
    await user.clear(screen.getByLabelText('SKU'))
    await user.type(screen.getByLabelText('SKU'), 'DUP')
    await user.click(screen.getByRole('button', { name: 'Save changes' }))
    expect(await screen.findByText(/SKU is already in use/)).not.toBeNull()
    await user.clear(screen.getByLabelText('Unit'))
    await user.type(screen.getByLabelText('Unit'), 'box')
    await user.click(screen.getByRole('button', { name: 'Save changes' }))
    expect(await screen.findByText(/unit could not be changed/)).not.toBeNull()
    expect(inventoryApi.updateProduct).toHaveBeenLastCalledWith('5', expect.objectContaining({ unit: 'box' }))
  })

  it('confirms deactivation and supports reactivation with successful product refresh', async () => {
    const user = userEvent.setup()
    authApi.me.mockResolvedValue(identity('owner'))
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
    renderApp('/app/inventory/products/5')
    await screen.findByRole('heading', { name: 'Tea' })
    await user.click(screen.getByRole('button', { name: 'Deactivate product' }))
    expect(confirm).toHaveBeenCalled()
    expect(inventoryApi.deactivateProduct).not.toHaveBeenCalled()

    confirm.mockReturnValue(true)
    inventoryApi.deactivateProduct.mockResolvedValueOnce({
      id: 5, sku: 'SKU-5', name: 'Tea', description: null, category: null, unit: 'kg',
      cost_price: '14.25', selling_price: '19.99', reorder_level: 2, safety_stock: 1,
      lead_time_days: 5, is_active: false,
    })
    await user.click(screen.getByRole('button', { name: 'Deactivate product' }))
    expect(await screen.findByText(/Existing stock and movement history were preserved/)).not.toBeNull()
    expect(screen.getByRole('button', { name: 'Reactivate product' })).not.toBeNull()
    await user.click(screen.getByRole('button', { name: 'Reactivate product' }))
    expect(inventoryApi.updateProduct).toHaveBeenCalledWith('5', { is_active: true })
  })

  it('loads product balances for the visible page and formats decimal values without arithmetic', async () => {
    authApi.me.mockResolvedValue(identity('owner'))
    inventoryApi.listProducts.mockResolvedValue({
      items: [{ id: 5, sku: 'SKU-5', name: 'Tea', category: 'Drinks', unit: 'kg', is_active: true }],
      total: 1, page: 1, page_size: 20, total_pages: 1, has_next: false, has_previous: false,
    })
    inventoryApi.getBalance.mockResolvedValue({ quantity_on_hand: '12345678901.007' })
    renderApp('/app/inventory')

    expect(await screen.findByText('12345678901.007')).not.toBeNull()
    expect(inventoryApi.listProducts).toHaveBeenCalledWith({
      page: 1, page_size: 20, is_active: undefined, signal: expect.any(AbortSignal),
    })
    expect(inventoryApi.getBalance).toHaveBeenCalledWith(5, { signal: expect.any(AbortSignal) })
    expect(screen.getByText('Drinks')).not.toBeNull()
    expect(screen.getByText('kg', { selector: 'span.catalogue-unit-inline' })).not.toBeNull()
    expect(screen.queryByRole('searchbox')).toBeNull()
    expect(screen.queryByRole('button', { name: /add product|receive stock|issue stock|adjust stock/i })).toBeNull()
  })

  it('loads balances only for products on the current page with bounded concurrency', async () => {
    authApi.me.mockResolvedValue(identity('staff'))
    const products = Array.from({ length: 20 }, (_, index) => ({
      id: index + 1,
      sku: `SKU-${index + 1}`,
      name: `Product ${index + 1}`,
      category: null,
      unit: 'each',
      is_active: true,
    }))
    inventoryApi.listProducts.mockResolvedValue({
      items: products, total: 25, page: 1, page_size: 20, total_pages: 2,
      has_next: true, has_previous: false,
    })
    const requested = []
    let activeRequests = 0
    let maxActiveRequests = 0
    inventoryApi.getBalance.mockImplementation(async (productId) => {
      activeRequests += 1
      maxActiveRequests = Math.max(maxActiveRequests, activeRequests)
      requested.push(productId)
      await Promise.resolve()
      activeRequests -= 1
      return { quantity_on_hand: '1.000' }
    })
    renderApp('/app/inventory')

    await waitFor(() => expect(requested).toHaveLength(20))
    expect(requested).toEqual(products.map(({ id }) => id))
    expect(inventoryApi.getBalance).toHaveBeenCalledTimes(20)
    expect(maxActiveRequests).toBeLessThanOrEqual(4)
    expect(screen.getByRole('button', { name: 'Next' }).disabled).toBe(false)
  })

  it('shows a loading status while the product request is pending', async () => {
    authApi.me.mockResolvedValue(identity('owner'))
    let resolveProducts
    inventoryApi.listProducts.mockReturnValue(new Promise((resolve) => { resolveProducts = resolve }))
    renderApp('/app/inventory')

    await screen.findByRole('heading', { name: 'Product catalogue' })
    expect(screen.getByText('Loading products and balances…')).not.toBeNull()
    resolveProducts({
      items: [], total: 0, page: 1, page_size: 20, total_pages: 0,
      has_next: false, has_previous: false,
    })
    expect(await screen.findByRole('heading', { name: 'No products found' })).not.toBeNull()
  })

  it('filters by backend activity parameter and paginates', async () => {
    const user = userEvent.setup()
    authApi.me.mockResolvedValue(identity('staff'))
    inventoryApi.listProducts
      .mockResolvedValueOnce({
        items: [{ id: 1, sku: 'A', name: 'Active item', category: null, unit: 'each', is_active: true }],
        total: 21, page: 1, page_size: 20, total_pages: 2, has_next: true, has_previous: false,
      })
      .mockResolvedValueOnce({
        items: [{ id: 21, sku: 'U', name: 'Next page item', category: null, unit: 'each', is_active: true }],
        total: 21, page: 2, page_size: 20, total_pages: 2, has_next: false, has_previous: true,
      })
      .mockResolvedValue({
        items: [], total: 0, page: 1, page_size: 20, total_pages: 0, has_next: false, has_previous: false,
      })
    renderApp('/app/inventory')
    await screen.findByText('Active item')

    await user.click(screen.getByRole('button', { name: 'Next' }))
    expect(await screen.findByText('Page 2 of 2')).not.toBeNull()
    expect(inventoryApi.listProducts).toHaveBeenLastCalledWith({
      page: 2, page_size: 20, is_active: undefined, signal: expect.any(AbortSignal),
    })

    await user.selectOptions(screen.getByLabelText('Filter products by activity'), 'inactive')
    expect(await screen.findByRole('heading', { name: 'No products found' })).not.toBeNull()
    expect(inventoryApi.listProducts).toHaveBeenLastCalledWith({
      page: 1, page_size: 20, is_active: false, signal: expect.any(AbortSignal),
    })
  })

  it('shows empty, loading, error, and session-expiry states', async () => {
    authApi.me.mockResolvedValue(identity('owner'))
    inventoryApi.listProducts.mockRejectedValueOnce(new ApiError(503, 'Server error.'))
    renderApp('/app/inventory')
    expect(await screen.findByRole('alert')).not.toBeNull()

    await userEvent.setup().click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByRole('heading', { name: 'No products found' })).not.toBeNull()

    window.dispatchEvent(new Event(SESSION_EXPIRED_EVENT))
    expect(await screen.findByText('Your session has expired. Please sign in again.')).not.toBeNull()
    expect(await screen.findByRole('heading', { name: 'Welcome back' })).not.toBeNull()
  })

  it.each(['owner', 'staff'])('%s can open product details with read-only movement history', async (role) => {
    const user = userEvent.setup()
    authApi.me.mockResolvedValue(identity(role))
    inventoryApi.listProducts.mockResolvedValue({
      items: [{ id: 5, sku: 'SKU-5', name: 'Tea', category: 'Drinks', unit: 'kg', is_active: true }],
      total: 1, page: 1, page_size: 20, total_pages: 1, has_next: false, has_previous: false,
    })
    inventoryApi.getBalance.mockResolvedValue({ quantity_on_hand: '12345678999.999' })
    inventoryApi.getProductMovements.mockResolvedValue({
      items: [
        {
          id: 3, product_id: 5, movement_type: 'RECEIVE', quantity: '0.001',
          quantity_before: '12345678999.998', quantity_after: '12345678999.999',
          reason: 'Delivery', reference: 'GRN-8', created_at: '2026-12-08T10:00:00',
        },
        {
          id: 2, product_id: 5, movement_type: 'ISSUE', quantity: '2.125',
          quantity_before: '12345679002.123', quantity_after: '12345678999.998',
          reason: 'Sale', reference: null, created_at: '2026-12-08T09:00:00',
        },
        {
          id: 1, product_id: 5, movement_type: 'ADJUSTMENT', quantity: '0.500',
          quantity_before: '12345679002.623', quantity_after: '12345679002.123',
          reason: null, reference: 'COUNT-1', created_at: '2026-12-08T08:00:00',
        },
      ],
      total: 3, page: 1, page_size: 20, total_pages: 1, has_next: false, has_previous: false,
    })
    renderApp('/app/inventory')

    await user.click(await screen.findByRole('link', { name: 'Tea' }))
    expect(await screen.findByRole('heading', { name: 'Tea' })).not.toBeNull()
    expect(screen.getByText('SKU SKU-5')).not.toBeNull()
    expect(screen.getByText('Loose leaf tea')).not.toBeNull()
    expect(screen.getByText('Drinks')).not.toBeNull()
    expect(screen.getAllByText('12345678999.999').length).toBeGreaterThan(0)
    expect(screen.getByText('14.25')).not.toBeNull()
    expect(screen.getByText('19.99')).not.toBeNull()
    expect(screen.getByText('RECEIVE')).not.toBeNull()
    expect(screen.getByText('ISSUE')).not.toBeNull()
    expect(screen.getByText('ADJUSTMENT')).not.toBeNull()
    expect(
      screen.getAllByRole('row').slice(1).map((row) => row.querySelector('.movement-type').textContent),
    ).toEqual(['RECEIVE', 'ISSUE', 'ADJUSTMENT'])
    expect(screen.getByText('GRN-8')).not.toBeNull()
    expect(screen.getByText('Delivery')).not.toBeNull()
    expect(inventoryApi.getProduct).toHaveBeenCalledWith('5', { signal: expect.any(AbortSignal) })
    expect(inventoryApi.getProductMovements).toHaveBeenCalledWith('5', {
      page: 1, page_size: 20, signal: expect.any(AbortSignal),
    })
    expect(screen.getByRole('link', { name: '← Back to catalogue' })).not.toBeNull()
    if (role === 'staff') {
      expect(screen.queryByRole('link', { name: 'Edit product' })).toBeNull()
      expect(screen.queryByRole('button', { name: /deactivate|reactivate|receive stock|issue stock|adjust stock/i })).toBeNull()
      expect(screen.queryByRole('heading', { name: 'Record stock movement' })).toBeNull()
    } else {
      expect(screen.getByRole('link', { name: 'Edit product' })).not.toBeNull()
      expect(screen.getByRole('button', { name: 'Deactivate product' })).not.toBeNull()
      expect(screen.getByRole('heading', { name: 'Record stock movement' })).not.toBeNull()
    }
  })

  it('reviews a receive, submits decimal strings once, then refreshes balance and history', async () => {
    const user = userEvent.setup()
    authApi.me.mockResolvedValue(identity('owner'))
    inventoryApi.getBalance
      .mockResolvedValueOnce({ product_id: 5, sku: 'SKU-5', name: 'Tea', unit: 'kg', quantity_on_hand: '10.000' })
      .mockResolvedValueOnce({ product_id: 5, sku: 'SKU-5', name: 'Tea', unit: 'kg', quantity_on_hand: '10.125' })
    inventoryApi.receiveStock.mockResolvedValueOnce({
      balance: { product_id: 5, sku: 'SKU-5', name: 'Tea', unit: 'kg', quantity_on_hand: '10.125' },
      movement: { id: 10, movement_type: 'RECEIVE', quantity: '0.125', quantity_before: '10.000', quantity_after: '10.125' },
    })
    renderApp('/app/inventory/products/5')
    await screen.findByRole('heading', { name: 'Tea' })
    expect(screen.getAllByText('10.000 kg').length).toBeGreaterThan(0)
    await user.type(screen.getByLabelText('Quantity'), '0.125')
    await user.type(screen.getByLabelText('Reason'), 'Delivery')
    await user.type(screen.getByLabelText('Reference (optional)'), 'GRN-12')
    await user.click(screen.getByRole('button', { name: 'Review operation' }))
    expect(await screen.findByRole('heading', { name: 'Review before confirmation' })).not.toBeNull()
    expect(inventoryApi.receiveStock).not.toHaveBeenCalled()
    await user.click(screen.getByRole('button', { name: 'Confirm receive' }))
    await waitFor(() => expect(inventoryApi.receiveStock).toHaveBeenCalledTimes(1))
    expect(inventoryApi.receiveStock).toHaveBeenCalledWith({
      product_id: 5, quantity: '0.125', reason: 'Delivery', reference: 'GRN-12',
    })
    expect(await screen.findByText(/RECEIVE: 0\.125 \(10\.000 → 10\.125\)/)).not.toBeNull()
    await waitFor(() => expect(inventoryApi.getBalance).toHaveBeenCalledTimes(2))
    await waitFor(() => expect(inventoryApi.getProductMovements).toHaveBeenCalledTimes(2))
    expect(screen.getAllByText('10.125 kg').length).toBeGreaterThan(0)
  })

  it('rejects overprecision locally and explains an issue conflict without suggesting negative stock', async () => {
    const user = userEvent.setup()
    authApi.me.mockResolvedValue(identity('owner'))
    inventoryApi.issueStock.mockRejectedValueOnce(new ApiError(409, 'Inventory is being updated or the requested stock is unavailable. Retry the operation.'))
    renderApp('/app/inventory/products/5')
    await screen.findByRole('heading', { name: 'Tea' })
    await user.selectOptions(screen.getByLabelText('Stock operation'), 'issue')
    await user.type(screen.getByLabelText('Quantity'), '1.0001')
    await user.click(screen.getByRole('button', { name: 'Review operation' }))
    await waitFor(() => expect(screen.getAllByText(/no more than three decimal places/).length).toBeGreaterThanOrEqual(2))
    const quantity = screen.getByLabelText('Quantity')
    expect(quantity.getAttribute('aria-invalid')).toBe('true')
    expect(quantity.getAttribute('aria-describedby')).toBe('stock-5-quantity-error')
    expect(document.activeElement).toBe(quantity)
    expect(inventoryApi.issueStock).not.toHaveBeenCalled()
    await user.clear(screen.getByLabelText('Quantity'))
    await user.type(screen.getByLabelText('Quantity'), '0.125')
    expect(quantity.getAttribute('aria-invalid')).toBeNull()
    await user.click(screen.getByRole('button', { name: 'Review operation' }))
    await user.click(screen.getByRole('button', { name: 'Confirm issue' }))
    expect(await screen.findByText(/may be insufficient.*Stock cannot become negative/)).not.toBeNull()
    expect(inventoryApi.issueStock).toHaveBeenCalledWith({ product_id: 5, quantity: '0.125' })
    expect(inventoryApi.getBalance).toHaveBeenCalledTimes(1)
    await user.click(screen.getByRole('button', { name: 'Refresh balance' }))
    await waitFor(() => expect(inventoryApi.getBalance).toHaveBeenCalledTimes(2))
  })

  it('shows a focused, field-associated required quantity error', async () => {
    const user = userEvent.setup()
    authApi.me.mockResolvedValue(identity('owner'))
    renderApp('/app/inventory/products/5')
    await screen.findByRole('heading', { name: 'Tea' })
    await user.click(screen.getByRole('button', { name: 'Review operation' }))
    const quantity = screen.getByLabelText('Quantity')
    expect(quantity.getAttribute('aria-invalid')).toBe('true')
    expect(quantity.getAttribute('aria-describedby')).toBe('stock-5-quantity-error')
    expect(document.getElementById('stock-5-quantity-error').textContent).toMatch(/greater than zero/)
    expect(document.activeElement).toBe(quantity)
    expect(inventoryApi.receiveStock).not.toHaveBeenCalled()
  })

  it('issues an allowed quantity and displays the backend-confirmed nonnegative balance', async () => {
    const user = userEvent.setup()
    authApi.me.mockResolvedValue(identity('owner'))
    inventoryApi.getBalance.mockResolvedValueOnce({
      product_id: 5, sku: 'SKU-5', name: 'Tea', unit: 'kg', quantity_on_hand: '0.500',
    }).mockResolvedValueOnce({
      product_id: 5, sku: 'SKU-5', name: 'Tea', unit: 'kg', quantity_on_hand: '0.375',
    })
    inventoryApi.issueStock.mockResolvedValueOnce({
      balance: { product_id: 5, sku: 'SKU-5', name: 'Tea', unit: 'kg', quantity_on_hand: '0.375' },
      movement: { id: 11, movement_type: 'ISSUE', quantity: '0.125', quantity_before: '0.500', quantity_after: '0.375' },
    })
    renderApp('/app/inventory/products/5')
    await screen.findByRole('heading', { name: 'Tea' })
    await user.selectOptions(screen.getByLabelText('Stock operation'), 'issue')
    await user.type(screen.getByLabelText('Quantity'), '0.125')
    await user.click(screen.getByRole('button', { name: 'Review operation' }))
    await user.click(screen.getByRole('button', { name: 'Confirm issue' }))
    expect(inventoryApi.issueStock).toHaveBeenCalledWith({ product_id: 5, quantity: '0.125' })
    expect(await screen.findByText(/ISSUE: 0\.125 \(0\.500 → 0\.375\)/)).not.toBeNull()
    await waitFor(() => expect(inventoryApi.getProductMovements).toHaveBeenCalledTimes(2))
    expect(screen.getAllByText('0.375 kg').length).toBeGreaterThan(0)
  })

  it('keeps an earlier balance refresh from overwriting the successful operation balance', async () => {
    const user = userEvent.setup()
    authApi.me.mockResolvedValue(identity('owner'))
    let resolveEarlierRefresh
    inventoryApi.getBalance
      .mockResolvedValueOnce({ quantity_on_hand: '0.000', unit: 'kg' })
      .mockImplementationOnce(() => new Promise((resolve) => { resolveEarlierRefresh = resolve }))
      .mockResolvedValueOnce({ quantity_on_hand: '10.000', unit: 'kg' })
    inventoryApi.receiveStock.mockResolvedValueOnce({
      balance: { product_id: 5, sku: 'SKU-5', name: 'Tea', unit: 'kg', quantity_on_hand: '10.000' },
      movement: { id: 20, movement_type: 'RECEIVE', quantity: '10.000', quantity_before: '0.000', quantity_after: '10.000' },
    })
    renderApp('/app/inventory/products/5')
    await screen.findByRole('heading', { name: 'Tea' })

    await user.click(screen.getByRole('button', { name: 'Refresh balance' }))
    await waitFor(() => expect(inventoryApi.getBalance).toHaveBeenCalledTimes(2))
    await user.type(screen.getByLabelText('Quantity'), '10.000')
    await user.click(screen.getByRole('button', { name: 'Review operation' }))
    await user.click(screen.getByRole('button', { name: 'Confirm receive' }))
    expect(await screen.findByText(/New balance: 10\.000 kg/)).not.toBeNull()
    await waitFor(() => expect(inventoryApi.getBalance).toHaveBeenCalledTimes(3))

    resolveEarlierRefresh({ quantity_on_hand: '1.000', unit: 'kg' })
    await waitFor(() => expect(screen.getAllByText('10.000 kg').length).toBeGreaterThan(0))
    expect(screen.queryByText('1.000 kg')).toBeNull()
  })

  it('does not apply an outstanding balance refresh after product details unmount', async () => {
    const user = userEvent.setup()
    authApi.me.mockResolvedValue(identity('owner'))
    let resolveRefresh
    inventoryApi.getBalance
      .mockResolvedValueOnce({ quantity_on_hand: '0.000', unit: 'kg' })
      .mockImplementationOnce(() => new Promise((resolve) => { resolveRefresh = resolve }))
    const view = renderApp('/app/inventory/products/5')
    await screen.findByRole('heading', { name: 'Tea' })
    await user.click(screen.getByRole('button', { name: 'Refresh balance' }))
    await waitFor(() => expect(inventoryApi.getBalance).toHaveBeenCalledTimes(2))

    view.unmount()
    resolveRefresh({ quantity_on_hand: '8.000', unit: 'kg' })
    await Promise.resolve()
    await Promise.resolve()
    expect(inventoryApi.getBalance).toHaveBeenCalledTimes(2)
  })

  it('requires an adjustment reason, accepts a zero target and renders a no-change response', async () => {
    const user = userEvent.setup()
    authApi.me.mockResolvedValue(identity('owner'))
    inventoryApi.adjustStock.mockResolvedValueOnce({
      balance: { product_id: 5, sku: 'SKU-5', name: 'Tea', unit: 'kg', quantity_on_hand: '0.000' },
      movement: null,
    })
    renderApp('/app/inventory/products/5')
    await screen.findByRole('heading', { name: 'Tea' })
    await user.selectOptions(screen.getByLabelText('Stock operation'), 'adjustment')
    await user.type(screen.getByLabelText('Target balance'), '0.000')
    await user.click(screen.getByRole('button', { name: 'Review operation' }))
    await waitFor(() => expect(screen.getAllByText(/A reason is required/).length).toBeGreaterThanOrEqual(2))
    const reason = screen.getByLabelText('Reason')
    expect(reason.getAttribute('aria-invalid')).toBe('true')
    expect(reason.getAttribute('aria-describedby')).toBe('stock-5-reason-error')
    expect(document.activeElement).toBe(reason)
    expect(inventoryApi.adjustStock).not.toHaveBeenCalled()
    await user.type(screen.getByLabelText('Reason'), 'Count confirmed')
    expect(reason.getAttribute('aria-invalid')).toBeNull()
    await user.click(screen.getByRole('button', { name: 'Review operation' }))
    expect(await screen.findByRole('heading', { name: 'Review before confirmation' })).not.toBeNull()
    await user.click(screen.getByRole('button', { name: 'Confirm adjustment' }))
    expect(inventoryApi.adjustStock).toHaveBeenCalledWith({
      product_id: 5, target_quantity: '0.000', reason: 'Count confirmed',
    })
    expect(await screen.findByText(/no movement was recorded/)).not.toBeNull()
    await waitFor(() => expect(inventoryApi.getProductMovements).toHaveBeenCalledTimes(2))
  })

  it('records an adjustment to a new target balance using the backend movement result', async () => {
    const user = userEvent.setup()
    authApi.me.mockResolvedValue(identity('owner'))
    inventoryApi.adjustStock.mockResolvedValueOnce({
      balance: { product_id: 5, sku: 'SKU-5', name: 'Tea', unit: 'kg', quantity_on_hand: '3.250' },
      movement: { id: 12, movement_type: 'ADJUSTMENT', quantity: '3.250', quantity_before: '0.000', quantity_after: '3.250' },
    })
    renderApp('/app/inventory/products/5')
    await screen.findByRole('heading', { name: 'Tea' })
    await user.selectOptions(screen.getByLabelText('Stock operation'), 'adjustment')
    await user.type(screen.getByLabelText('Target balance'), '3.250')
    await user.type(screen.getByLabelText('Reason'), 'Opening count')
    await user.click(screen.getByRole('button', { name: 'Review operation' }))
    await user.click(screen.getByRole('button', { name: 'Confirm adjustment' }))
    expect(inventoryApi.adjustStock).toHaveBeenCalledWith({
      product_id: 5, target_quantity: '3.250', reason: 'Opening count',
    })
    expect(await screen.findByText(/ADJUSTMENT: 3\.250 \(0\.000 → 3\.250\)/)).not.toBeNull()
    await waitFor(() => expect(inventoryApi.getProductMovements).toHaveBeenCalledTimes(2))
  })

  it('prevents duplicate submissions while a stock operation is pending', async () => {
    const user = userEvent.setup()
    authApi.me.mockResolvedValue(identity('owner'))
    let resolveReceive
    inventoryApi.receiveStock.mockReturnValue(new Promise((resolve) => { resolveReceive = resolve }))
    renderApp('/app/inventory/products/5')
    await screen.findByRole('heading', { name: 'Tea' })
    await user.type(screen.getByLabelText('Quantity'), '1.000')
    await user.click(screen.getByRole('button', { name: 'Review operation' }))
    await user.click(screen.getByRole('button', { name: 'Confirm receive' }))
    expect(await screen.findByRole('button', { name: 'Submitting…' })).toHaveProperty('disabled', true)
    expect(inventoryApi.receiveStock).toHaveBeenCalledTimes(1)
    resolveReceive({
      balance: { product_id: 5, sku: 'SKU-5', name: 'Tea', unit: 'kg', quantity_on_hand: '1.000' },
      movement: { movement_type: 'RECEIVE', quantity: '1.000', quantity_before: '0.000', quantity_after: '1.000' },
    })
    expect(await screen.findByText(/New balance: 1\.000 kg/)).not.toBeNull()
  })

  it('distinguishes server validation and network errors from confirmed operations', async () => {
    const user = userEvent.setup()
    authApi.me.mockResolvedValue(identity('owner'))
    inventoryApi.getBalance.mockResolvedValue({
      product_id: 5, sku: 'SKU-5', name: 'Tea', unit: 'kg', quantity_on_hand: '0.000',
    })
    inventoryApi.receiveStock
      .mockRejectedValueOnce(new ApiError(422, 'quantity: Quantity must be positive.'))
      .mockRejectedValueOnce(new ApiError(null, 'StockWise could not be reached; the operation outcome is uncertain.', 'uncertain'))
    renderApp('/app/inventory/products/5')
    await screen.findByRole('heading', { name: 'Tea' })
    await user.type(screen.getByLabelText('Quantity'), '1.000')
    await user.click(screen.getByRole('button', { name: 'Review operation' }))
    await user.click(screen.getByRole('button', { name: 'Confirm receive' }))
    expect(await screen.findByText(/server rejected the operation/)).not.toBeNull()
    expect(screen.getByLabelText('Quantity').getAttribute('aria-invalid')).toBe('true')
    expect(screen.getByLabelText('Quantity').getAttribute('aria-describedby')).toBe('stock-5-quantity-error')
    expect(document.getElementById('stock-5-quantity-error').textContent).toMatch(/Quantity must be positive/)
    await user.click(screen.getByRole('button', { name: 'Review operation' }))
    await user.click(screen.getByRole('button', { name: 'Confirm receive' }))
    expect(await screen.findByText(/may already have been processed.*Do not submit it again immediately.*Refresh the product balance and movement history/)).not.toBeNull()
    expect(screen.getByRole('button', { name: 'Confirm receive' }).disabled).toBe(true)
    expect(inventoryApi.receiveStock).toHaveBeenCalledTimes(2)
    expect(inventoryApi.getBalance).toHaveBeenCalledTimes(1)

    await user.click(screen.getByRole('button', { name: 'Refresh balance and movement history' }))
    expect(await screen.findByText(/Balance and movement history were refreshed/)).not.toBeNull()
    expect(inventoryApi.getBalance).toHaveBeenCalledTimes(2)
    expect(inventoryApi.getProductMovements).toHaveBeenCalledTimes(2)
    expect(screen.getByRole('button', { name: 'Confirm receive' }).disabled).toBe(false)
    expect(inventoryApi.receiveStock).toHaveBeenCalledTimes(2)
  })

  it('keeps an uncertain product locked through repeated navigation without retrying the POST', async () => {
    const user = userEvent.setup()
    useTwoProductCatalogue()
    await markTeaUnresolved(user)

    for (let visit = 0; visit < 2; visit += 1) {
      await user.click(screen.getByRole('link', { name: /Back to catalogue/ }))
      await user.click(await screen.findByRole('link', { name: 'Tea' }))
      expect(await screen.findByRole('heading', { name: 'Tea' })).not.toBeNull()
      expect(screen.getByLabelText('Stock operation').disabled).toBe(true)
      expect(screen.getByRole('button', { name: 'Review operation' }).disabled).toBe(true)
    }
    expect(inventoryApi.receiveStock).toHaveBeenCalledTimes(1)
  })

  it('persists an uncertain product id and restores the guard after an app remount', async () => {
    const user = userEvent.setup()
    await markTeaUnresolved(user)
    expect(JSON.parse(localStorage.getItem('stockwise.inventory.operations.v1')).operations).toMatchObject([
      { productId: '5', status: 'uncertain' },
    ])

    cleanup()
    authApi.me.mockResolvedValue(identity('owner'))
    renderApp('/app/inventory/products/5')
    expect(await screen.findByRole('heading', { name: 'Tea' })).not.toBeNull()
    expect(screen.getByLabelText('Stock operation').disabled).toBe(true)
    expect(screen.getByRole('button', { name: 'Review operation' }).disabled).toBe(true)
    expect(inventoryApi.receiveStock).toHaveBeenCalledTimes(1)
  })

  it('updates a tab when another tab writes a shared product reservation', async () => {
    authApi.me.mockResolvedValue(identity('owner'))
    const user = userEvent.setup()
    renderApp('/app/inventory/products/5')
    await screen.findByRole('heading', { name: 'Tea' })
    localStorage.setItem('stockwise.inventory.operations.v1', JSON.stringify({
      version: 1,
      operations: [{ productId: '5', operationId: 'other-tab-operation', status: 'pending' }],
    }))
    window.dispatchEvent(new StorageEvent('storage', {
      key: 'stockwise.inventory.operations.v1',
      newValue: localStorage.getItem('stockwise.inventory.operations.v1'),
    }))
    await waitFor(() => expect(screen.getByLabelText('Stock operation').disabled).toBe(true))
    expect(await screen.findByText(/submitting in another tab, or that tab closed/i)).not.toBeNull()
    await user.type(screen.getByLabelText('Quantity'), '1.000')
    expect(inventoryApi.receiveStock).not.toHaveBeenCalled()
  })

  it('restores multiple unresolved products independently and clears only the reconciled id', async () => {
    useTwoProductCatalogue()
    sessionStorage.setItem('stockwise.inventory.unresolved-products.v1', '["5","6"]')
    authApi.me.mockResolvedValue(identity('owner'))
    const user = userEvent.setup()
    renderApp('/app/inventory/products/5')
    expect(await screen.findByRole('heading', { name: 'Tea' })).not.toBeNull()
    await user.click(screen.getByRole('button', { name: 'Refresh balance and movement history' }))
    expect(await screen.findByText(/Balance and movement history were refreshed/)).not.toBeNull()
    expect(sessionStorage.getItem('stockwise.inventory.unresolved-products.v1')).toBe('["6"]')
    expect(JSON.parse(localStorage.getItem('stockwise.inventory.operations.v1')).operations).toMatchObject([
      { productId: '6', status: 'uncertain' },
    ])
    expect(screen.getByLabelText('Stock operation').disabled).toBe(false)

    await user.click(screen.getByRole('link', { name: /Back to catalogue/ }))
    await user.click(await screen.findByRole('link', { name: 'Flour' }))
    expect(await screen.findByRole('heading', { name: 'Flour' })).not.toBeNull()
    expect(screen.getByLabelText('Stock operation').disabled).toBe(true)
  })

  it('keeps the persisted guard when either reconciliation request fails', async () => {
    const user = userEvent.setup()
    await markTeaUnresolved(user)
    inventoryApi.getProductMovements.mockRejectedValueOnce(new ApiError(503, 'History unavailable.'))
    await user.click(screen.getByRole('button', { name: 'Refresh balance and movement history' }))
    expect(await screen.findByText(/remains locked/i)).not.toBeNull()
    expect(JSON.parse(localStorage.getItem('stockwise.inventory.operations.v1')).operations).toMatchObject([
      { productId: '5', status: 'uncertain' },
    ])
    expect(screen.getByRole('button', { name: 'Confirm receive' }).disabled).toBe(true)
  })

  it('fails closed on malformed persisted data before exposing stock controls', async () => {
    sessionStorage.setItem('stockwise.inventory.unresolved-products.v1', '{bad json')
    authApi.me.mockResolvedValue(identity('owner'))
    renderApp('/app/inventory/products/5')
    expect(await screen.findByRole('heading', { name: 'Tea' })).not.toBeNull()
    expect(await screen.findByText(/could not be safely restored/i)).not.toBeNull()
    expect(screen.getByLabelText('Stock operation').disabled).toBe(true)
  })

  it('fails closed when session storage cannot be read', async () => {
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => { throw new Error('storage denied') })
    authApi.me.mockResolvedValue(identity('owner'))
    renderApp('/app/inventory/products/5')
    expect(await screen.findByRole('heading', { name: 'Tea' })).not.toBeNull()
    expect(await screen.findByText(/could not be safely restored/i)).not.toBeNull()
    expect(screen.getByLabelText('Stock operation').disabled).toBe(true)
  })

  it('fails closed without sending a POST when Web Locks are unavailable', async () => {
    delete navigator.locks
    authApi.me.mockResolvedValue(identity('owner'))
    renderApp('/app/inventory/products/5')
    await screen.findByRole('heading', { name: 'Tea' })
    expect(await screen.findByText(/coordination is unavailable/i)).not.toBeNull()
    expect(screen.getByRole('button', { name: 'Review operation' }).disabled).toBe(true)
    expect(inventoryApi.receiveStock).not.toHaveBeenCalled()
  })

  it('fails closed if cross-tab storage-event monitoring cannot be installed', async () => {
    const addEventListener = window.addEventListener.bind(window)
    vi.spyOn(window, 'addEventListener').mockImplementation((type, ...args) => {
      if (type === 'storage') throw new Error('storage events unavailable')
      return addEventListener(type, ...args)
    })
    authApi.me.mockResolvedValue(identity('owner'))
    renderApp('/app/inventory/products/5')
    await screen.findByRole('heading', { name: 'Tea' })
    expect(await screen.findByText(/coordination is unavailable/i)).not.toBeNull()
    expect(screen.getByRole('button', { name: 'Review operation' }).disabled).toBe(true)
    expect(inventoryApi.receiveStock).not.toHaveBeenCalled()
  })

  it('records a new persisted marker after a later uncertain operation for the same product', async () => {
    const user = userEvent.setup()
    inventoryApi.getBalance.mockResolvedValue({
      product_id: 5, sku: 'SKU-5', name: 'Tea', unit: 'kg', quantity_on_hand: '0.000',
    })
    await markTeaUnresolved(user)
    await user.click(screen.getByRole('button', { name: 'Refresh balance and movement history' }))
    expect(await screen.findByText(/Balance and movement history were refreshed/)).not.toBeNull()
    inventoryApi.receiveStock.mockRejectedValueOnce(new ApiError(null, 'Second uncertain result.', 'uncertain'))
    await user.click(screen.getByRole('button', { name: 'Back to edit' }))
    await user.clear(screen.getByLabelText('Quantity'))
    await user.type(screen.getByLabelText('Quantity'), '2.000')
    await user.click(screen.getByRole('button', { name: 'Review operation' }))
    await user.click(screen.getByRole('button', { name: 'Confirm receive' }))
    expect(await screen.findByText(/may already have been processed/)).not.toBeNull()
    expect(JSON.parse(localStorage.getItem('stockwise.inventory.operations.v1')).operations).toMatchObject([
      { productId: '5', status: 'uncertain' },
    ])
    expect(inventoryApi.receiveStock).toHaveBeenCalledTimes(2)
  })

  it('keeps unresolved state per product so other products stay usable', async () => {
    const user = userEvent.setup()
    useTwoProductCatalogue()
    await markTeaUnresolved(user)

    await user.click(screen.getByRole('link', { name: /Back to catalogue/ }))
    await user.click(await screen.findByRole('link', { name: 'Flour' }))
    expect(await screen.findByRole('heading', { name: 'Flour' })).not.toBeNull()
    expect(screen.getByLabelText('Stock operation').disabled).toBe(false)

    await user.click(screen.getByRole('link', { name: /Back to catalogue/ }))
    await user.click(await screen.findByRole('link', { name: 'Tea' }))
    expect(await screen.findByRole('heading', { name: 'Tea' })).not.toBeNull()
    expect(screen.getByLabelText('Stock operation').disabled).toBe(true)
    expect(inventoryApi.receiveStock).toHaveBeenCalledTimes(1)
  })

  it('does not clear unresolved state after a balance-only refresh', async () => {
    const user = userEvent.setup()
    await markTeaUnresolved(user)

    await user.click(screen.getByRole('button', { name: 'Refresh balance' }))
    await waitFor(() => expect(inventoryApi.getBalance).toHaveBeenCalledTimes(2))
    expect(screen.getByRole('button', { name: 'Confirm receive' }).disabled).toBe(true)
    expect(screen.getByRole('button', { name: 'Refresh balance and movement history' })).not.toBeNull()
    expect(inventoryApi.receiveStock).toHaveBeenCalledTimes(1)
  })

  it('does not clear unresolved state after movement history alone refreshes on return', async () => {
    const user = userEvent.setup()
    useTwoProductCatalogue()
    await markTeaUnresolved(user)
    await user.click(screen.getByRole('link', { name: /Back to catalogue/ }))
    inventoryApi.getProductMovements.mockRejectedValueOnce(new ApiError(503, 'History unavailable.'))
    await user.click(await screen.findByRole('link', { name: 'Tea' }))
    expect(await screen.findByRole('heading', { name: 'Tea' })).not.toBeNull()
    expect(await screen.findByRole('button', { name: 'Try again' })).not.toBeNull()
    expect(screen.getByLabelText('Stock operation').disabled).toBe(true)

    await user.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByRole('heading', { name: 'No movements recorded' })).not.toBeNull()
    expect(screen.getByLabelText('Stock operation').disabled).toBe(true)
    expect(inventoryApi.receiveStock).toHaveBeenCalledTimes(1)
  })

  it.each(['balance', 'movement history'])('keeps a product unresolved when reconciliation %s refresh fails', async (failedRequest) => {
    const user = userEvent.setup()
    await markTeaUnresolved(user)
    if (failedRequest === 'balance') {
      inventoryApi.getBalance.mockRejectedValueOnce(new ApiError(503, 'Balance unavailable.'))
    } else {
      inventoryApi.getProductMovements.mockRejectedValueOnce(new ApiError(503, 'History unavailable.'))
    }

    await user.click(screen.getByRole('button', { name: 'Refresh balance and movement history' }))
    expect(await screen.findByText(/could not both be refreshed.*remains locked/i)).not.toBeNull()
    expect(screen.getByRole('button', { name: 'Confirm receive' }).disabled).toBe(true)
    expect(screen.getByRole('button', { name: 'Refresh balance and movement history' }).disabled).toBe(false)
    expect(inventoryApi.receiveStock).toHaveBeenCalledTimes(1)
  })

  it('clears unresolved state only after both reconciliation reads succeed and applies their data', async () => {
    const user = userEvent.setup()
    await markTeaUnresolved(user)
    inventoryApi.getBalance.mockResolvedValueOnce({
      product_id: 5, sku: 'SKU-5', name: 'Tea', unit: 'kg', quantity_on_hand: '9.125',
    })
    inventoryApi.getProductMovements.mockResolvedValueOnce({
      items: [{
        id: 30, product_id: 5, movement_type: 'RECEIVE', quantity: '1.125',
        quantity_before: '8.000', quantity_after: '9.125', reason: 'Verified',
        reference: 'REF-30', created_at: '2026-12-08T12:00:00',
      }],
      total: 1, page: 1, page_size: 20, total_pages: 1,
      has_next: false, has_previous: false,
    })

    await user.click(screen.getByRole('button', { name: 'Refresh balance and movement history' }))
    expect(await screen.findByText('Verified')).not.toBeNull()
    expect(screen.getAllByText('9.125 kg').length).toBeGreaterThan(0)
    expect(screen.getByRole('button', { name: 'Confirm receive' }).disabled).toBe(false)
    expect(inventoryApi.receiveStock).toHaveBeenCalledTimes(1)
  })

  it('prevents overlapping reconciliation and keeps the guard until both reads finish', async () => {
    const user = userEvent.setup()
    useTwoProductCatalogue()
    await markTeaUnresolved(user)
    let resolveBalance
    let resolveMovements
    inventoryApi.getBalance.mockReturnValueOnce(new Promise((resolve) => { resolveBalance = resolve }))
    inventoryApi.getProductMovements.mockReturnValueOnce(new Promise((resolve) => { resolveMovements = resolve }))

    await user.click(screen.getByRole('button', { name: 'Refresh balance and movement history' }))
    const refreshButton = await screen.findByRole('button', { name: 'Refreshing balance and history…' })
    expect(refreshButton.disabled).toBe(true)
    expect(inventoryApi.getBalance).toHaveBeenCalledTimes(2)
    expect(inventoryApi.getProductMovements).toHaveBeenCalledTimes(2)
    expect(screen.getByRole('button', { name: 'Confirm receive' }).disabled).toBe(true)

    await user.click(screen.getByRole('link', { name: /Back to catalogue/ }))
    await user.click(await screen.findByRole('link', { name: 'Tea' }))
    expect(await screen.findByRole('heading', { name: 'Tea' })).not.toBeNull()
    expect(screen.getByLabelText('Stock operation').disabled).toBe(true)
    expect(screen.getByRole('button', { name: 'Refreshing balance and history…' }).disabled).toBe(true)
    expect(inventoryApi.getBalance).toHaveBeenCalledTimes(5)
    expect(inventoryApi.getProductMovements).toHaveBeenCalledTimes(3)

    resolveBalance({
      product_id: 5, sku: 'SKU-5', name: 'Tea', unit: 'kg', quantity_on_hand: '2.000',
    })
    await Promise.resolve()
    expect(screen.getByLabelText('Stock operation').disabled).toBe(true)
    resolveMovements({
      items: [], total: 0, page: 1, page_size: 20, total_pages: 0,
      has_next: false, has_previous: false,
    })
    expect(await screen.findByRole('heading', { name: 'No movements recorded' })).not.toBeNull()
    expect(screen.getByLabelText('Stock operation').disabled).toBe(false)
  })

  it('keeps reconciliation locked until both requests settle after one has failed', async () => {
    const user = userEvent.setup()
    await markTeaUnresolved(user)
    let resolveMovements
    inventoryApi.getBalance.mockRejectedValueOnce(new ApiError(503, 'Balance unavailable.'))
    inventoryApi.getProductMovements.mockReturnValueOnce(new Promise((resolve) => { resolveMovements = resolve }))

    await user.click(screen.getByRole('button', { name: 'Refresh balance and movement history' }))
    const refreshButton = await screen.findByRole('button', { name: 'Refreshing balance and history…' })
    expect(refreshButton.disabled).toBe(true)
    expect(screen.getByRole('button', { name: 'Confirm receive' }).disabled).toBe(true)
    expect(inventoryApi.getBalance).toHaveBeenCalledTimes(2)
    expect(inventoryApi.getProductMovements).toHaveBeenCalledTimes(2)

    resolveMovements({
      items: [], total: 0, page: 1, page_size: 20, total_pages: 0,
      has_next: false, has_previous: false,
    })
    expect(await screen.findByText(/could not both be refreshed.*remains locked/i)).not.toBeNull()
    expect(screen.getByRole('button', { name: 'Refresh balance and movement history' }).disabled).toBe(false)
    expect(screen.getByRole('button', { name: 'Confirm receive' }).disabled).toBe(true)
  })

  it('handles an expired session during stock confirmation', async () => {
    const user = userEvent.setup()
    sessionStorage.clear()
    authApi.me.mockResolvedValue(identity('owner'))
    inventoryApi.receiveStock.mockRejectedValueOnce(new ApiError(401, 'Authentication is required.'))
    renderApp('/app/inventory/products/5')
    await screen.findByRole('heading', { name: 'Tea' })
    await user.type(screen.getByLabelText('Quantity'), '1.000')
    await user.click(screen.getByRole('button', { name: 'Review operation' }))
    await user.click(screen.getByRole('button', { name: 'Confirm receive' }))
    expect(await screen.findByText(/Your session expired/)).not.toBeNull()
    window.dispatchEvent(new Event(SESSION_EXPIRED_EVENT))
    expect(await screen.findByRole('heading', { name: 'Welcome back' })).not.toBeNull()
    expect(inventoryApi.getBalance).toHaveBeenCalledTimes(1)
  })

  it('paginates movement history using backend page metadata', async () => {
    const user = userEvent.setup()
    authApi.me.mockResolvedValue(identity('staff'))
    inventoryApi.getProductMovements
      .mockResolvedValueOnce({
        items: [{
          id: 2, product_id: 5, movement_type: 'RECEIVE', quantity: '1.000',
          quantity_before: '0.000', quantity_after: '1.000', reason: null,
          reference: null, created_at: '2026-12-08T10:00:00',
        }],
        total: 21, page: 1, page_size: 20, total_pages: 2, has_next: true, has_previous: false,
      })
      .mockResolvedValue({
        items: [{
          id: 1, product_id: 5, movement_type: 'ISSUE', quantity: '0.250',
          quantity_before: '1.000', quantity_after: '0.750', reason: 'Sale',
          reference: null, created_at: '2026-12-08T09:00:00',
        }],
        total: 21, page: 2, page_size: 20, total_pages: 2, has_next: false, has_previous: true,
      })
    renderApp('/app/inventory/products/5')

    await screen.findByText('Page 1 of 2')
    await user.click(screen.getByRole('button', { name: 'Next' }))
    expect(await screen.findByText('Page 2 of 2')).not.toBeNull()
    expect(screen.getByText('Sale')).not.toBeNull()
    expect(inventoryApi.getProductMovements).toHaveBeenLastCalledWith('5', {
      page: 2, page_size: 20, signal: expect.any(AbortSignal),
    })
  })

  it('handles missing products and an empty movement history', async () => {
    authApi.me.mockResolvedValue(identity('owner'))
    inventoryApi.getProduct.mockRejectedValue(new ApiError(404, 'Product not found.'))
    renderApp('/app/inventory/products/999')

    expect(await screen.findByRole('heading', { name: 'Product unavailable' })).not.toBeNull()
    expect(screen.getByRole('alert').textContent).toContain('This product could not be found.')
  })

  it('shows inactive product status and an empty movement history', async () => {
    authApi.me.mockResolvedValue(identity('owner'))
    inventoryApi.getProduct.mockResolvedValue({
      id: 5, sku: 'SKU-5', name: 'Archived tea', description: null, category: null,
      unit: 'kg', cost_price: '1.00', selling_price: '2.00', reorder_level: 0,
      safety_stock: 0, lead_time_days: 0, is_active: false,
    })
    inventoryApi.getProductMovements.mockResolvedValue({
      items: [], total: 0, page: 1, page_size: 20, total_pages: 0,
      has_next: false, has_previous: false,
    })
    renderApp('/app/inventory/products/5')

    expect(await screen.findByRole('heading', { name: 'Archived tea' })).not.toBeNull()
    expect(screen.getByText('Inactive')).not.toBeNull()
    expect(await screen.findByRole('heading', { name: 'No movements recorded' })).not.toBeNull()
  })

  it('shows movement API errors with a retry action', async () => {
    const user = userEvent.setup()
    authApi.me.mockResolvedValue(identity('staff'))
    inventoryApi.getProductMovements.mockRejectedValueOnce(new ApiError(503, 'Server error.'))
    renderApp('/app/inventory/products/5')

    expect(await screen.findByText('Movement history is temporarily unavailable. Please try again.')).not.toBeNull()
    await user.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByRole('heading', { name: 'No movements recorded' })).not.toBeNull()
  })

  it('shows product and movement API errors and handles session expiry', async () => {
    authApi.me.mockResolvedValue(identity('staff'))
    inventoryApi.getProduct.mockRejectedValue(new ApiError(503, 'Server error.'))
    renderApp('/app/inventory/products/5')
    expect(await screen.findByText('StockWise is temporarily unavailable. Please try again.')).not.toBeNull()

    window.dispatchEvent(new Event(SESSION_EXPIRED_EVENT))
    expect(await screen.findByText('Your session has expired. Please sign in again.')).not.toBeNull()
    expect(await screen.findByRole('heading', { name: 'Welcome back' })).not.toBeNull()
  })

  it('signs in an owner and does not persist credentials or session tokens', async () => {
    const user = userEvent.setup()
    const storageWrite = vi.spyOn(Storage.prototype, 'setItem')
    authApi.login.mockResolvedValue(identity('owner'))
    renderApp('/login')

    await user.type(await screen.findByLabelText('Email address'), 'owner@example.com')
    await user.type(await screen.findByLabelText('Password'), 'owner password')
    await user.click(screen.getByRole('button', { name: 'Sign in' }))

    expect(await screen.findByRole('heading', { name: 'Inventory overview' })).not.toBeNull()
    expect(authApi.login).toHaveBeenCalledWith({
      email: 'owner@example.com',
      password: 'owner password',
    })
    expect(storageWrite).not.toHaveBeenCalled()
    expect(localStorage.length).toBe(0)
    expect(sessionStorage.length).toBe(0)
  })

  it('shows the backend login error without authenticating', async () => {
    const user = userEvent.setup()
    authApi.login.mockRejectedValue(
      new ApiError(401, 'Email or password is incorrect.'),
    )
    renderApp('/login')

    await user.type(await screen.findByLabelText('Email address'), 'owner@example.com')
    await user.type(await screen.findByLabelText('Password'), 'wrong password')
    await user.click(screen.getByRole('button', { name: 'Sign in' }))

    expect(await screen.findByRole('alert')).toHaveProperty(
      'textContent',
      'Email or password is incorrect.',
    )
    expect(screen.queryByRole('navigation')).toBeNull()
  })

  it.each(['owner', 'staff'])('restores a %s session with the shared business navigation', async (role) => {
    authApi.me.mockResolvedValue(identity(role))
    renderApp('/app')

    for (const label of ['Overview', 'Reorder', 'Inventory', 'Sales']) {
      expect(await screen.findByRole('link', { name: label })).not.toBeNull()
    }
    expect(screen.getByText(`${role}@example.com`)).not.toBeNull()
  })

  it('redirects protected routes to login when the session is missing', async () => {
    renderApp('/app/owner')

    expect(await screen.findByRole('heading', { name: 'Welcome back' })).not.toBeNull()
    expect(screen.queryByRole('navigation')).toBeNull()
  })

  it('prevents staff from opening the owner workspace directly', async () => {
    authApi.me.mockResolvedValue(identity('staff'))
    renderApp('/app/owner')

    expect(await screen.findByRole('heading', { name: 'Inventory overview' })).not.toBeNull()
    expect(screen.queryByRole('link', { name: 'Owner workspace' })).toBeNull()
  })

  it('clears authentication after logout', async () => {
    const user = userEvent.setup()
    authApi.me.mockResolvedValue(identity('owner'))
    authApi.logout.mockResolvedValue(null)
    renderApp('/app')

    await user.click(await screen.findByRole('button', { name: 'Sign out' }))

    expect(await screen.findByRole('heading', { name: 'Welcome back' })).not.toBeNull()
    expect(screen.getByText('You have been signed out.')).not.toBeNull()
  })

  it('treats a 401 after an authenticated session as expiry', async () => {
    const user = userEvent.setup()
    authApi.me
      .mockResolvedValueOnce(identity('owner'))
      .mockRejectedValueOnce(new ApiError(401, 'Authentication is required.'))
    renderApp('/app')

    await user.click(await screen.findByRole('button', { name: 'Recheck session' }))

    expect(
      await screen.findByText('Your session has expired. Please sign in again.'),
    ).not.toBeNull()
    expect(screen.getByRole('heading', { name: 'Welcome back' })).not.toBeNull()
  })

  it('clears protected access when the API client reports session expiry', async () => {
    const user = userEvent.setup()
    authApi.me.mockResolvedValue(identity('owner'))
    renderApp('/app')

    await user.click(await screen.findByRole('button', { name: 'Expire session' }))

    expect(
      await screen.findByText('Your session has expired. Please sign in again.'),
    ).not.toBeNull()
    expect(screen.getByRole('heading', { name: 'Welcome back' })).not.toBeNull()
  })

  it('shows network failures distinctly and allows session restoration retry', async () => {
    const user = userEvent.setup()
    authApi.me
      .mockRejectedValueOnce(
        new ApiError(null, 'Unable to reach StockWise. Check your connection.', 'network'),
      )
      .mockResolvedValueOnce(identity('staff'))
    renderApp('/app')

    expect(await screen.findByRole('heading', { name: 'Unable to connect' })).not.toBeNull()
    await user.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByRole('link', { name: 'Reorder' })).not.toBeNull()
  })

  it('does not interpret an unrelated 403 as an expired session', async () => {
    authApi.me.mockRejectedValue(
      new ApiError(403, 'Owner access is required.'),
    )
    renderApp('/app')

    expect(await screen.findByRole('heading', { name: 'Access denied' })).not.toBeNull()
    expect(screen.queryByRole('heading', { name: 'Welcome back' })).toBeNull()
  })

  it('restores a temporary-password session and submits the verified password contract', async () => {
    const user = userEvent.setup()
    authApi.login.mockResolvedValue(identity('staff', true))
    authApi.changePassword.mockResolvedValue(null)
    renderApp('/login')

    await user.type(await screen.findByLabelText('Email address'), 'staff@example.com')
    await user.type(await screen.findByLabelText('Password'), 'temporary password')
    await user.click(screen.getByRole('button', { name: 'Sign in' }))

    expect(await screen.findByRole('heading', { name: 'Set a new password' })).not.toBeNull()
    await user.type(screen.getByLabelText('Current password'), 'temporary password')
    await user.type(screen.getByLabelText('New password'), 'new secure password')
    await user.type(screen.getByLabelText('Confirm new password'), 'new secure password')
    await user.click(screen.getByRole('button', { name: 'Update password' }))

    expect(authApi.changePassword).toHaveBeenCalledWith({
      current_password: 'temporary password',
      new_password: 'new secure password',
      confirmation: 'new secure password',
    })
    expect(await screen.findByText('Password updated. Sign in with your new password.')).not.toBeNull()
    expect(screen.getByRole('heading', { name: 'Welcome back' })).not.toBeNull()
  })

  it('requires role verification after a temporary-password 403 before showing the staff flow', async () => {
    const user = userEvent.setup()
    authApi.me.mockRejectedValue(
      new ApiError(
        403,
        'Password change required before normal application access.',
      ),
    )
    authApi.login.mockResolvedValue(identity('staff', true))
    renderApp('/app')

    expect(await screen.findByRole('heading', { name: 'Welcome back' })).not.toBeNull()
    expect(
      screen.getByText(
        'Sign in again to verify your account before changing a temporary password.',
      ),
    ).not.toBeNull()
    expect(screen.queryByLabelText('New password')).toBeNull()
    expect(authApi.changePassword).not.toHaveBeenCalled()

    await user.type(screen.getByLabelText('Email address'), 'staff@example.com')
    await user.type(screen.getByLabelText('Password'), 'temporary password')
    await user.click(screen.getByRole('button', { name: 'Sign in' }))

    expect(
      await screen.findByRole('heading', { name: 'Set a new password' }),
    ).not.toBeNull()
    expect(screen.getByLabelText('Current password')).not.toBeNull()
  })

  it('blocks an owner temporary-password state without calling the staff endpoint', async () => {
    const user = userEvent.setup()
    authApi.login.mockResolvedValue(identity('owner', true))
    renderApp('/login')

    await user.type(await screen.findByLabelText('Email address'), 'owner@example.com')
    await user.type(screen.getByLabelText('Password'), 'owner password')
    await user.click(screen.getByRole('button', { name: 'Sign in' }))

    expect(
      await screen.findByRole('heading', {
        name: 'Owner password change unavailable',
      }),
    ).not.toBeNull()
    expect(screen.queryByLabelText('Current password')).toBeNull()
    expect(screen.queryByRole('button', { name: 'Update password' })).toBeNull()
    expect(authApi.changePassword).not.toHaveBeenCalled()
  })

  it('keeps the password form for a wrong current password', async () => {
    const user = userEvent.setup()
    authApi.login.mockResolvedValue(identity('staff', true))
    authApi.changePassword.mockRejectedValue(
      new ApiError(401, 'Current password is incorrect.'),
    )
    renderApp('/login')

    await user.type(await screen.findByLabelText('Email address'), 'staff@example.com')
    await user.type(await screen.findByLabelText('Password'), 'temporary password')
    await user.click(screen.getByRole('button', { name: 'Sign in' }))
    await screen.findByRole('heading', { name: 'Set a new password' })
    await user.type(screen.getByLabelText('Current password'), 'wrong current')
    await user.type(screen.getByLabelText('New password'), 'new secure password')
    await user.type(screen.getByLabelText('Confirm new password'), 'new secure password')
    await user.click(screen.getByRole('button', { name: 'Update password' }))

    expect(await screen.findByRole('alert')).toHaveProperty(
      'textContent',
      'The current password is incorrect. Enter it again and retry.',
    )
    expect(screen.getByRole('heading', { name: 'Set a new password' })).not.toBeNull()
  })

  it('treats a password-change 401 for a missing session as session expiry', async () => {
    const user = userEvent.setup()
    authApi.login.mockResolvedValue(identity('staff', true))
    authApi.changePassword.mockRejectedValue(
      new ApiError(401, 'Authentication is required.'),
    )
    renderApp('/login')

    await user.type(await screen.findByLabelText('Email address'), 'staff@example.com')
    await user.type(await screen.findByLabelText('Password'), 'temporary password')
    await user.click(screen.getByRole('button', { name: 'Sign in' }))
    await screen.findByRole('heading', { name: 'Set a new password' })
    await user.type(screen.getByLabelText('Current password'), 'temporary password')
    await user.type(screen.getByLabelText('New password'), 'new secure password')
    await user.type(screen.getByLabelText('Confirm new password'), 'new secure password')
    await user.click(screen.getByRole('button', { name: 'Update password' }))

    expect(
      await screen.findByText('Your session has expired. Please sign in again.'),
    ).not.toBeNull()
    expect(screen.getByRole('heading', { name: 'Welcome back' })).not.toBeNull()
  })

  it('allows staff to read sales history but blocks the owner-only creation route', async () => {
    authApi.me.mockResolvedValue(identity('staff'))
    salesApi.listSales.mockResolvedValue(salesPageFixture([saleFixture()]))
    renderApp('/app/sales')

    expect(await screen.findByRole('heading', { name: 'Sales history' })).not.toBeNull()
    expect(await screen.findByText('LSL 25.00')).not.toBeNull()
    expect(screen.getByRole('link', { name: 'View details' })).not.toBeNull()
    expect(screen.queryByRole('link', { name: 'Record a sale' })).toBeNull()
    expect(salesApi.listSales).toHaveBeenCalledWith({
      page: 1,
      page_size: 20,
      signal: expect.any(AbortSignal),
    })

    cleanup()
    renderApp('/app/sales/new')
    expect(await screen.findByRole('heading', { name: 'Inventory overview' })).not.toBeNull()
    expect(salesApi.createSale).not.toHaveBeenCalled()
  })

  it.each([
    ['former owner now staff', { ...identity('staff'), user_id: 1 }],
    ['new owner', { ...identity('owner'), user_id: 3 }],
  ])('%s cannot replay or clear a sale bound to the previous owner', async (_label, currentUser) => {
    authApi.me.mockResolvedValue(currentUser)
    const savedMarker = savePendingSale(1)
    renderApp('/app/sales')

    expect(await screen.findByRole('heading', {
      name: 'Sale recovery requires the original owner',
    })).not.toBeNull()
    expect(screen.getByText(/cannot replay, clear, or take over this request/i)).not.toBeNull()
    expect(screen.queryByRole('button', { name: 'Replay this exact sale' })).toBeNull()
    expect(screen.queryByRole('button', { name: 'Clear local recovery block' })).toBeNull()
    expect(salesApi.createSale).not.toHaveBeenCalled()
    expect(localStorage.getItem(PENDING_SALE_STORAGE_KEY)).toBe(savedMarker)
  })

  it('requires an owner review and confirmation and sends only the actual sale payload', async () => {
    const user = userEvent.setup()
    authApi.me.mockResolvedValue(identity('owner'))
    inventoryApi.listProducts.mockResolvedValue({
      items: [{
        id: 5, sku: 'SKU-5', name: 'Tea', unit: 'kg', is_active: true,
        selling_price: '19.99',
      }],
      total: 1, page: 1, page_size: 100, total_pages: 1,
      has_next: false, has_previous: false,
    })
    renderApp('/app/sales/new')

    await user.selectOptions(await screen.findByLabelText('Active product'), '5')
    await user.type(screen.getByLabelText('Quantity'), '2.500')
    await user.type(screen.getByLabelText('Actual unit price (LSL)'), '10.00')
    await user.type(screen.getByLabelText('Reference (optional)'), 'Counter sale')
    await user.click(screen.getByRole('button', { name: 'Review sale' }))
    expect(await screen.findByRole('heading', { name: 'Review sale' })).not.toBeNull()
    expect(salesApi.createSale).not.toHaveBeenCalled()

    await user.click(screen.getByRole('button', { name: 'Confirm and record sale' }))
    await waitFor(() => expect(salesApi.createSale).toHaveBeenCalledTimes(1))
    const [payload, idempotencyKey] = salesApi.createSale.mock.calls[0]
    expect(payload).toEqual({
      items: [{ product_id: 5, quantity: '2.500', unit_price: '10.00' }],
      reference: 'Counter sale',
    })
    expect(payload).not.toHaveProperty('sold_at')
    expect(payload).not.toHaveProperty('actor_id')
    expect(idempotencyKey).toMatch(/^[A-Za-z0-9_-]{16,128}$/)
    expect(await screen.findByRole('heading', { name: 'Sale details' })).not.toBeNull()
  })

  it('associates sale validation errors with fields and focuses the first invalid field', async () => {
    const user = userEvent.setup()
    authApi.me.mockResolvedValue(identity('owner'))
    inventoryApi.listProducts.mockResolvedValue({
      items: [{
        id: 5, sku: 'SKU-5', name: 'Tea', unit: 'kg', is_active: true,
        selling_price: '19.99',
      }],
      total: 1, page: 1, page_size: 100, total_pages: 1,
      has_next: false, has_previous: false,
    })
    renderApp('/app/sales/new')

    await screen.findByLabelText('Active product')
    await user.click(screen.getByRole('button', { name: 'Review sale' }))
    const product = screen.getByLabelText('Active product')
    expect(product.getAttribute('aria-invalid')).toBe('true')
    expect(product.getAttribute('aria-describedby')).toBe('sale-product-1-error')
    expect(document.activeElement).toBe(product)
    expect(salesApi.createSale).not.toHaveBeenCalled()
  })

  it('rejects a lone decimal point as an actual unit price', async () => {
    const user = userEvent.setup()
    authApi.me.mockResolvedValue(identity('owner'))
    inventoryApi.listProducts.mockResolvedValue({
      items: [{
        id: 5, sku: 'SKU-5', name: 'Tea', unit: 'kg', is_active: true,
        selling_price: '19.99',
      }],
      total: 1, page: 1, page_size: 100, total_pages: 1,
      has_next: false, has_previous: false,
    })
    renderApp('/app/sales/new')

    await user.selectOptions(await screen.findByLabelText('Active product'), '5')
    await user.type(screen.getByLabelText('Quantity'), '1')
    await user.type(screen.getByLabelText('Actual unit price (LSL)'), '.')
    await user.click(screen.getByRole('button', { name: 'Review sale' }))
    expect(await screen.findByText(/Actual unit price must be a decimal value/)).not.toBeNull()
    expect(salesApi.createSale).not.toHaveBeenCalled()
  })

  it('paginates sales history from backend page metadata', async () => {
    const user = userEvent.setup()
    const firstPageItems = Array.from({ length: 20 }, (_, index) => ({
      ...saleFixture(),
      id: index + 1,
    }))
    const secondPageItem = { ...saleFixture(), id: 21 }
    salesApi.listSales
      .mockResolvedValueOnce({
        items: firstPageItems,
        total: 21,
        page: 1,
        page_size: 20,
        total_pages: 2,
        has_next: true,
        has_previous: false,
      })
      .mockResolvedValueOnce({
        items: [secondPageItem],
        total: 21,
        page: 2,
        page_size: 20,
        total_pages: 2,
        has_next: false,
        has_previous: true,
      })
    authApi.me.mockResolvedValue(identity('staff'))
    renderApp('/app/sales')

    expect(await screen.findByText(/Page 1 of 2/)).not.toBeNull()
    await user.click(screen.getByRole('button', { name: 'Next' }))
    expect(await screen.findByText(/Page 2 of 2/)).not.toBeNull()
    expect(screen.getByText('#21')).not.toBeNull()
    expect(salesApi.listSales).toHaveBeenLastCalledWith({
      page: 2,
      page_size: 20,
      signal: expect.any(AbortSignal),
    })
  })

  it('persists uncertain sales across remount and replays only the exact request on owner action', async () => {
    const user = userEvent.setup()
    authApi.me.mockResolvedValue(identity('owner'))
    inventoryApi.listProducts.mockResolvedValue({
      items: [{
        id: 5, sku: 'SKU-5', name: 'Tea', unit: 'kg', is_active: true,
        selling_price: '19.99',
      }],
      total: 1, page: 1, page_size: 100, total_pages: 1,
      has_next: false, has_previous: false,
    })
    salesApi.createSale
      .mockRejectedValueOnce(new ApiError(null, 'Connection failed.', 'network'))
      .mockResolvedValueOnce(saleFixture())
    renderApp('/app/sales/new')

    await user.selectOptions(await screen.findByLabelText('Active product'), '5')
    await user.type(screen.getByLabelText('Quantity'), '1.000')
    await user.type(screen.getByLabelText('Actual unit price (LSL)'), '10.00')
    await user.click(screen.getByRole('button', { name: 'Review sale' }))
    await user.click(screen.getByRole('button', { name: 'Confirm and record sale' }))
    expect(await screen.findByRole('heading', { name: 'Sale submission needs confirmation' })).not.toBeNull()
    expect(salesApi.createSale).toHaveBeenCalledTimes(1)
    const firstRequest = salesApi.createSale.mock.calls[0]

    cleanup()
    renderApp('/app/sales')
    expect(await screen.findByRole('heading', { name: 'Sale submission needs confirmation' })).not.toBeNull()
    expect(salesApi.createSale).toHaveBeenCalledTimes(1)
    await user.click(screen.getByRole('button', { name: 'Replay this exact sale' }))
    expect(await screen.findByRole('heading', { name: 'Sale details' })).not.toBeNull()
    expect(salesApi.createSale).toHaveBeenCalledTimes(2)
    expect(salesApi.createSale.mock.calls[1]).toEqual(firstRequest)
  })
})

describe('StockWise Stage B business workflows', () => {
  it('submits explicit zeros when the owner types them into blank threshold fields', async () => {
    const user = userEvent.setup()
    authApi.me.mockResolvedValue(identity('owner'))
    renderApp('/app/inventory/products/new')

    await user.type(await screen.findByLabelText('SKU'), 'ZERO-1')
    await user.type(screen.getByLabelText('Name'), 'Zero thresholds')
    await user.type(screen.getByLabelText('Unit'), 'kg')
    await user.type(screen.getByLabelText('Cost price'), '1.00')
    await user.type(screen.getByLabelText('Selling price'), '2.00')
    await user.type(screen.getByLabelText(/Reorder level/), '0')
    await user.type(screen.getByLabelText(/Safety stock/), '0')
    await user.type(screen.getByLabelText(/Lead time/), '0')
    await user.click(screen.getByRole('button', { name: 'Create product' }))

    await waitFor(() => expect(inventoryApi.createProduct).toHaveBeenCalledWith({
      sku: 'ZERO-1', name: 'Zero thresholds', description: null, category: null, unit: 'kg',
      cost_price: '1.00', selling_price: '2.00', reorder_level: 0,
      safety_stock: 0, lead_time_days: 0, is_active: true,
    }))
  })

  it('renders unconfigured thresholds blank and preserves them through an unrelated edit', async () => {
    const user = userEvent.setup()
    authApi.me.mockResolvedValue(identity('owner'))
    inventoryApi.getProduct.mockResolvedValue({
      id: 5, sku: 'SKU-5', name: 'Tea', description: null, category: null, unit: 'kg',
      cost_price: '14.25', selling_price: '19.99',
      reorder_level: null, safety_stock: null, lead_time_days: null,
      is_active: true, tracking_started_at: null, tracking_activated_by_user_id: null,
    })
    renderApp('/app/inventory/products/5/edit')

    await screen.findByDisplayValue('Tea')
    expect(screen.getByLabelText(/Reorder level/)).toHaveProperty('value', '')
    expect(screen.getByLabelText(/Safety stock/)).toHaveProperty('value', '')
    expect(screen.getByLabelText(/Lead time/)).toHaveProperty('value', '')

    await user.clear(screen.getByLabelText('Name'))
    await user.type(screen.getByLabelText('Name'), 'Renamed tea')
    await user.click(screen.getByRole('button', { name: 'Save changes' }))

    await waitFor(() => expect(inventoryApi.updateProduct).toHaveBeenCalledWith('5', { name: 'Renamed tea' }))
    expect(inventoryApi.updateProduct.mock.calls[0][1]).not.toHaveProperty('reorder_level')
    expect(inventoryApi.updateProduct.mock.calls[0][1]).not.toHaveProperty('safety_stock')
    expect(inventoryApi.updateProduct.mock.calls[0][1]).not.toHaveProperty('lead_time_days')
  })

  it('sends a threshold change only when the owner moves it between null and a value', async () => {
    const user = userEvent.setup()
    authApi.me.mockResolvedValue(identity('owner'))
    inventoryApi.getProduct.mockResolvedValue({
      id: 5, sku: 'SKU-5', name: 'Tea', description: null, category: null, unit: 'kg',
      cost_price: '14.25', selling_price: '19.99',
      reorder_level: null, safety_stock: 4, lead_time_days: 2,
      is_active: true, tracking_started_at: null, tracking_activated_by_user_id: null,
    })
    renderApp('/app/inventory/products/5/edit')

    await screen.findByDisplayValue('Tea')
    expect(screen.getByLabelText(/Safety stock/)).toHaveProperty('value', '4')

    await user.type(screen.getByLabelText(/Reorder level/), '6')
    await user.click(screen.getByRole('button', { name: 'Save changes' }))

    await waitFor(() => expect(inventoryApi.updateProduct).toHaveBeenCalledWith('5', { reorder_level: 6 }))
  })

  it('lets an owner activate tracking once with confirmation and shows the server state', async () => {
    const user = userEvent.setup()
    authApi.me.mockResolvedValue(identity('owner'))
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
    renderApp('/app/inventory/products/5')

    await screen.findByRole('heading', { name: 'Demand tracking' })
    expect(screen.getByText(/Tracking has not been activated for this product/)).not.toBeNull()
    expect(screen.getByRole('button', { name: 'Activate tracking' })).not.toBeNull()

    await user.click(screen.getByRole('button', { name: 'Activate tracking' }))
    expect(inventoryApi.activateProductTracking).not.toHaveBeenCalled()

    confirm.mockReturnValue(true)
    await user.click(screen.getByRole('button', { name: 'Activate tracking' }))
    await waitFor(() => expect(inventoryApi.activateProductTracking).toHaveBeenCalledTimes(1))
    expect(inventoryApi.activateProductTracking).toHaveBeenCalledWith(5)
    expect(await screen.findByText(/Tracking activated/)).not.toBeNull()
    expect(await screen.findByText(/Tracking active since 2026-12-11 09:00:00 UTC/)).not.toBeNull()
    expect(screen.queryByRole('button', { name: 'Activate tracking' })).toBeNull()
  })

  it('keeps tracking activation owner-only and read-only for staff', async () => {
    authApi.me.mockResolvedValue(identity('staff'))
    renderApp('/app/inventory/products/5')

    await screen.findByRole('heading', { name: 'Demand tracking' })
    expect(screen.getByText(/Tracking has not been activated for this product/)).not.toBeNull()
    expect(screen.queryByRole('button', { name: 'Activate tracking' })).toBeNull()
    expect(inventoryApi.activateProductTracking).not.toHaveBeenCalled()
  })

  it('shows a safe activation error and keeps the product usable when activation fails', async () => {
    const user = userEvent.setup()
    authApi.me.mockResolvedValue(identity('owner'))
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    inventoryApi.activateProductTracking.mockRejectedValue(
      new ApiError(403, 'Owner access is required.'),
    )
    renderApp('/app/inventory/products/5')

    await user.click(await screen.findByRole('button', { name: 'Activate tracking' }))
    expect((await screen.findByRole('alert')).textContent).toMatch(/Only an owner can activate inventory tracking/)
    expect(screen.getByRole('button', { name: 'Activate tracking' })).toHaveProperty('disabled', false)
  })

  it('renders an already-activated tracking state without offering activation again', async () => {
    authApi.me.mockResolvedValue(identity('owner'))
    inventoryApi.getProduct.mockResolvedValue({
      id: 5, sku: 'SKU-5', name: 'Tea', description: null, category: null, unit: 'kg',
      cost_price: '14.25', selling_price: '19.99',
      reorder_level: 2, safety_stock: 1, lead_time_days: 5, is_active: true,
      tracking_started_at: '2026-11-20T09:00:00', tracking_activated_by_user_id: 1,
    })
    renderApp('/app/inventory/products/5')

    expect(await screen.findByText(/Tracking active since 2026-11-20 09:00:00 UTC/)).not.toBeNull()
    expect(screen.queryByRole('button', { name: 'Activate tracking' })).toBeNull()
    expect(screen.queryByText(/Activate tracking/)).toBeNull()
  })

  it('lists backend reorder recommendations with status, quantity, and explanations', async () => {
    authApi.me.mockResolvedValue(identity('owner'))
    reorderApi.listReorderRecommendations.mockResolvedValue(reorderPageFixture({
      items: [
        reorderItemFixture(),
        reorderItemFixture({
          product_id: 6, sku: 'SKU-6', name: 'Flour', unit: 'bag',
          actionable: false, reason: 'tracking_not_activated',
          window_start: null, window_end: null, elapsed_tracking_days: null,
          total_sold_in_window: null, average_daily_demand: null,
          calculated_reorder_point: null, effective_reorder_point: null,
          target_stock_level: null, suggested_quantity: null,
        }),
      ],
      total: 21,
    }))
    renderApp('/app/reorder')

    expect(await screen.findByRole('heading', { name: 'Reorder recommendations' })).not.toBeNull()
    expect(await screen.findByText(/Calculated by StockWise as of 2026-12-11 14:01:59 UTC/)).not.toBeNull()
    expect(screen.getByRole('link', { name: 'Tea' })).not.toBeNull()
    expect(screen.getByRole('link', { name: 'Flour' })).not.toBeNull()
    expect(screen.getByText('37.000')).not.toBeNull()
    expect(screen.getAllByText('Low stock').length).toBeGreaterThan(0)
    expect(screen.getAllByText('Non-actionable').length).toBeGreaterThan(0)
    expect(screen.getByText('Tracking has not been activated')).not.toBeNull()
    expect(screen.getByText(/Page 1 of 2 · 21 products/)).not.toBeNull()
    expect(reorderApi.listReorderRecommendations).toHaveBeenCalledWith(
      expect.objectContaining({ page: 1, page_size: 20 }),
    )
  })

  it('paginates and refreshes reorder recommendations using backend metadata', async () => {
    const user = userEvent.setup()
    authApi.me.mockResolvedValue(identity('owner'))
    reorderApi.listReorderRecommendations.mockImplementation(async ({ page }) => reorderPageFixture({
      items: [reorderItemFixture()],
      total: 21,
      page,
    }))
    renderApp('/app/reorder')

    await screen.findByText(/Page 1 of 2 · 21 products/)
    await user.click(screen.getByRole('button', { name: 'Next' }))
    expect(await screen.findByText(/Page 2 of 2 · 21 products/)).not.toBeNull()
    expect(reorderApi.listReorderRecommendations).toHaveBeenLastCalledWith(
      expect.objectContaining({ page: 2, page_size: 20 }),
    )

    await user.click(screen.getByRole('button', { name: 'Previous' }))
    expect(await screen.findByText(/Page 1 of 2 · 21 products/)).not.toBeNull()

    await user.click(screen.getByRole('button', { name: 'Refresh recommendations' }))
    await waitFor(() => expect(reorderApi.listReorderRecommendations).toHaveBeenCalledTimes(4))
  })

  it('shows reorder empty, error, and session-expiry states', async () => {
    const user = userEvent.setup()
    authApi.me.mockResolvedValue(identity('owner'))
    reorderApi.listReorderRecommendations.mockResolvedValue(reorderPageFixture({ items: [] }))
    renderApp('/app/reorder')
    expect(await screen.findByText(/No recommendations yet/)).not.toBeNull()

    reorderApi.listReorderRecommendations.mockRejectedValue(new ApiError(503, 'Temporary failure.'))
    await user.click(screen.getByRole('button', { name: 'Refresh recommendations' }))
    expect(await screen.findByText(/could not be loaded/)).not.toBeNull()

    reorderApi.listReorderRecommendations.mockRejectedValue(new ApiError(401, 'Authentication is required.'))
    await user.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByText(/session has expired/)).not.toBeNull()
  })

  it('renders a product reorder detail from backend calculations', async () => {
    authApi.me.mockResolvedValue(identity('staff'))
    renderApp('/app/reorder/5')

    expect(await screen.findByRole('heading', { name: 'Tea' })).not.toBeNull()
    expect(screen.getByText('SKU SKU-5')).not.toBeNull()
    expect(screen.getByText('Low stock')).not.toBeNull()
    expect(screen.getByText('Suggested reorder quantity')).not.toBeNull()
    expect(screen.getByText('37.000 kg')).not.toBeNull()
    expect(screen.getByText('2026-12-01 14:01:59 UTC to 2026-12-11 14:01:59 UTC')).not.toBeNull()
    expect(screen.getByRole('link', { name: 'View product' })).toHaveProperty(
      'getAttribute',
      expect.any(Function),
    )
    expect(screen.getByRole('link', { name: 'View product' }).getAttribute('href')).toBe('/app/inventory/products/5')
    expect(reorderApi.getReorderRecommendation).toHaveBeenCalledWith('5', expect.anything())
  })

  it('marks a non-actionable reorder detail with its backend reason and no suggestion', async () => {
    authApi.me.mockResolvedValue(identity('owner'))
    reorderApi.getReorderRecommendation.mockResolvedValue(reorderItemFixture({
      actionable: false,
      reason: 'insufficient_history',
      window_start: null, window_end: null, elapsed_tracking_days: '6',
      total_sold_in_window: null, average_daily_demand: null,
      calculated_reorder_point: null, effective_reorder_point: null,
      target_stock_level: null, suggested_quantity: null,
    }))
    renderApp('/app/reorder/5')

    expect(await screen.findByText('Non-actionable')).not.toBeNull()
    expect(screen.getByText(/Insufficient tracking history \(14 days required\)/)).not.toBeNull()
    expect(screen.getByText(/does not publish a suggested reorder quantity/)).not.toBeNull()
    expect(screen.queryByText('37.000 kg')).toBeNull()
  })

  it('shows a reorder detail error state for a missing product', async () => {
    authApi.me.mockResolvedValue(identity('owner'))
    reorderApi.getReorderRecommendation.mockRejectedValue(new ApiError(404, 'Product not found.'))
    renderApp('/app/reorder/999')

    expect(await screen.findByRole('heading', { name: 'Recommendation unavailable' })).not.toBeNull()
    expect(screen.getByText(/No product was found for this recommendation/)).not.toBeNull()
    expect(screen.getByRole('button', { name: 'Try again' })).not.toBeNull()
  })

  it('aggregates dashboard metrics across backend pages without conflating classification and actionability', async () => {
    authApi.me.mockResolvedValue(identity('owner'))
    reorderApi.listReorderRecommendations.mockImplementation(async ({ page }) => {
      if (page === 1) {
        return reorderPageFixture({
          items: [
            reorderItemFixture({
              product_id: 5, name: 'Tea', reason: 'out_of_stock', on_hand: '0.000',
              suggested_quantity: '9.000',
            }),
            reorderItemFixture({
              product_id: 6, name: 'Flour', reason: 'low_stock', on_hand: '10.000',
              suggested_quantity: '2.000',
            }),
            reorderItemFixture({
              product_id: 7, name: 'Rice', actionable: false, reason: 'insufficient_history',
              window_start: null, window_end: null, elapsed_tracking_days: '6',
              total_sold_in_window: null, average_daily_demand: null,
              calculated_reorder_point: null, effective_reorder_point: null,
              target_stock_level: null, suggested_quantity: null,
            }),
          ],
          total: 5,
          page: 1,
          page_size: 100,
          has_next: true,
        })
      }
      return reorderPageFixture({
        items: [
          reorderItemFixture({
            product_id: 8, name: 'Sugar', reason: 'healthy', on_hand: '2.000',
            suggested_quantity: '0.000',
          }),
          reorderItemFixture({
            product_id: 9, name: 'Salt', actionable: false, reason: 'tracking_not_activated',
            window_start: null, window_end: null, elapsed_tracking_days: null,
            total_sold_in_window: null, average_daily_demand: null,
            calculated_reorder_point: null, effective_reorder_point: null,
            target_stock_level: null, suggested_quantity: null,
          }),
        ],
        total: 5,
        page: 2,
        page_size: 100,
        has_next: false,
      })
    })
    inventoryApi.listProducts.mockResolvedValue({
      items: [], total: 5, page: 1, page_size: 1, total_pages: 5,
      has_next: true, has_previous: false,
    })
    inventoryApi.listMovements.mockResolvedValue(movementPageFixture([{
      id: 12,
      product_id: 5,
      movement_type: 'RECEIVE',
      quantity: '5.000',
      quantity_before: '0.000',
      quantity_after: '5.000',
      reason: null,
      reference: null,
      created_at: '2026-12-11T14:00:00',
    }]))
    renderApp('/app')

    expect(await screen.findByRole('heading', { name: 'Inventory overview' })).not.toBeNull()
    expect(await screen.findByText(/Figures calculated by StockWise as of 2026-12-11 14:01:59 UTC/)).not.toBeNull()

    const metric = (label) => screen.getByText(label).closest('.metric-card').querySelector('.metric-value').textContent
    expect(metric('Active products')).toBe('5')
    expect(metric('Out of stock')).toBe('1')
    expect(metric('Low stock')).toBe('1')
    expect(metric('Healthy stock')).toBe('1')
    expect(metric('Reorder attention')).toBe('2')
    expect(metric('Non-actionable recommendations')).toBe('2')

    expect(screen.getByText((_, node) => node?.tagName === 'LI' && node.textContent === 'kg: 12.000')).not.toBeNull()
    expect(screen.getByText(/Insufficient tracking history: 1/)).not.toBeNull()
    expect(screen.getByText(/Tracking not activated: 1/)).not.toBeNull()
    expect(screen.getByRole('heading', { name: 'Recent stock movements' })).not.toBeNull()
    expect(screen.getByText('RECEIVE')).not.toBeNull()
    expect(screen.getByRole('link', { name: 'View reorder recommendations' })).not.toBeNull()
    expect(screen.getByRole('link', { name: 'Open inventory' })).not.toBeNull()

    expect(reorderApi.listReorderRecommendations.mock.calls[0][0]).toMatchObject({ page: 1, page_size: 100 })
    expect(reorderApi.listReorderRecommendations).toHaveBeenCalledTimes(2)
    expect(inventoryApi.listProducts).toHaveBeenCalledWith(
      expect.objectContaining({ page: 1, page_size: 1, is_active: true }),
    )
    expect(inventoryApi.listMovements).toHaveBeenCalledWith(
      expect.objectContaining({ page: 1, page_size: 5 }),
    )
  })

  it('keeps low-stock classification separate from reorder actionability on the dashboard', async () => {
    authApi.me.mockResolvedValue(identity('owner'))
    reorderApi.listReorderRecommendations.mockResolvedValue(reorderPageFixture({
      items: [
        reorderItemFixture({
          product_id: 7, name: 'Rice', actionable: false, reason: 'missing_configuration',
          on_hand: '1.000',
          window_start: null, window_end: null, elapsed_tracking_days: '20',
          total_sold_in_window: '10.000', average_daily_demand: '0.5',
          calculated_reorder_point: '2', effective_reorder_point: null,
          target_stock_level: null, suggested_quantity: null,
        }),
      ],
      total: 1,
    }))
    renderApp('/app')

    await screen.findByRole('heading', { name: 'Inventory overview' })
    const metric = (label) => screen.getByText(label).closest('.metric-card').querySelector('.metric-value').textContent
    expect(metric('Low stock')).toBe('0')
    expect(metric('Reorder attention')).toBe('0')
    expect(metric('Non-actionable recommendations')).toBe('1')
    expect(screen.getByText(/Reorder configuration incomplete: 1/)).not.toBeNull()
    expect(screen.getByText(/No actionable tracked products yet/)).not.toBeNull()
  })

  it('shows the dashboard empty state and an error retry path', async () => {
    const user = userEvent.setup()
    authApi.me.mockResolvedValue(identity('owner'))
    renderApp('/app')
    expect(await screen.findByText(/No stock movements recorded/)).not.toBeNull()

    reorderApi.listReorderRecommendations.mockRejectedValue(new ApiError(503, 'Temporary failure.'))
    await user.click(screen.getByRole('button', { name: 'Refresh overview' }))
    expect(await screen.findByText(/dashboard could not be loaded/)).not.toBeNull()
    expect(screen.getByRole('button', { name: 'Try again' })).not.toBeNull()

    reorderApi.listReorderRecommendations.mockResolvedValue(reorderPageFixture({ items: [] }))
    await user.click(screen.getByRole('button', { name: 'Try again' }))
    await waitFor(() => expect(reorderApi.listReorderRecommendations).toHaveBeenCalledTimes(3))
    expect(await screen.findByText(/No stock movements recorded/)).not.toBeNull()
  })
})
