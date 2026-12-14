import { afterEach, describe, expect, it, vi } from 'vitest'
import { inventoryApi, MOVEMENT_PAGE_SIZE, PRODUCT_PAGE_SIZE } from './inventory.js'

afterEach(() => vi.unstubAllGlobals())

function response(payload, { ok = true, status = 200 } = {}) {
  return {
    ok,
    status,
    text: async () => JSON.stringify(payload),
  }
}

describe('inventoryApi', () => {
  it('posts stock operations to verified routes with decimal-string request and response values', async () => {
    const exact = {
      balance: { product_id: 9, sku: 'S-9', name: 'Tea', unit: 'kg', quantity_on_hand: '99999999999.999' },
      movement: { id: 1, product_id: 9, movement_type: 'RECEIVE', quantity: '0.001', quantity_before: '99999999999.998', quantity_after: '99999999999.999' },
    }
    vi.stubGlobal('fetch', vi.fn()
      .mockResolvedValueOnce({ ok: true, status: 201, text: async () => '{"balance":{"quantity_on_hand":99999999999.999},"movement":{"quantity":0.001,"quantity_before":99999999999.998,"quantity_after":99999999999.999}}' })
      .mockResolvedValueOnce(response(exact, { status: 201 }))
      .mockResolvedValueOnce(response({ balance: exact.balance, movement: null }, { status: 200 })))

    await expect(inventoryApi.receiveStock({ product_id: 9, quantity: '0.001' })).resolves.toMatchObject({
      balance: { quantity_on_hand: '99999999999.999' },
      movement: { quantity: '0.001', quantity_before: '99999999999.998', quantity_after: '99999999999.999' },
    })
    await inventoryApi.issueStock({ product_id: 9, quantity: '2.125', reason: 'Sale', reference: 'REF-1' })
    await inventoryApi.adjustStock({ product_id: 9, target_quantity: '0.000', reason: 'Count' })
    expect(fetch.mock.calls.map(([url, options]) => [url, options.method, options.body])).toEqual([
      ['/api/v1/inventory/receive', 'POST', '{"product_id":9,"quantity":"0.001"}'],
      ['/api/v1/inventory/issue', 'POST', '{"product_id":9,"quantity":"2.125","reason":"Sale","reference":"REF-1"}'],
      ['/api/v1/inventory/adjustments', 'POST', '{"product_id":9,"target_quantity":"0.000","reason":"Count"}'],
    ])
    expect(fetch.mock.calls.every(([, options]) => options.credentials === 'include')).toBe(true)
  })

  it('sends credentialed create, partial update and deactivation requests with exact paths', async () => {
    const created = { id: 9, cost_price: '1.20' }
    vi.stubGlobal('fetch', vi.fn()
      .mockResolvedValueOnce(response(created, { status: 201 }))
      .mockResolvedValueOnce(response({ id: 9 }))
      .mockResolvedValueOnce(response({ id: 9, is_active: false })))
    await expect(inventoryApi.createProduct({ sku: 'S-9' })).resolves.toEqual(created)
    await inventoryApi.updateProduct(9, { description: null })
    await inventoryApi.deactivateProduct(9)
    expect(fetch.mock.calls.map(([url, options]) => [url, options.method, options.body])).toEqual([
      ['/api/v1/products', 'POST', JSON.stringify({ sku: 'S-9' })],
      ['/api/v1/products/9', 'PATCH', JSON.stringify({ description: null })],
      ['/api/v1/products/9', 'DELETE', undefined],
    ])
    expect(fetch.mock.calls.every(([, options]) => options.credentials === 'include')).toBe(true)
  })

  it('requests a paginated product list and returns the response envelope', async () => {
    const payload = {
      items: [], total: 0, page: 2, page_size: 20, total_pages: 0,
      has_next: false, has_previous: false,
    }
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(response(payload)))
    const controller = new AbortController()

    await expect(inventoryApi.listProducts({ page: 2, page_size: PRODUCT_PAGE_SIZE, signal: controller.signal }))
      .resolves.toEqual(payload)
    expect(fetch).toHaveBeenCalledWith('/api/v1/products?page=2&page_size=20', expect.objectContaining({
      method: 'GET', credentials: 'include', signal: controller.signal,
    }))
  })

  it.each([
    ['active', true, 'true'],
    ['inactive', false, 'false'],
  ])('sends the verified activity filter for %s products', async (_label, is_active, queryValue) => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(response({ items: [] })))
    await inventoryApi.listProducts({ page: 1, page_size: 20, is_active })
    expect(fetch).toHaveBeenCalledWith(
      `/api/v1/products?page=1&page_size=20&is_active=${queryValue}`,
      expect.objectContaining({ credentials: 'include' }),
    )
  })

  it('uses exact detail and balance paths and preserves decimal strings', async () => {
    const detail = { id: 9, sku: 'S-9' }
    const balance = { product_id: 9, quantity_on_hand: '0.125' }
    vi.stubGlobal('fetch', vi.fn()
      .mockResolvedValueOnce(response(detail))
      .mockResolvedValueOnce(response(balance)))

    await expect(inventoryApi.getProduct(9)).resolves.toEqual(detail)
    await expect(inventoryApi.getBalance(9)).resolves.toEqual(balance)
    expect(fetch.mock.calls.map(([url]) => url)).toEqual([
      '/api/v1/products/9',
      '/api/v1/inventory/9/balance',
    ])
  })

  it('preserves product price JSON number lexemes for details', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      text: async () => '{"id":9,"cost_price":9999999999.99,"selling_price":0.10}',
    }))

    await expect(inventoryApi.getProduct(9)).resolves.toEqual({
      id: 9,
      cost_price: '9999999999.99',
      selling_price: '0.10',
    })
  })

  it('preserves decimal JSON number lexemes as strings without rounding', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      text: async () => '{"product_id":9,"quantity_on_hand":99999999999.999}',
    }))

    await expect(inventoryApi.getBalance(9)).resolves.toEqual({
      product_id: 9,
      quantity_on_hand: '99999999999.999',
    })
  })

  it('requests product movement pages and preserves movement decimals', async () => {
    const payload = {
      items: [{
        id: 4,
        product_id: 9,
        movement_type: 'RECEIVE',
        quantity: '0.001',
        quantity_before: '99999999999.998',
        quantity_after: '99999999999.999',
        reason: null,
        reference: 'INV-1',
        created_at: '2026-12-08T10:00:00',
      }],
      total: 21,
      page: 2,
      page_size: MOVEMENT_PAGE_SIZE,
      total_pages: 2,
      has_next: false,
      has_previous: true,
    }
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(response(payload)))

    await expect(inventoryApi.getProductMovements(9, { page: 2, page_size: MOVEMENT_PAGE_SIZE }))
      .resolves.toEqual(payload)
    expect(fetch).toHaveBeenCalledWith(
      '/api/v1/inventory/9/movements?page=2&page_size=20',
      expect.objectContaining({ method: 'GET', credentials: 'include' }),
    )
  })

  it('preserves all movement decimal JSON number lexemes exactly', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      text: async () => '{"items":[{"quantity":0.001,"quantity_before":99999999999.998,"quantity_after":99999999999.999}]}',
    }))

    await expect(inventoryApi.getProductMovements(9)).resolves.toEqual({
      items: [{
        quantity: '0.001',
        quantity_before: '99999999999.998',
        quantity_after: '99999999999.999',
      }],
    })
  })

  it('preserves safe API error details', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(
      response({ detail: 'Product not found.' }, { ok: false, status: 404 }),
    ))
    await expect(inventoryApi.getBalance(999)).rejects.toMatchObject({
      name: 'ApiError', status: 404, detail: 'Product not found.',
    })
  })

  it('opts only stock-changing methods into uncertain network classification', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('offline')))

    await expect(inventoryApi.receiveStock({ product_id: 9, quantity: '1.000' }))
      .rejects.toMatchObject({ kind: 'uncertain', status: null })
    await expect(inventoryApi.issueStock({ product_id: 9, quantity: '1.000' }))
      .rejects.toMatchObject({ kind: 'uncertain', status: null })
    await expect(inventoryApi.adjustStock({ product_id: 9, target_quantity: '1.000', reason: 'count' }))
      .rejects.toMatchObject({ kind: 'uncertain', status: null })
    await expect(inventoryApi.createProduct({ sku: 'S-9' }))
      .rejects.toMatchObject({ kind: 'network', status: null })
    expect(fetch).toHaveBeenCalledTimes(4)
  })

  it('requests the shared movement-history page for dashboard recent activity', async () => {
    const payload = {
      items: [{
        id: 12,
        product_id: 9,
        movement_type: 'RECEIVE',
        quantity: '5.000',
        quantity_before: '0.000',
        quantity_after: '5.000',
        reason: null,
        reference: null,
        created_at: '2026-12-11T14:00:00',
      }],
      total: 12,
      page: 1,
      page_size: MOVEMENT_PAGE_SIZE,
      total_pages: 1,
      has_next: false,
      has_previous: false,
    }
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(
      response(payload),
    ))

    await expect(inventoryApi.listMovements({ page: 1, page_size: MOVEMENT_PAGE_SIZE }))
      .resolves.toEqual(payload)
    expect(fetch).toHaveBeenCalledWith(
      `/api/v1/inventory/movements?page=1&page_size=${MOVEMENT_PAGE_SIZE}`,
      expect.objectContaining({ method: 'GET', credentials: 'include' }),
    )
  })

  it('posts owner tracking activation to the verified route with product decimals preserved', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      text: async () => '{"id":9,"sku":"SKU-9","cost_price":12.30,"selling_price":19.99,"reorder_level":null,"safety_stock":null,"lead_time_days":null,"tracking_started_at":"2026-12-11T09:00:00","tracking_activated_by_user_id":1}',
    }))

    await expect(inventoryApi.activateProductTracking(9)).resolves.toEqual({
      id: 9,
      sku: 'SKU-9',
      cost_price: '12.30',
      selling_price: '19.99',
      reorder_level: null,
      safety_stock: null,
      lead_time_days: null,
      tracking_started_at: '2026-12-11T09:00:00',
      tracking_activated_by_user_id: 1,
    })
    expect(fetch).toHaveBeenCalledWith('/api/v1/products/9/tracking/activate', expect.objectContaining({
      method: 'POST', credentials: 'include',
    }))
  })

  it('treats tracking activation failures as ordinary request errors, not uncertain stock writes', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('offline')))
    await expect(inventoryApi.activateProductTracking(9))
      .rejects.toMatchObject({ kind: 'network', status: null })
  })
})
