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
})
