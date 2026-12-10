import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  ApiError,
  apiRequest,
  authApi,
  SESSION_EXPIRED_EVENT,
} from './client.js'

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('authApi', () => {
  it('sends login with credentials included and JSON request data', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        text: async () => '{"user_id":7,"email":"owner@example.com","role":"owner"}',
      }),
    )

    await authApi.login({ email: 'owner@example.com', password: 'a password' })

    expect(fetch).toHaveBeenCalledWith(
      '/api/v1/auth/login',
      expect.objectContaining({
        method: 'POST',
        credentials: 'include',
        body: JSON.stringify({ email: 'owner@example.com', password: 'a password' }),
      }),
    )
  })

  it('returns an empty result for successful no-content responses', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue({ ok: true, status: 204 }),
    )

    await expect(authApi.logout()).resolves.toBeNull()
  })

  it('preserves HTTP status and safe detail for callers', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue({
        ok: false,
        status: 401,
        text: async () => '{"detail":"Email or password is incorrect."}',
      }),
    )

    await expect(authApi.me()).rejects.toMatchObject({
      name: 'ApiError',
      status: 401,
      detail: 'Email or password is incorrect.',
      kind: 'http',
    })
  })

  it('distinguishes network errors from HTTP errors', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('offline')))

    await expect(authApi.me()).rejects.toBeInstanceOf(ApiError)
    await expect(authApi.me()).rejects.toMatchObject({ status: null, kind: 'network' })
  })

  it('signals session expiry for protected API requests but not auth requests', async () => {
    const expired = vi.fn()
    window.addEventListener(SESSION_EXPIRED_EVENT, expired)
    vi.stubGlobal(
      'fetch',
      vi.fn()
        .mockResolvedValueOnce({
          ok: false,
          status: 401,
          text: async () => '{"detail":"Authentication is required."}',
        })
        .mockResolvedValueOnce({
          ok: false,
          status: 401,
          text: async () => '{"detail":"Email or password is incorrect."}',
        }),
    )

    await expect(apiRequest('/products')).rejects.toMatchObject({ status: 401 })
    await expect(authApi.login({ email: 'bad@example.com', password: 'bad' }))
      .rejects.toMatchObject({ status: 401 })

    expect(expired).toHaveBeenCalledTimes(1)
    window.removeEventListener(SESSION_EXPIRED_EVENT, expired)
  })

  it('turns FastAPI validation issue arrays into actionable field details', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({
      ok: false,
      status: 422,
      text: async () => JSON.stringify({ detail: [
        { loc: ['body', 'selling_price'], msg: 'Input should be greater than or equal to 0' },
        { loc: ['body', 'sku'], msg: 'Field required' },
      ] }),
    }))
    await expect(apiRequest('/products', { method: 'POST', body: {} })).rejects.toMatchObject({
      status: 422,
      detail: 'selling_price: Input should be greater than or equal to 0 sku: Field required',
    })
  })

  it('classifies a stock POST response-body read failure as uncertain and preserves status', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({
      ok: true,
      status: 201,
      text: () => Promise.reject(new TypeError('stream interrupted')),
    }))

    await expect(apiRequest('/inventory/receive', {
      method: 'POST', body: { product_id: 5, quantity: '1.000' }, uncertainOnFailure: true,
    })).rejects.toMatchObject({ status: 201, kind: 'uncertain' })
  })

  it('classifies empty or unreadable successful stock POST bodies as uncertain', async () => {
    vi.stubGlobal('fetch', vi.fn()
      .mockResolvedValueOnce({ ok: true, status: 200, text: async () => '' })
      .mockResolvedValueOnce({ ok: true, status: 200, text: async () => '{bad json' }))

    for (let index = 0; index < 2; index += 1) {
      await expect(apiRequest('/inventory/adjustments', {
        method: 'POST', body: { product_id: 5, target_quantity: '1.000', reason: 'count' }, uncertainOnFailure: true,
      })).rejects.toMatchObject({ status: 200, kind: 'uncertain' })
    }
  })

  it('wraps an unrelated response-body read failure without changing it to uncertain', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      text: () => Promise.reject(new TypeError('stream interrupted')),
    }))

    await expect(apiRequest('/products')).rejects.toMatchObject({ status: 200, kind: 'network' })
  })

  it('classifies stock POST network failures as uncertain without retrying', async () => {
    const request = vi.fn().mockRejectedValue(new TypeError('offline'))
    vi.stubGlobal('fetch', request)

    await expect(apiRequest('/inventory/issue', {
      method: 'POST', body: { product_id: 5, quantity: '1.000' }, uncertainOnFailure: true,
    })).rejects.toMatchObject({ status: null, kind: 'uncertain' })
    expect(request).toHaveBeenCalledTimes(1)
  })

  it('keeps HTTP conflicts distinct from uncertain network outcomes', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({
      ok: false,
      status: 409,
      text: async () => '{"detail":"Inventory is being updated or the requested stock is unavailable."}',
    }))

    await expect(apiRequest('/inventory/issue', {
      method: 'POST', body: { product_id: 5, quantity: '1.000' }, uncertainOnFailure: true,
    })).rejects.toMatchObject({ status: 409, kind: 'http' })
  })

  it('preserves ordinary GET and product POST error classification', async () => {
    vi.stubGlobal('fetch', vi.fn()
      .mockRejectedValueOnce(new TypeError('offline'))
      .mockRejectedValueOnce(new TypeError('offline')))

    await expect(apiRequest('/products')).rejects.toMatchObject({ status: null, kind: 'network' })
    await expect(apiRequest('/products', { method: 'POST', body: {} }))
      .rejects.toMatchObject({ status: null, kind: 'network' })
  })
})
