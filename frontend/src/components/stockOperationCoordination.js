export const STOCK_OPERATION_STORAGE_KEY = 'stockwise.inventory.operations.v1'

const STORAGE_VERSION = 1
const MAX_QUANTITY_MILLI = '99999999999999'
const ZERO_QUANTITY_MILLI = '0'

function lockManager() {
  const manager = globalThis.navigator?.locks
  if (!manager || typeof manager.request !== 'function') {
    throw new Error('Cross-tab stock-operation coordination is unavailable.')
  }
  return manager
}

function decodeState(serialized) {
  if (serialized === null) return new Map()
  const parsed = JSON.parse(serialized)
  if (parsed?.version !== STORAGE_VERSION || !Array.isArray(parsed.operations)
    || Object.keys(parsed).some((key) => !['version', 'operations'].includes(key))) {
    throw new Error('Shared stock-operation state is malformed.')
  }
  const operations = new Map()
  for (const entry of parsed.operations) {
    if (!entry || typeof entry.productId !== 'string' || !entry.productId
      || typeof entry.operationId !== 'string' || !entry.operationId
      || !['pending', 'uncertain', 'confirmed'].includes(entry.status)
      || Object.keys(entry).some((key) => !['productId', 'operationId', 'status'].includes(key))
      || operations.has(entry.productId)) {
      throw new Error('Shared stock-operation state is malformed.')
    }
    operations.set(entry.productId, {
      productId: entry.productId,
      operationId: entry.operationId,
      status: entry.status,
    })
  }
  return operations
}

export function readSharedOperations(storage = globalThis.localStorage) {
  return decodeState(storage.getItem(STOCK_OPERATION_STORAGE_KEY))
}

function writeSharedOperations(operations, storage = globalThis.localStorage) {
  const value = JSON.stringify({ version: STORAGE_VERSION, operations: [...operations.values()] })
  storage.setItem(STOCK_OPERATION_STORAGE_KEY, value)
  // Read-back catches silent or partial storage failures before controls can unlock.
  decodeState(storage.getItem(STOCK_OPERATION_STORAGE_KEY))
}

function withProductLock(productId, callback) {
  return lockManager().request(`stockwise-inventory-product-${productId}`, { mode: 'exclusive' }, callback)
}

function withStateLock(callback) {
  return lockManager().request('stockwise-inventory-shared-state', { mode: 'exclusive' }, callback)
}

export function isUncertainStockOutcome(error) {
  return error?.kind === 'uncertain'
    || !Number.isInteger(error?.status)
    || error.status === 408
    || error.status >= 500
}

export function reserveStockOperation(productId, operationId, legacyUnresolved = false) {
  const key = String(productId)
  return withProductLock(key, () => withStateLock(() => {
    const operations = readSharedOperations()
    if (operations.has(key)) return false
    if (legacyUnresolved) {
      operations.set(key, { productId: key, operationId: `legacy-${operationId}`, status: 'uncertain' })
      writeSharedOperations(operations)
      return false
    }
    operations.set(key, { productId: key, operationId, status: 'pending' })
    writeSharedOperations(operations)
    return true
  }))
}

export function executeStockOperation(productId, operationId, onReserved, submit) {
  const key = String(productId)
  return withProductLock(key, async () => {
    const reserved = await withStateLock(() => {
      const operations = readSharedOperations()
      if (operations.has(key)) return false
      operations.set(key, { productId: key, operationId, status: 'pending' })
      writeSharedOperations(operations)
      return true
    })
    if (!reserved) return { ok: false, reason: 'already-locked' }
    onReserved()

    try {
      const result = await submit()
      let statusPersisted = true
      try {
        statusPersisted = await withStateLock(() => {
          const operations = readSharedOperations()
          const current = operations.get(key)
          if (!current || current.operationId !== operationId) return false
          operations.set(key, { ...current, status: 'confirmed' })
          writeSharedOperations(operations)
          return true
        })
      } catch {
        statusPersisted = false
      }
      return { ok: true, result, operationId, statusPersisted }
    } catch (error) {
      const uncertain = isUncertainStockOutcome(error)
      try {
        await withStateLock(() => {
          const operations = readSharedOperations()
          const current = operations.get(key)
          if (!current || current.operationId !== operationId) return
          if (uncertain) {
            operations.set(key, { ...current, status: 'uncertain' })
          } else {
            operations.delete(key)
          }
          writeSharedOperations(operations)
        })
      } catch {
        // Keep the already-persisted pending marker and fail closed on storage errors.
      }
      throw error
    }
  })
}

export function updateStockOperation(productId, operationId, status) {
  const key = String(productId)
  return withProductLock(key, () => withStateLock(() => {
    const operations = readSharedOperations()
    const current = operations.get(key)
    if (!current || current.operationId !== operationId) return false
    operations.set(key, { ...current, status })
    writeSharedOperations(operations)
    return true
  }))
}

export function releaseStockOperation(productId, operationId) {
  const key = String(productId)
  return withProductLock(key, () => withStateLock(() => {
    const operations = readSharedOperations()
    const current = operations.get(key)
    if (!current || current.operationId !== operationId) return false
    operations.delete(key)
    writeSharedOperations(operations)
    return true
  }))
}

function isRecord(value) {
  if (value === null || typeof value !== 'object' || Array.isArray(value)) return false
  const prototype = Object.getPrototypeOf(value)
  return prototype === Object.prototype || prototype === null
}

function isSafeIntegerAtLeast(value, minimum) {
  return Number.isSafeInteger(value) && value >= minimum
}

function quantityToMilliString(value) {
  if (typeof value !== 'string') return null
  const match = /^(\d+)(?:\.(\d{1,3}))?$/.exec(value)
  if (!match) return null

  const whole = match[1].replace(/^0+(?=\d)/, '')
  const fraction = (match[2] || '').padEnd(3, '0')
  return `${whole}${fraction}`.replace(/^0+(?=\d)/, '')
}

function isValidQuantity(value, { allowZero }) {
  const milliValue = quantityToMilliString(value)
  if (milliValue === null || (!allowZero && milliValue === ZERO_QUANTITY_MILLI)) return false
  return milliValue.length < MAX_QUANTITY_MILLI.length
    || (milliValue.length === MAX_QUANTITY_MILLI.length && milliValue <= MAX_QUANTITY_MILLI)
}

function isValidMovementArithmetic(value) {
  const quantityMilli = quantityToMilliString(value.quantity)
  const beforeMilli = quantityToMilliString(value.quantity_before)
  const afterMilli = quantityToMilliString(value.quantity_after)
  if (quantityMilli === null || beforeMilli === null || afterMilli === null) return false

  const quantity = BigInt(quantityMilli)
  const before = BigInt(beforeMilli)
  const after = BigInt(afterMilli)
  const maximum = BigInt(MAX_QUANTITY_MILLI)

  switch (value.movement_type) {
    case 'RECEIVE': {
      const expectedAfter = before + quantity
      return expectedAfter <= maximum && after === expectedAfter
    }
    case 'ISSUE': {
      const expectedAfter = before - quantity
      return expectedAfter >= BigInt(ZERO_QUANTITY_MILLI)
        && expectedAfter <= maximum
        && after === expectedAfter
    }
    case 'ADJUSTMENT': {
      const difference = before >= after ? before - after : after - before
      return before !== after && difference <= maximum && quantity === difference
    }
    default:
      return false
  }
}

function isValidBalanceResponse(value, productId) {
  return isRecord(value)
    && isSafeIntegerAtLeast(value.product_id, 1)
    && value.product_id === Number(productId)
    && typeof value.sku === 'string'
    && Boolean(value.sku.trim())
    && typeof value.name === 'string'
    && Boolean(value.name.trim())
    && typeof value.unit === 'string'
    && Boolean(value.unit.trim())
    && isValidQuantity(value.quantity_on_hand, { allowZero: true })
}

function isValidTimestamp(value) {
  const match = typeof value === 'string'
    ? /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(?:\.(\d{1,6}))?(Z|[+-]\d{2}:\d{2})?$/.exec(value)
    : null
  if (!match) return false

  const year = Number(match[1])
  const month = Number(match[2])
  const day = Number(match[3])
  const hour = Number(match[4])
  const minute = Number(match[5])
  const second = Number(match[6])
  if (year < 1 || month < 1 || month > 12 || hour > 23 || minute > 59 || second > 59) {
    return false
  }

  const leapYear = year % 4 === 0 && (year % 100 !== 0 || year % 400 === 0)
  const daysPerMonth = [31, leapYear ? 29 : 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
  if (day < 1 || day > daysPerMonth[month - 1]) return false

  const timezone = match[8]
  if (timezone && timezone !== 'Z') {
    const offsetHour = Number(timezone.slice(1, 3))
    const offsetMinute = Number(timezone.slice(4, 6))
    if (offsetHour > 23 || offsetMinute > 59) return false
  }
  return true
}

function isValidMovementItem(value, productId) {
  return isRecord(value)
    && isSafeIntegerAtLeast(value.id, 1)
    && isSafeIntegerAtLeast(value.product_id, 1)
    && value.product_id === Number(productId)
    && ['RECEIVE', 'ISSUE', 'ADJUSTMENT'].includes(value.movement_type)
    && isValidQuantity(value.quantity, { allowZero: false })
    && isValidQuantity(value.quantity_before, { allowZero: true })
    && isValidQuantity(value.quantity_after, { allowZero: true })
    && isValidMovementArithmetic(value)
    && (value.reason === null || typeof value.reason === 'string')
    && (value.reference === null || typeof value.reference === 'string')
    && isValidTimestamp(value.created_at)
}

function isValidMovementHistoryResponse(value, productId) {
  if (!isRecord(value) || !Array.isArray(value.items)) return false
  if (
    !isSafeIntegerAtLeast(value.total, 0)
    || !isSafeIntegerAtLeast(value.page, 1)
    || value.page !== 1
    || !isSafeIntegerAtLeast(value.page_size, 1)
    || value.page_size > 100
    || !isSafeIntegerAtLeast(value.total_pages, 0)
    || typeof value.has_next !== 'boolean'
    || typeof value.has_previous !== 'boolean'
  ) {
    return false
  }

  const expectedTotalPages = value.total === 0 ? 0 : Math.ceil(value.total / value.page_size)
  const expectedItemCount = Math.min(value.total, value.page_size)
  if (
    value.total_pages !== expectedTotalPages
    || value.items.length !== expectedItemCount
    || value.items.length > value.page_size
    || value.items.length > value.total
    || (value.total === 0 && value.items.length !== 0)
    || (value.total > 0 && value.items.length === 0)
    || value.has_next !== (value.page < value.total_pages)
    || value.has_previous !== (value.page > 1 && value.total_pages > 0)
  ) {
    return false
  }

  return value.items.every((item) => isValidMovementItem(item, productId))
}

export function reconcileStockOperation(productId, operationId, refresh) {
  const key = String(productId)
  return withProductLock(key, async () => {
    const operations = readSharedOperations()
    const current = operations.get(key)
    if (!current || current.operationId !== operationId) {
      return { ok: false, reason: 'stale' }
    }
    const [balanceResult, movementsResult] = await Promise.allSettled([
      refresh.balance(),
      refresh.movements(),
    ])
    if (balanceResult.status === 'rejected' || movementsResult.status === 'rejected') {
      return { ok: false, reason: 'refresh-failed' }
    }

    // Validate and release only the matching marker while shared state is locked.
    return withStateLock(() => {
      const latest = readSharedOperations()
      if (latest.get(key)?.operationId !== operationId) return { ok: false, reason: 'stale' }
      if (
        !isValidBalanceResponse(balanceResult.value, key)
        || !isValidMovementHistoryResponse(movementsResult.value, key)
      ) {
        return { ok: false, reason: 'refresh-failed' }
      }
      refresh.beforeRelease?.()
      latest.delete(key)
      writeSharedOperations(latest)
      return {
        ok: true,
        snapshot: { balance: balanceResult.value, movements: movementsResult.value },
      }
    })
  })
}

export function parseLegacySessionIds(storage = globalThis.sessionStorage) {
  const serialized = storage.getItem('stockwise.inventory.unresolved-products.v1')
  if (serialized === null) return []
  const parsed = JSON.parse(serialized)
  if (!Array.isArray(parsed) || parsed.some((id) => typeof id !== 'string' || !id)) {
    throw new Error('Legacy unresolved stock-operation state is malformed.')
  }
  return [...new Set(parsed)]
}
