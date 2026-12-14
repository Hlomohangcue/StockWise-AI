import { afterEach, describe, expect, it, vi } from 'vitest'
import { REORDER_PAGE_SIZE, reorderApi } from './reorder.js'

afterEach(() => vi.unstubAllGlobals())

function response(payload, { ok = true, status = 200 } = {}) {
  return { ok, status, text: async () => JSON.stringify(payload) }
}

function rawResponse(jsonText, { ok = true, status = 200 } = {}) {
  return { ok, status, text: async () => jsonText }
}

function recommendationPayload(overrides = {}) {
  return {
    product_id: 7,
    sku: 'SKU-7',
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


describe('reorderApi', () => {
  it('requests the paginated recommendation list and preserves decimal lexemes', async () => {
    const numericItem = {
      product_id: 7,
      sku: 'SKU-7',
      name: 'Tea',
      unit: 'kg',
      is_active: true,
      tracking_started_at: null,
      as_of: '2026-12-11T14:01:59',
      window_start: null,
      window_end: null,
      elapsed_tracking_days: null,
      total_sold_in_window: 40,
      average_daily_demand: 2,
      lead_time_days: 7,
      safety_stock: 5,
      configured_reorder_level: 10,
      calculated_reorder_point: null,
      effective_reorder_point: null,
      on_hand: 10,
      target_stock_level: null,
      suggested_quantity: 37,
      actionable: true,
      reason: 'low_stock',
    }
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(rawResponse(
      JSON.stringify({
        items: [numericItem],
        total: 1,
        page: 1,
        page_size: REORDER_PAGE_SIZE,
        total_pages: 1,
        has_next: false,
        has_previous: false,
        as_of: '2026-12-11T14:01:59',
      }),
    )))

    await expect(reorderApi.listReorderRecommendations({ page: 1, page_size: REORDER_PAGE_SIZE }))
      .resolves.toMatchObject({
        as_of: '2026-12-11T14:01:59',
        items: [{
          product_id: 7,
          on_hand: '10',
          average_daily_demand: '2',
          total_sold_in_window: '40',
          suggested_quantity: '37',
          actionable: true,
          reason: 'low_stock',
        }],
      })
    expect(fetch).toHaveBeenCalledWith(
      `/api/v1/reorder-recommendations?page=1&page_size=${REORDER_PAGE_SIZE}`,
      expect.objectContaining({ method: 'GET', credentials: 'include' }),
    )
  })

  it('requests the exact product recommendation detail path', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(
      rawResponse(JSON.stringify(recommendationPayload())),
    ))
    await expect(reorderApi.getReorderRecommendation(7)).resolves.toMatchObject({
      product_id: 7,
      actionable: true,
      suggested_quantity: '37.000',
    })
    expect(fetch).toHaveBeenCalledWith(
      '/api/v1/reorder-recommendations/7',
      expect.objectContaining({ method: 'GET', credentials: 'include' }),
    )
  })

  it('rejects malformed page envelopes with a protocol error', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(response({
      items: [recommendationPayload()],
      total: 1,
      page: 1,
      page_size: REORDER_PAGE_SIZE,
      total_pages: 4,
      has_next: true,
      has_previous: false,
      as_of: '2026-12-11T14:01:59',
    })))
    await expect(reorderApi.listReorderRecommendations()).rejects.toMatchObject({
      name: 'ApiError', kind: 'protocol',
    })
  })

  it('rejects malformed recommendation payloads with a protocol error', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(response(recommendationPayload({ actionable: 'yes' }))))
    await expect(reorderApi.getReorderRecommendation(7)).rejects.toMatchObject({
      name: 'ApiError', kind: 'protocol',
    })
  })

  it('rejects non-positive product IDs before any request', async () => {
    vi.stubGlobal('fetch', vi.fn())
    await expect(reorderApi.getReorderRecommendation(0)).rejects.toBeInstanceOf(TypeError)
    expect(fetch).not.toHaveBeenCalled()
  })

  it('preserves safe API error details', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(
      response({ detail: 'Product not found.' }, { ok: false, status: 404 }),
    ))
    await expect(reorderApi.getReorderRecommendation(999)).rejects.toMatchObject({
      name: 'ApiError', status: 404, detail: 'Product not found.',
    })
  })

  it('validates complete actionable and non-actionable payload shapes', async () => {
    const actionable = recommendationPayload()
    const nonActionable = recommendationPayload({
      actionable: false,
      reason: 'tracking_not_activated',
      window_start: null,
      window_end: null,
      elapsed_tracking_days: null,
      total_sold_in_window: null,
      average_daily_demand: null,
      lead_time_days: null,
      safety_stock: null,
      configured_reorder_level: null,
      calculated_reorder_point: null,
      effective_reorder_point: null,
      target_stock_level: null,
      suggested_quantity: null,
    })
    vi.stubGlobal('fetch', vi.fn()
      .mockResolvedValueOnce(rawResponse(JSON.stringify(actionable)))
      .mockResolvedValueOnce(rawResponse(JSON.stringify(nonActionable))))

    await expect(reorderApi.getReorderRecommendation(7)).resolves.toMatchObject({ actionable: true })
    await expect(reorderApi.getReorderRecommendation(7)).resolves.toMatchObject({
      actionable: false,
      reason: 'tracking_not_activated',
      suggested_quantity: null,
    })
  })
})
