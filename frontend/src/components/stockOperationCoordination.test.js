import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  readSharedOperations,
  executeStockOperation,
  reconcileStockOperation,
  reserveStockOperation,
  STOCK_OPERATION_STORAGE_KEY,
  updateStockOperation,
} from './stockOperationCoordination.js'

function createLockManager() {
  const queues = new Map()
  return {
    request(name, _options, callback) {
      const previous = queues.get(name) || Promise.resolve()
      let release
      const gate = new Promise((resolve) => { release = resolve })
      const tail = previous.then(() => gate)
      queues.set(name, tail)
      return previous.then(callback).finally(() => {
        release()
        if (queues.get(name) === tail) queues.delete(name)
      })
    },
  }
}

function validBalance(overrides = {}) {
  return {
    product_id: 5,
    sku: 'SKU-5',
    name: 'Product 5',
    unit: 'each',
    quantity_on_hand: '2.000',
    ...overrides,
  }
}

function validMovement(overrides = {}) {
  return {
    id: 12,
    product_id: 5,
    movement_type: 'RECEIVE',
    quantity: '1.125',
    quantity_before: '0.875',
    quantity_after: '2.000',
    reason: 'Stock received',
    reference: null,
    created_at: '2026-12-08T10:00:00',
    ...overrides,
  }
}

function validMovementHistory(items = [], overrides = {}) {
  const total = items.length
  return {
    items,
    total,
    page: 1,
    page_size: 20,
    total_pages: total === 0 ? 0 : 1,
    has_next: false,
    has_previous: false,
    ...overrides,
  }
}

const maximumQuantity = '99999999999.999'

const validReconciliationBoundaryCases = [
  {
    name: 'zero balance',
    balance: () => validBalance({ quantity_on_hand: '0.000' }),
    movements: () => validMovementHistory(),
  },
  {
    name: 'maximum balance',
    balance: () => validBalance({ quantity_on_hand: maximumQuantity }),
    movements: () => validMovementHistory(),
  },
  {
    name: 'value immediately below the maximum',
    balance: () => validBalance({ quantity_on_hand: '99999999999.998' }),
    movements: () => validMovementHistory([validMovement({
      quantity: '99999999999.998',
      quantity_before: '0.000',
      quantity_after: '99999999999.998',
    })]),
  },
  {
    name: 'equivalent leading- and trailing-zero representations',
    balance: () => validBalance({ quantity_on_hand: '00099999999999.990' }),
    movements: () => validMovementHistory([validMovement({
      quantity: '99999999999.99',
      quantity_before: '000.000',
      quantity_after: '00099999999999.990',
    })]),
  },
  {
    name: 'minimum positive movement',
    balance: () => validBalance({ quantity_on_hand: '0.001' }),
    movements: () => validMovementHistory([validMovement({
      quantity: '0.001',
      quantity_before: '0.000',
      quantity_after: '0.001',
    })]),
  },
  {
    name: 'maximum movement values',
    balance: () => validBalance({ quantity_on_hand: maximumQuantity }),
    movements: () => validMovementHistory([validMovement({
      quantity: maximumQuantity,
      quantity_before: '0.000',
      quantity_after: maximumQuantity,
    })]),
  },
  {
    name: 'receive reaching the maximum from immediately below it',
    balance: () => validBalance({ quantity_on_hand: maximumQuantity }),
    movements: () => validMovementHistory([validMovement({
      quantity: '0.001',
      quantity_before: '99999999999.998',
      quantity_after: maximumQuantity,
    })]),
  },
  {
    name: 'a complete partial first page with two total movements',
    balance: () => validBalance(),
    movements: () => validMovementHistory([
      validMovement({ id: 1 }),
      validMovement({ id: 2 }),
    ]),
  },
  {
    name: 'a complete first page when more movements remain',
    balance: () => validBalance(),
    movements: () => validMovementHistory(
      Array.from({ length: 20 }, (_, index) => validMovement({ id: index + 1 })),
      { total: 25, page_size: 20, total_pages: 2, has_next: true },
    ),
  },
  {
    name: 'a leap-day timestamp',
    balance: () => validBalance(),
    movements: () => validMovementHistory([validMovement({
      created_at: '2000-02-29T23:59:59.999999Z',
    })]),
  },
  {
    name: 'positive and negative timezone offsets',
    balance: () => validBalance(),
    movements: () => validMovementHistory([
      validMovement({ id: 1, created_at: '2026-12-08T10:00:00+05:30' }),
      validMovement({ id: 2, created_at: '2026-12-08T10:00:00-05:30' }),
    ]),
  },
  {
    name: 'maximum page size with another page',
    balance: () => validBalance(),
    movements: () => validMovementHistory(
      Array.from({ length: 100 }, (_, index) => validMovement({ id: index + 1 })),
      { total: 101, page_size: 100, total_pages: 2, has_next: true },
    ),
  },
]

const validMovementArithmeticCases = [
  {
    name: 'RECEIVE',
    balance: '2.000',
    movement: {
      movement_type: 'RECEIVE',
      quantity: '1.125',
      quantity_before: '0.875',
      quantity_after: '2.000',
    },
  },
  {
    name: 'ISSUE without full depletion',
    balance: '1.750',
    movement: {
      movement_type: 'ISSUE',
      quantity: '1.250',
      quantity_before: '3.000',
      quantity_after: '1.750',
    },
  },
  {
    name: 'increasing ADJUSTMENT',
    balance: '5.250',
    movement: {
      movement_type: 'ADJUSTMENT',
      quantity: '5.250',
      quantity_before: '0.000',
      quantity_after: '5.250',
      reason: 'Opening count',
    },
  },
  {
    name: 'decreasing ADJUSTMENT',
    balance: '4.000',
    movement: {
      movement_type: 'ADJUSTMENT',
      quantity: '1.250',
      quantity_before: '5.250',
      quantity_after: '4.000',
      reason: 'Count correction',
    },
  },
]

const invalidReconciliationCases = [
  {
    name: 'a null balance',
    balance: () => null,
    movements: () => validMovementHistory(),
  },
  {
    name: 'a null movement history',
    balance: () => validBalance(),
    movements: () => null,
  },
  {
    name: 'an empty balance object',
    balance: () => ({}),
    movements: () => validMovementHistory(),
  },
  {
    name: 'an empty movement history object',
    balance: () => validBalance(),
    movements: () => ({}),
  },
  {
    name: 'a top-level movement array',
    balance: () => validBalance(),
    movements: () => [],
  },
  {
    name: 'malformed balance fields',
    balance: () => validBalance({ unit: '' }),
    movements: () => validMovementHistory(),
  },
  {
    name: 'an invalid balance decimal',
    balance: () => validBalance({ quantity_on_hand: 'not-a-decimal' }),
    movements: () => validMovementHistory(),
  },
  {
    name: 'a negative balance decimal',
    balance: () => validBalance({ quantity_on_hand: '-2.000' }),
    movements: () => validMovementHistory(),
  },
  {
    name: 'excess balance decimal precision',
    balance: () => validBalance({ quantity_on_hand: '2.0001' }),
    movements: () => validMovementHistory(),
  },
  {
    name: 'a balance above the backend maximum',
    balance: () => validBalance({ quantity_on_hand: '100000000000.000' }),
    movements: () => validMovementHistory(),
  },
  {
    name: 'a numeric balance representation',
    balance: () => validBalance({ quantity_on_hand: 2 }),
    movements: () => validMovementHistory(),
  },
  {
    name: 'a mismatched balance product ID',
    balance: () => validBalance({ product_id: 6 }),
    movements: () => validMovementHistory(),
  },
  {
    name: 'a malformed movement envelope',
    balance: () => validBalance(),
    movements: () => validMovementHistory([], { items: undefined }),
  },
  {
    name: 'malformed movement pagination metadata',
    balance: () => validBalance(),
    movements: () => validMovementHistory([], { total: '0' }),
  },
  {
    name: 'an incomplete movement item',
    balance: () => validBalance(),
    movements: () => validMovementHistory([validMovement({ created_at: undefined })]),
  },
  {
    name: 'an invalid movement timestamp',
    balance: () => validBalance(),
    movements: () => validMovementHistory([validMovement({ created_at: 'not-a-date' })]),
  },
  {
    name: 'an impossible calendar date',
    balance: () => validBalance(),
    movements: () => validMovementHistory([validMovement({ created_at: '2026-02-31T10:00:00' })]),
  },
  {
    name: 'February 30',
    balance: () => validBalance(),
    movements: () => validMovementHistory([validMovement({ created_at: '2026-02-30T10:00:00' })]),
  },
  {
    name: 'a leap day in a non-leap year',
    balance: () => validBalance(),
    movements: () => validMovementHistory([validMovement({ created_at: '2025-02-29T10:00:00' })]),
  },
  {
    name: 'a non-leap century day',
    balance: () => validBalance(),
    movements: () => validMovementHistory([validMovement({ created_at: '1900-02-29T10:00:00' })]),
  },
  {
    name: 'an invalid month',
    balance: () => validBalance(),
    movements: () => validMovementHistory([validMovement({ created_at: '2026-13-01T10:00:00' })]),
  },
  {
    name: 'an invalid hour',
    balance: () => validBalance(),
    movements: () => validMovementHistory([validMovement({ created_at: '2026-12-08T24:00:00' })]),
  },
  {
    name: 'an invalid minute',
    balance: () => validBalance(),
    movements: () => validMovementHistory([validMovement({ created_at: '2026-12-08T10:60:00' })]),
  },
  {
    name: 'an invalid second',
    balance: () => validBalance(),
    movements: () => validMovementHistory([validMovement({ created_at: '2026-12-08T10:00:60' })]),
  },
  {
    name: 'an invalid timezone offset',
    balance: () => validBalance(),
    movements: () => validMovementHistory([validMovement({ created_at: '2026-12-08T10:00:00+24:00' })]),
  },
  {
    name: 'year zero',
    balance: () => validBalance(),
    movements: () => validMovementHistory([validMovement({ created_at: '0000-01-01T00:00:00' })]),
  },
  {
    name: 'an invalid movement type',
    balance: () => validBalance(),
    movements: () => validMovementHistory([validMovement({ movement_type: 'TRANSFER' })]),
  },
  {
    name: 'a zero movement quantity',
    balance: () => validBalance(),
    movements: () => validMovementHistory([validMovement({ quantity: '0.000' })]),
  },
  {
    name: 'an invalid movement decimal',
    balance: () => validBalance(),
    movements: () => validMovementHistory([validMovement({ quantity: '-1.000' })]),
  },
  {
    name: 'excess movement decimal precision',
    balance: () => validBalance(),
    movements: () => validMovementHistory([validMovement({ quantity_after: '2.0001' })]),
  },
  {
    name: 'a movement quantity above the backend maximum',
    balance: () => validBalance(),
    movements: () => validMovementHistory([validMovement({ quantity: '100000000000.000' })]),
  },
  {
    name: 'inconsistent RECEIVE arithmetic',
    balance: () => validBalance(),
    movements: () => validMovementHistory([validMovement({
      quantity: '1.125',
      quantity_before: '0.875',
      quantity_after: '2.001',
    })]),
  },
  {
    name: 'inconsistent ISSUE arithmetic',
    balance: () => validBalance(),
    movements: () => validMovementHistory([validMovement({
      movement_type: 'ISSUE',
      quantity: '1.000',
      quantity_before: '2.000',
      quantity_after: '0.999',
    })]),
  },
  {
    name: 'ISSUE that would produce a negative balance',
    balance: () => validBalance(),
    movements: () => validMovementHistory([validMovement({
      movement_type: 'ISSUE',
      quantity: '1.001',
      quantity_before: '1.000',
      quantity_after: '0.000',
    })]),
  },
  {
    name: 'ADJUSTMENT with an incorrect magnitude',
    balance: () => validBalance(),
    movements: () => validMovementHistory([validMovement({
      movement_type: 'ADJUSTMENT',
      quantity: '0.999',
      quantity_before: '1.000',
      quantity_after: '2.000',
      reason: 'Count correction',
    })]),
  },
  {
    name: 'no-op ADJUSTMENT movement',
    balance: () => validBalance(),
    movements: () => validMovementHistory([validMovement({
      movement_type: 'ADJUSTMENT',
      quantity: '0.001',
      quantity_before: '1.000',
      quantity_after: '1.000',
      reason: 'Count confirmed',
    })]),
  },
  {
    name: 'RECEIVE arithmetic overflowing the maximum',
    balance: () => validBalance({ quantity_on_hand: maximumQuantity }),
    movements: () => validMovementHistory([validMovement({
      quantity: '0.001',
      quantity_before: maximumQuantity,
      quantity_after: maximumQuantity,
    })]),
  },
  {
    name: 'a before quantity above the backend maximum',
    balance: () => validBalance(),
    movements: () => validMovementHistory([validMovement({ quantity_before: '100000000000.000' })]),
  },
  {
    name: 'an after quantity above the backend maximum',
    balance: () => validBalance(),
    movements: () => validMovementHistory([validMovement({ quantity_after: '100000000000.000' })]),
  },
  {
    name: 'a numeric movement quantity representation',
    balance: () => validBalance(),
    movements: () => validMovementHistory([validMovement({ quantity: 1.125 })]),
  },
  {
    name: 'a mismatched movement product ID',
    balance: () => validBalance(),
    movements: () => validMovementHistory([validMovement({ product_id: 6 })]),
  },
  {
    name: 'an empty history with a positive total',
    balance: () => validBalance(),
    movements: () => validMovementHistory([], { total: 1, total_pages: 1 }),
  },
  {
    name: 'an incomplete first page when total is two',
    balance: () => validBalance(),
    movements: () => validMovementHistory([validMovement()], { total: 2 }),
  },
  {
    name: 'page size zero',
    balance: () => validBalance(),
    movements: () => validMovementHistory([], { page_size: 0 }),
  },
  {
    name: 'page size above the API maximum',
    balance: () => validBalance(),
    movements: () => validMovementHistory([], { page_size: 101 }),
  },
]

beforeEach(() => {
  localStorage.clear()
  Object.defineProperty(navigator, 'locks', { configurable: true, value: createLockManager() })
})

afterEach(() => {
  vi.restoreAllMocks()
  localStorage.clear()
  delete navigator.locks
})

describe('cross-tab stock operation coordination', () => {
  it('atomically permits only one simultaneous reservation for the same product', async () => {
    const results = await Promise.all([
      reserveStockOperation('5', 'tab-a-operation'),
      reserveStockOperation('5', 'tab-b-operation'),
    ])
    expect(results.filter(Boolean)).toHaveLength(1)
    expect(readSharedOperations().get('5')).toMatchObject({ status: 'pending' })
  })

  it('holds same-product exclusion until the first stock POST settles', async () => {
    let finishFirst
    let firstStarted
    const started = new Promise((resolve) => { firstStarted = resolve })
    const first = executeStockOperation('5', 'tab-a', () => {}, () => {
      firstStarted()
      return new Promise((resolve) => { finishFirst = resolve })
    })
    await started
    const secondSubmit = vi.fn(async () => ({ saved: true }))
    const second = executeStockOperation('5', 'tab-b', () => {}, secondSubmit)
    await Promise.resolve()
    expect(secondSubmit).not.toHaveBeenCalled()
    finishFirst({ saved: true })
    expect(await first).toMatchObject({ ok: true })
    expect(await second).toMatchObject({ ok: false, reason: 'already-locked' })
    expect(secondSubmit).not.toHaveBeenCalled()
  })

  it('allows stock POSTs for different products to progress concurrently', async () => {
    const startedProducts = []
    const finishers = new Map()
    const complete = (productId) => new Promise((resolve) => {
      startedProducts.push(productId)
      finishers.set(productId, resolve)
    })
    const first = executeStockOperation('5', 'operation-5', () => {}, () => complete('5'))
    const second = executeStockOperation('6', 'operation-6', () => {}, () => complete('6'))
    await vi.waitFor(() => expect(startedProducts.sort()).toEqual(['5', '6']))
    finishers.get('5')({ ok: true })
    finishers.get('6')({ ok: true })
    expect((await Promise.all([first, second])).every((result) => result.ok)).toBe(true)
  })

  it('serializes shared-state writes while allowing different products to reserve independently', async () => {
    const results = await Promise.all([
      reserveStockOperation('5', 'operation-5'),
      reserveStockOperation('6', 'operation-6'),
    ])
    expect(results).toEqual([true, true])
    expect([...readSharedOperations().keys()].sort()).toEqual(['5', '6'])
  })

  it('keeps a reservation after a simulated tab close and restores it from shared storage', async () => {
    await reserveStockOperation('5', 'closed-tab-operation')
    const restored = readSharedOperations()
    expect(restored.get('5')).toMatchObject({ operationId: 'closed-tab-operation', status: 'pending' })
    expect(await reserveStockOperation('5', 'new-tab-operation')).toBe(false)
  })

  it.each([
    {
      name: 'balance',
      balance: async () => { throw new Error('balance unavailable') },
      movements: async () => validMovementHistory(),
    },
    {
      name: 'movement history',
      balance: async () => validBalance(),
      movements: async () => { throw new Error('history unavailable') },
    },
  ])('retains a marker and skips beforeRelease when the $name refresh rejects', async ({ balance, movements }) => {
    await reserveStockOperation('5', 'uncertain-operation')
    await updateStockOperation('5', 'uncertain-operation', 'uncertain')
    const beforeRelease = vi.fn()
    const result = await reconcileStockOperation('5', 'uncertain-operation', {
      balance,
      movements,
      beforeRelease,
    })
    expect(result).toMatchObject({ ok: false, reason: 'refresh-failed' })
    expect(readSharedOperations().get('5')).toMatchObject({ operationId: 'uncertain-operation', status: 'uncertain' })
    expect(beforeRelease).not.toHaveBeenCalled()
  })

  it.each(invalidReconciliationCases)('retains the marker for $name', async ({ balance, movements }) => {
    await reserveStockOperation('5', 'uncertain-operation')
    await updateStockOperation('5', 'uncertain-operation', 'uncertain')
    const beforeRelease = vi.fn()
    const result = await reconcileStockOperation('5', 'uncertain-operation', {
      balance,
      movements,
      beforeRelease,
    })

    expect(result).toMatchObject({ ok: false, reason: 'refresh-failed' })
    expect(readSharedOperations().get('5')).toMatchObject({
      operationId: 'uncertain-operation',
      status: 'uncertain',
    })
    expect(beforeRelease).not.toHaveBeenCalled()
  })

  it.each(validReconciliationBoundaryCases)('releases the marker for valid $name', async ({ balance, movements }) => {
    await reserveStockOperation('5', 'boundary-operation')
    await updateStockOperation('5', 'boundary-operation', 'uncertain')
    const beforeRelease = vi.fn()
    const result = await reconcileStockOperation('5', 'boundary-operation', {
      balance,
      movements,
      beforeRelease,
    })

    expect(result).toMatchObject({ ok: true })
    expect(readSharedOperations().has('5')).toBe(false)
    expect(beforeRelease).toHaveBeenCalledOnce()
  })

  it.each(validMovementArithmeticCases)('releases the marker for valid $name arithmetic', async ({ balance, movement }) => {
    await reserveStockOperation('5', 'valid-arithmetic-operation')
    await updateStockOperation('5', 'valid-arithmetic-operation', 'uncertain')
    const beforeRelease = vi.fn()
    const result = await reconcileStockOperation('5', 'valid-arithmetic-operation', {
      balance: async () => validBalance({ quantity_on_hand: balance }),
      movements: async () => validMovementHistory([validMovement(movement)]),
      beforeRelease,
    })

    expect(result).toMatchObject({ ok: true })
    expect(readSharedOperations().has('5')).toBe(false)
    expect(beforeRelease).toHaveBeenCalledOnce()
  })

  it('releases the uncertain marker when an issue depletes stock to zero', async () => {
    await reserveStockOperation('5', 'depleted-stock-operation')
    await updateStockOperation('5', 'depleted-stock-operation', 'uncertain')
    const beforeRelease = vi.fn()
    const result = await reconcileStockOperation('5', 'depleted-stock-operation', {
      balance: async () => validBalance({ quantity_on_hand: '0.000' }),
      movements: async () => validMovementHistory([validMovement({
        movement_type: 'ISSUE',
        quantity: '2.000',
        quantity_before: '2.000',
        quantity_after: '0.000',
      })]),
      beforeRelease,
    })

    expect(result).toMatchObject({ ok: true })
    expect(readSharedOperations().has('5')).toBe(false)
    expect(beforeRelease).toHaveBeenCalledOnce()
  })

  it('accepts a complete empty movement history when total is zero', async () => {
    await reserveStockOperation('5', 'empty-history-operation')
    await updateStockOperation('5', 'empty-history-operation', 'uncertain')
    const beforeRelease = vi.fn()
    const result = await reconcileStockOperation('5', 'empty-history-operation', {
      balance: async () => validBalance(),
      movements: async () => validMovementHistory(),
      beforeRelease,
    })

    expect(result).toMatchObject({ ok: true, snapshot: { movements: { items: [], total: 0 } } })
    expect(readSharedOperations().has('5')).toBe(false)
    expect(beforeRelease).toHaveBeenCalledOnce()
  })

  it('retains the marker for a server error whose mutation outcome is not definitive', async () => {
    await expect(executeStockOperation('5', 'server-error', () => {}, async () => {
      throw { status: 503, kind: 'http' }
    })).rejects.toMatchObject({ status: 503 })
    expect(readSharedOperations().get('5')).toMatchObject({ operationId: 'server-error', status: 'uncertain' })
  })

  it('releases the reservation after a definitive validation rejection', async () => {
    await expect(executeStockOperation('5', 'validation-rejection', () => {}, async () => {
      throw { status: 422, kind: 'http' }
    })).rejects.toMatchObject({ status: 422 })
    expect(readSharedOperations().has('5')).toBe(false)
  })

  it('retains a marker when legacy-session cleanup fails after both reads', async () => {
    await reserveStockOperation('5', 'legacy-5')
    await expect(reconcileStockOperation('5', 'legacy-5', {
      balance: async () => validBalance(),
      movements: async () => validMovementHistory(),
      beforeRelease: () => { throw new Error('session storage removal failed') },
    })).rejects.toThrow(/removal failed/i)
    expect(readSharedOperations().get('5').operationId).toBe('legacy-5')
  })

  it('clears only the matching marker after both reconciliation reads succeed', async () => {
    await reserveStockOperation('5', 'confirmed-operation')
    await updateStockOperation('5', 'confirmed-operation', 'confirmed')
    const result = await reconcileStockOperation('5', 'confirmed-operation', {
      balance: async () => validBalance({ quantity_on_hand: '1.125' }),
      movements: async () => validMovementHistory([validMovement({
        quantity: '1.125',
        quantity_before: '0.000',
        quantity_after: '1.125',
      })]),
    })
    expect(result).toMatchObject({ ok: true, snapshot: { balance: { quantity_on_hand: '1.125' } } })
    expect(readSharedOperations().has('5')).toBe(false)
  })

  it('does not let a stale reconciliation remove a newer operation marker', async () => {
    await reserveStockOperation('5', 'old-operation')
    let resolveBalance
    let resolveMovements
    const reconciliation = reconcileStockOperation('5', 'old-operation', {
      balance: () => new Promise((resolve) => { resolveBalance = resolve }),
      movements: () => new Promise((resolve) => { resolveMovements = resolve }),
    })
    await vi.waitFor(() => expect(resolveBalance).toBeTypeOf('function'))
    localStorage.setItem(STOCK_OPERATION_STORAGE_KEY, JSON.stringify({
      version: 1,
      operations: [{ productId: '5', operationId: 'new-operation', status: 'pending' }],
    }))
    resolveBalance(validBalance({ quantity_on_hand: '1.000' }))
    resolveMovements(validMovementHistory())
    expect(await reconciliation).toMatchObject({ ok: false, reason: 'stale' })
    expect(readSharedOperations().get('5').operationId).toBe('new-operation')
  })

  it('fails closed when Web Locks are unavailable', async () => {
    delete navigator.locks
    expect(() => reserveStockOperation('5', 'operation')).toThrow(/coordination is unavailable/i)
  })

  it('fails closed for malformed shared state and storage write failures', async () => {
    localStorage.setItem(STOCK_OPERATION_STORAGE_KEY, '{bad json')
    await expect(reserveStockOperation('5', 'operation')).rejects.toThrow()
    localStorage.clear()
    localStorage.setItem(STOCK_OPERATION_STORAGE_KEY, JSON.stringify({
      version: 1,
      operations: [{ productId: '5', operationId: 'bad', status: 'pending', balance: '99.000' }],
    }))
    await expect(reserveStockOperation('6', 'operation')).rejects.toThrow()
    localStorage.clear()
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new Error('storage denied') })
    await expect(reserveStockOperation('5', 'operation')).rejects.toThrow()
  })

  it('does not clear a marker when shared-state removal cannot be persisted', async () => {
    await reserveStockOperation('5', 'operation')
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new Error('storage denied') })
    await expect(reconcileStockOperation('5', 'operation', {
      balance: async () => validBalance({ quantity_on_hand: '1.000' }),
      movements: async () => validMovementHistory(),
    })).rejects.toThrow()
    expect(readSharedOperations().get('5').operationId).toBe('operation')
  })
})
