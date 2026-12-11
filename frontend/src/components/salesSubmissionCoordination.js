export const PENDING_SALE_STORAGE_KEY = 'stockwise.sales.pending.v1'

const STORAGE_VERSION = 1
const SUBMISSION_LOCK = 'stockwise-sales-pending-submission'
const IDEMPOTENCY_KEY_PATTERN = /^[A-Za-z0-9_-]{16,128}$/
const IDEMPOTENCY_CONFLICT =
  'The Idempotency-Key was already used with a different sale payload.'

export class SalesCoordinationError extends Error {
  constructor(message) {
    super(message)
    this.name = 'SalesCoordinationError'
  }
}

function isRecord(value) {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
    && (Object.getPrototypeOf(value) === Object.prototype || Object.getPrototypeOf(value) === null)
}

function hasOnlyKeys(value, allowed) {
  return Object.keys(value).every((key) => allowed.includes(key))
}

function isDecimalText(value, maxDecimalPlaces, allowZero) {
  if (typeof value !== 'string' || !/^\d+(?:\.\d+)?$/.test(value)) return false
  const [whole, fraction = ''] = value.split('.')
  if (fraction.length > maxDecimalPlaces) return false
  const significantDigits = whole.replace(/^0+/, '').length + fraction.length
  if (significantDigits > (maxDecimalPlaces === 3 ? 14 : 12)) return false
  const scaled = BigInt(`${whole}${fraction.padEnd(maxDecimalPlaces, '0')}`)
  return allowZero || scaled > 0n
}

function isSalePayload(value) {
  if (
    !isRecord(value)
    || !hasOnlyKeys(value, ['items', 'reference'])
    || !Array.isArray(value.items)
    || value.items.length === 0
    || (value.reference !== undefined
      && value.reference !== null
      && (typeof value.reference !== 'string' || value.reference.length > 200))
  ) {
    return false
  }

  return value.items.every((item) => isRecord(item)
    && Object.keys(item).length === 3
    && hasOnlyKeys(item, ['product_id', 'quantity', 'unit_price'])
    && Number.isSafeInteger(item.product_id)
    && item.product_id > 0
    && isDecimalText(item.quantity, 3, false)
    && isDecimalText(item.unit_price, 2, true))
}

function decodePendingSale(serialized) {
  if (serialized === null) return null
  const value = JSON.parse(serialized)
  const expectedKeys = ['version', 'ownerUserId', 'idempotencyKey', 'payloadJson', 'status']
  if (
    !isRecord(value)
    || Object.keys(value).length !== expectedKeys.length
    || !hasOnlyKeys(value, expectedKeys)
    || value.version !== STORAGE_VERSION
    || !Number.isSafeInteger(value.ownerUserId)
    || value.ownerUserId < 1
    || typeof value.idempotencyKey !== 'string'
    || !IDEMPOTENCY_KEY_PATTERN.test(value.idempotencyKey)
    || typeof value.payloadJson !== 'string'
    || !['pending', 'uncertain', 'conflict'].includes(value.status)
  ) {
    throw new SalesCoordinationError('Saved sale recovery data is malformed.')
  }

  let payload
  try {
    payload = JSON.parse(value.payloadJson)
  } catch {
    throw new SalesCoordinationError('Saved sale recovery data is malformed.')
  }
  if (!isSalePayload(payload) || JSON.stringify(payload) !== value.payloadJson) {
    throw new SalesCoordinationError('Saved sale recovery data is malformed.')
  }
  return { ...value, payload }
}

function storageFor(storage) {
  try {
    return storage || globalThis.localStorage
  } catch {
    throw new SalesCoordinationError('Shared sale recovery storage is unavailable.')
  }
}

export function readPendingSale(storage) {
  try {
    return decodePendingSale(storageFor(storage).getItem(PENDING_SALE_STORAGE_KEY))
  } catch (error) {
    if (error instanceof SalesCoordinationError) throw error
    throw new SalesCoordinationError('Shared sale recovery storage could not be read.')
  }
}

function writePendingSale(record, storage) {
  const target = storageFor(storage)
  try {
    const storedRecord = {
      version: record.version,
      ownerUserId: record.ownerUserId,
      idempotencyKey: record.idempotencyKey,
      payloadJson: record.payloadJson,
      status: record.status,
    }
    target.setItem(PENDING_SALE_STORAGE_KEY, JSON.stringify(storedRecord))
    const saved = decodePendingSale(target.getItem(PENDING_SALE_STORAGE_KEY))
    if (
      !saved
      || saved.ownerUserId !== record.ownerUserId
      || saved.idempotencyKey !== record.idempotencyKey
      || saved.payloadJson !== record.payloadJson
      || saved.status !== record.status
    ) {
      throw new Error('Sale recovery storage read-back did not match.')
    }
    return saved
  } catch {
    throw new SalesCoordinationError('Sale recovery data could not be safely saved.')
  }
}

function clearPendingSale(expected, storage) {
  const target = storageFor(storage)
  const current = decodePendingSale(target.getItem(PENDING_SALE_STORAGE_KEY))
  if (
    !current
    || current.idempotencyKey !== expected.idempotencyKey
    || current.payloadJson !== expected.payloadJson
    || current.ownerUserId !== expected.ownerUserId
  ) {
    throw new SalesCoordinationError('The saved sale changed before it could be cleared.')
  }
  target.removeItem(PENDING_SALE_STORAGE_KEY)
  if (target.getItem(PENDING_SALE_STORAGE_KEY) !== null) {
    throw new SalesCoordinationError('The saved sale recovery state could not be cleared.')
  }
}

function updatePendingSaleStatus(record, status, storage) {
  const current = readPendingSale(storage)
  if (
    !current
    || current.ownerUserId !== record.ownerUserId
    || current.idempotencyKey !== record.idempotencyKey
    || current.payloadJson !== record.payloadJson
  ) {
    throw new SalesCoordinationError('The saved sale changed before its status could be updated.')
  }
  return writePendingSale({ ...record, status }, storage)
}

function runWithSubmissionLock(callback) {
  let manager
  try {
    manager = globalThis.navigator?.locks
  } catch {
    manager = null
  }
  if (!manager || typeof manager.request !== 'function') {
    throw new SalesCoordinationError('Safe cross-tab sale submission is unavailable in this browser.')
  }
  return manager.request(
    SUBMISSION_LOCK,
    { mode: 'exclusive', ifAvailable: true },
    (lock) => lock ? callback() : { kind: 'busy' },
  )
}

export function newSaleIdempotencyKey() {
  const cryptoApi = globalThis.crypto
  if (typeof cryptoApi?.randomUUID === 'function') return cryptoApi.randomUUID()
  if (typeof cryptoApi?.getRandomValues === 'function') {
    const bytes = cryptoApi.getRandomValues(new Uint8Array(16))
    return [...bytes].map((value) => value.toString(16).padStart(2, '0')).join('')
  }
  throw new SalesCoordinationError('A secure idempotency key cannot be generated in this browser.')
}

function isIdempotencyConflict(error) {
  return error?.status === 409 && error?.detail === IDEMPOTENCY_CONFLICT
}

function isUncertain(error, action) {
  return (action === 'replay' && (error?.status === 401 || error?.status === 403))
    || isIdempotencyConflict(error)
    || error?.kind === 'network'
    || error?.kind === 'protocol'
    || error?.kind === 'server'
    || !Number.isInteger(error?.status)
    || error.status === 408
    || error.status >= 500
}

function replayAuthorizationError(status) {
  const detail = status === 401
    ? 'Your session could not be verified. Sign in again as the original owner to continue recovery. The sale outcome remains unresolved; do not start another sale.'
    : 'Owner access could not be verified. Restore access as the original owner before continuing recovery. The sale outcome remains unresolved; do not start another sale.'
  return Object.assign(new Error(detail), { status, kind: 'http', detail })
}

export async function executeSaleSubmission({
  action,
  ownerUserId,
  idempotencyKey,
  payloadJson,
  submit,
  onState,
  storage,
}) {
  if (!Number.isSafeInteger(ownerUserId) || ownerUserId < 1) {
    throw new SalesCoordinationError('The current owner identity could not be verified.')
  }

  return runWithSubmissionLock(async () => {
    let pending = readPendingSale(storage)
    if (action === 'new') {
      if (pending) {
        onState?.(pending)
        return { kind: 'blocked', reason: 'unresolved', pending }
      }
      let payload
      try {
        payload = JSON.parse(payloadJson)
      } catch {
        throw new SalesCoordinationError('The sale request could not be safely prepared.')
      }
      if (!isSalePayload(payload) || JSON.stringify(payload) !== payloadJson) {
        throw new SalesCoordinationError('The sale request could not be safely prepared.')
      }
      pending = writePendingSale({
        version: STORAGE_VERSION,
        ownerUserId,
        idempotencyKey,
        payloadJson,
        status: 'pending',
      }, storage)
      onState?.(pending)
    } else if (action === 'replay') {
      if (!pending) return { kind: 'blocked', reason: 'missing' }
      if (pending.ownerUserId !== ownerUserId) {
        onState?.(pending)
        return { kind: 'blocked', reason: 'different-owner', pending }
      }
      if (pending.status === 'conflict') {
        onState?.(pending)
        return { kind: 'blocked', reason: 'conflict', pending }
      }
      onState?.(pending)
    } else {
      throw new SalesCoordinationError('Unsupported sale recovery action.')
    }

    try {
      const result = await submit(pending.payload, pending.idempotencyKey)
      try {
        clearPendingSale(pending, storage)
        onState?.(null)
        return { kind: 'completed', result }
      } catch {
        onState?.(pending)
        return {
          kind: 'completed-pending',
          result,
          pending,
          message: 'The sale was confirmed, but its local recovery marker could not be cleared.',
        }
      }
    } catch (error) {
      const replayAuthorizationFailure = action === 'replay'
        && (error?.status === 401 || error?.status === 403)
      try {
        if (isUncertain(error, action)) {
          if (!replayAuthorizationFailure || pending.status !== 'uncertain') {
            pending = updatePendingSaleStatus(
              pending,
              isIdempotencyConflict(error) ? 'conflict' : 'uncertain',
              storage,
            )
          }
          onState?.(pending)
        } else {
          clearPendingSale(pending, storage)
          onState?.(null)
        }
      } catch {
        onState?.(pending)
      }
      throw replayAuthorizationFailure ? replayAuthorizationError(error.status) : error
    }
  })
}

export async function clearConflictedSaleAfterReview(ownerUserId, storage) {
  if (!Number.isSafeInteger(ownerUserId) || ownerUserId < 1) {
    throw new SalesCoordinationError('The current owner identity could not be verified.')
  }
  const result = await runWithSubmissionLock(async () => {
    const pending = readPendingSale(storage)
    if (!pending || pending.status !== 'conflict' || pending.ownerUserId !== ownerUserId) {
      return false
    }
    clearPendingSale(pending, storage)
    return true
  })
  return result === true
}
