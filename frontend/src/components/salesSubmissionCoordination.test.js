import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  clearConflictedSaleAfterReview,
  executeSaleSubmission,
  PENDING_SALE_STORAGE_KEY,
  readPendingSale,
} from './salesSubmissionCoordination.js'

const payload = {
  items: [{ product_id: 5, quantity: '1.000', unit_price: '2.50' }],
}
const payloadJson = JSON.stringify(payload)
const idempotencyKey = 'same-key-for-the-original-sale'

beforeEach(() => {
  localStorage.clear()
  Object.defineProperty(navigator, 'locks', {
    configurable: true,
    value: { request: (_name, _options, callback) => callback({ name: 'sale-lock' }) },
  })
})

afterEach(() => {
  localStorage.clear()
  delete navigator.locks
  vi.restoreAllMocks()
})

describe('sales submission recovery', () => {
  it('stores an uncertain request and replays its exact payload and key only when called', async () => {
    const submit = vi.fn()
      .mockRejectedValueOnce({ status: null, kind: 'network' })
      .mockResolvedValueOnce({ id: 21 })
    const onState = vi.fn()

    await expect(executeSaleSubmission({
      action: 'new',
      ownerUserId: 7,
      idempotencyKey,
      payloadJson,
      submit,
      onState,
    })).rejects.toMatchObject({ kind: 'network' })

    expect(submit).toHaveBeenCalledTimes(1)
    expect(readPendingSale()).toMatchObject({
      ownerUserId: 7,
      idempotencyKey,
      payloadJson,
      status: 'uncertain',
    })
    expect(localStorage.getItem(PENDING_SALE_STORAGE_KEY)).not.toBeNull()

    const replay = await executeSaleSubmission({
      action: 'replay',
      ownerUserId: 7,
      submit,
      onState,
    })

    expect(replay).toEqual({ kind: 'completed', result: { id: 21 } })
    expect(submit).toHaveBeenCalledTimes(2)
    expect(submit).toHaveBeenNthCalledWith(2, payload, idempotencyKey)
    expect(localStorage.getItem(PENDING_SALE_STORAGE_KEY)).toBeNull()
  })

  it('does not submit, replay, or clear a marker when the submission lock is busy', async () => {
    const marker = {
      version: 1,
      ownerUserId: 7,
      idempotencyKey,
      payloadJson,
      status: 'conflict',
    }
    const savedMarker = JSON.stringify(marker)
    localStorage.setItem(PENDING_SALE_STORAGE_KEY, savedMarker)
    const lockRequest = vi.fn((_name, _options, callback) => callback(null))
    navigator.locks.request = lockRequest
    const submit = vi.fn()

    const newSale = await executeSaleSubmission({
      action: 'new',
      ownerUserId: 7,
      idempotencyKey: 'replacement-sale-key-123',
      payloadJson,
      submit,
    })
    const replay = await executeSaleSubmission({
      action: 'replay',
      ownerUserId: 7,
      submit,
    })
    const cleared = await clearConflictedSaleAfterReview(7)

    expect(newSale).toEqual({ kind: 'busy' })
    expect(replay).toEqual({ kind: 'busy' })
    expect(cleared).toBe(false)
    expect(submit).not.toHaveBeenCalled()
    expect(lockRequest).toHaveBeenCalledTimes(3)
    expect(localStorage.getItem(PENDING_SALE_STORAGE_KEY)).toBe(savedMarker)
  })

  it.each([401, 403])(
    'preserves the unresolved sale after replay receives HTTP %i',
    async (status) => {
      const submit = vi.fn()
        .mockRejectedValueOnce({ status: null, kind: 'network' })
        .mockRejectedValueOnce({ status, kind: 'http', detail: 'Authorization required.' })
        .mockResolvedValueOnce({ id: 21 })

      await expect(executeSaleSubmission({
        action: 'new',
        ownerUserId: 7,
        idempotencyKey,
        payloadJson,
        submit,
      })).rejects.toMatchObject({ kind: 'network' })

      const savedMarker = localStorage.getItem(PENDING_SALE_STORAGE_KEY)
      await expect(executeSaleSubmission({
        action: 'replay',
        ownerUserId: 7,
        submit,
      })).rejects.toMatchObject({
        status,
        kind: 'http',
        detail: expect.stringContaining('sale outcome remains unresolved'),
      })

      expect(submit).toHaveBeenCalledTimes(2)
      expect(submit).toHaveBeenNthCalledWith(2, payload, idempotencyKey)
      expect(localStorage.getItem(PENDING_SALE_STORAGE_KEY)).toBe(savedMarker)
      expect(readPendingSale()).toMatchObject({
        ownerUserId: 7,
        idempotencyKey,
        payloadJson,
        status: 'uncertain',
      })

      const replay = await executeSaleSubmission({
        action: 'replay',
        ownerUserId: 7,
        submit,
      })
      expect(replay).toEqual({ kind: 'completed', result: { id: 21 } })
      expect(submit).toHaveBeenCalledTimes(3)
      expect(submit).toHaveBeenNthCalledWith(3, payload, idempotencyKey)
      expect(readPendingSale()).toBeNull()
    },
  )

  it.each([401, 403, 422])(
    'clears a new sale marker after a definitive HTTP %i rejection',
    async (status) => {
      const submit = vi.fn()
        .mockRejectedValueOnce({ status, kind: 'http', detail: 'Sale request rejected.' })
        .mockResolvedValueOnce({ id: 22 })

      await expect(executeSaleSubmission({
        action: 'new',
        ownerUserId: 7,
        idempotencyKey,
        payloadJson,
        submit,
      })).rejects.toMatchObject({ status })

      expect(readPendingSale()).toBeNull()
      const retry = await executeSaleSubmission({
        action: 'new',
        ownerUserId: 7,
        idempotencyKey: 'replacement-key-for-sale',
        payloadJson,
        submit,
      })
      expect(retry).toEqual({ kind: 'completed', result: { id: 22 } })
      expect(submit).toHaveBeenCalledTimes(2)
    },
  )

  it('does not submit a pending sale as another owner', async () => {
    const submit = vi.fn()
    localStorage.setItem(PENDING_SALE_STORAGE_KEY, JSON.stringify({
      version: 1,
      ownerUserId: 7,
      idempotencyKey,
      payloadJson,
      status: 'uncertain',
    }))

    const result = await executeSaleSubmission({
      action: 'replay',
      ownerUserId: 8,
      submit,
    })

    expect(result.kind).toBe('blocked')
    expect(result.reason).toBe('different-owner')
    expect(submit).not.toHaveBeenCalled()
  })

  it('keeps idempotency conflicts blocked until the original owner clears them after review', async () => {
    const submit = vi.fn().mockRejectedValue({
      status: 409,
      detail: 'The Idempotency-Key was already used with a different sale payload.',
    })

    await expect(executeSaleSubmission({
      action: 'new',
      ownerUserId: 7,
      idempotencyKey,
      payloadJson,
      submit,
    })).rejects.toMatchObject({ status: 409 })

    expect(readPendingSale()).toMatchObject({ status: 'conflict', ownerUserId: 7 })
    const replay = await executeSaleSubmission({
      action: 'replay',
      ownerUserId: 7,
      submit,
    })
    expect(replay).toMatchObject({ kind: 'blocked', reason: 'conflict' })
    expect(submit).toHaveBeenCalledTimes(1)

    expect(await clearConflictedSaleAfterReview(8)).toBe(false)
    expect(readPendingSale()).not.toBeNull()
    expect(await clearConflictedSaleAfterReview(7)).toBe(true)
    expect(readPendingSale()).toBeNull()
  })

  it('keeps a confirmed sale replayable when its local marker cannot be cleared', async () => {
    let storedValue = null
    const storage = {
      getItem: () => storedValue,
      setItem: (_key, value) => { storedValue = value },
      removeItem: () => { throw new Error('Storage removal failed.') },
    }
    const submit = vi.fn().mockResolvedValue({ id: 21 })

    const outcome = await executeSaleSubmission({
      action: 'new',
      ownerUserId: 7,
      idempotencyKey,
      payloadJson,
      submit,
      storage,
    })

    expect(outcome.kind).toBe('completed-pending')
    expect(submit).toHaveBeenCalledTimes(1)
    expect(readPendingSale(storage)).toMatchObject({
      idempotencyKey,
      payloadJson,
      status: 'pending',
    })
  })
})
