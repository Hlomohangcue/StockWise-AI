import { beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('./client.js', () => ({
  ApiError: class ApiError extends Error {
    constructor(status, detail, kind = 'http') {
      super(detail)
      this.name = 'ApiError'
      this.status = status
      this.detail = detail
      this.kind = kind
    }
  },
  apiRequest: vi.fn(),
}))

import { ApiError, apiRequest } from './client.js'
import { salesApi } from './sales.js'

const sale = {
  id: 21,
  sold_at: '2026-12-10T10:30:00Z',
  reference: null,
  total_amount: '2.50',
  created_at: '2026-12-10T10:30:00Z',
  items: [{
    id: 41,
    product_id: 5,
    product_sku: 'SKU-5',
    product_name: 'Tea',
    quantity: '1.000',
    unit_price: '2.50',
    line_total: '2.50',
    stock_movement_id: 61,
  }],
}

beforeEach(() => vi.clearAllMocks())

describe('sales API client', () => {
  it('validates complete history pages and preserves the request pagination', async () => {
    const signal = new AbortController().signal
    apiRequest.mockResolvedValue({
      items: [sale],
      total: 1,
      page: 1,
      page_size: 20,
      total_pages: 1,
      has_next: false,
      has_previous: false,
    })

    const result = await salesApi.listSales({ page: 1, page_size: 20, signal })

    expect(result.items[0].total_amount).toBe('2.50')
    expect(apiRequest).toHaveBeenCalledWith('/sales?page=1&page_size=20', {
      signal,
      decimalFields: ['total_amount', 'quantity', 'unit_price', 'line_total'],
    })
  })

  it('rejects a non-empty history page missing items required by its pagination metadata', async () => {
    apiRequest.mockResolvedValue({
      items: [sale],
      total: 2,
      page: 1,
      page_size: 20,
      total_pages: 1,
      has_next: false,
      has_previous: false,
    })

    await expect(salesApi.listSales()).rejects.toMatchObject({
      kind: 'protocol',
      detail: 'The server returned an invalid sales history page.',
    })
  })

  it('accepts an empty history page when its pagination metadata reports no sales', async () => {
    const emptyPage = {
      items: [],
      total: 0,
      page: 1,
      page_size: 20,
      total_pages: 0,
      has_next: false,
      has_previous: false,
    }
    apiRequest.mockResolvedValue(emptyPage)

    await expect(salesApi.listSales()).resolves.toEqual(emptyPage)
  })

  it('sends an explicit idempotency key and does not add actor or timestamp fields', async () => {
    apiRequest.mockResolvedValue(sale)
    const payload = {
      items: [{ product_id: 5, quantity: '1.000', unit_price: '2.50' }],
    }
    const key = 'this-is-the-original-key'

    await salesApi.createSale(payload, key)

    expect(apiRequest).toHaveBeenCalledWith('/sales', {
      method: 'POST',
      body: payload,
      headers: { 'Idempotency-Key': key },
      decimalFields: ['total_amount', 'quantity', 'unit_price', 'line_total'],
    })
    expect(payload).not.toHaveProperty('actor_id')
    expect(payload).not.toHaveProperty('sold_at')
  })

  it('rejects malformed sale responses', async () => {
    apiRequest.mockResolvedValue({ ...sale, total_amount: 2.5 })
    await expect(salesApi.getSale(21)).rejects.toBeInstanceOf(ApiError)
  })

  it('rejects sale lines outside the backend quantity and price precision limits', async () => {
    apiRequest.mockResolvedValue({
      ...sale,
      items: [{
        ...sale.items[0],
        quantity: '123456789012.123',
      }],
    })
    await expect(salesApi.getSale(21)).rejects.toMatchObject({ kind: 'protocol' })
  })

  it('rejects sale responses without item lines', async () => {
    apiRequest.mockResolvedValue({ ...sale, items: [] })
    await expect(salesApi.getSale(21)).rejects.toMatchObject({ kind: 'protocol' })
  })
})
