import { useCallback, useLayoutEffect, useRef, useState } from 'react'
import { inventoryApi, MOVEMENT_PAGE_SIZE } from '../api/inventory.js'
import { UncertainStockOperationContext } from './uncertainStockOperationContext.js'
import {
  isUncertainStockOutcome,
  parseLegacySessionIds,
  readSharedOperations,
  reconcileStockOperation,
  executeStockOperation,
  reserveStockOperation,
  STOCK_OPERATION_STORAGE_KEY,
} from './stockOperationCoordination.js'

const LEGACY_SESSION_KEY = 'stockwise.inventory.unresolved-products.v1'
const COORDINATION_ERROR = 'Cross-tab stock-operation coordination is unavailable. Stock operations are disabled in this browser session.'
const RECONCILIATION_ERROR = 'Balance and movement history could not both be refreshed. This product remains locked. Retry the refresh before submitting another stock operation.'
const STORAGE_ERROR = 'Shared stock-operation state could not be read or saved. This product remains locked; restore storage availability and retry reconciliation.'
const RESTORE_ERROR = 'Unresolved stock-operation state could not be safely restored. Stock operations are disabled until shared state is available.'

function initialState() {
  try {
    const operations = readSharedOperations()
    const legacyIds = parseLegacySessionIds()
    for (const productId of legacyIds) {
      if (!operations.has(productId)) {
        operations.set(productId, { productId, operationId: `legacy-${productId}`, status: 'uncertain' })
      }
    }
    const locksAvailable = typeof globalThis.navigator?.locks?.request === 'function'
    return {
      operations,
      error: locksAvailable ? '' : COORDINATION_ERROR,
      ready: locksAvailable && legacyIds.length === 0,
    }
  } catch {
    return { operations: new Map(), error: RESTORE_ERROR, ready: false }
  }
}

function operationState(entry, previous = {}) {
  const sameOperation = previous.operationId === entry.operationId
  return {
    operationId: entry.operationId,
    status: entry.status,
    reconciling: sameOperation && Boolean(previous.reconciling),
    error: sameOperation ? previous.error || '' : '',
  }
}

function newOperationId() {
  const id = globalThis.crypto?.randomUUID?.()
  return id || `${Date.now()}-${Math.random().toString(36).slice(2)}`
}

export function UncertainStockOperationProvider({ children }) {
  const [initial] = useState(initialState)
  const [unresolvedProducts, setUnresolvedProducts] = useState(() => new Map(
    [...initial.operations].map(([key, entry]) => [key, operationState(entry)]),
  ))
  const [reconciledSnapshots, setReconciledSnapshots] = useState(new Map())
  const [storageReady, setStorageReady] = useState(initial.ready)
  const [storageRestoreError, setStorageRestoreError] = useState(initial.error)
  const stateRef = useRef({
    unresolvedProducts: new Map([...initial.operations].map(([key, entry]) => [key, operationState(entry)])),
    sequence: 0,
  })
  const mountedRef = useRef(false)

  const publishUnresolved = useCallback((next) => {
    stateRef.current.unresolvedProducts = next
    if (mountedRef.current) setUnresolvedProducts(new Map(next))
  }, [])

  const syncFromStorage = useCallback(() => {
    try {
      const stored = readSharedOperations()
      const next = new Map()
      for (const [key, entry] of stored) {
        next.set(key, operationState(entry, stateRef.current.unresolvedProducts.get(key)))
      }
      // Keep a legacy tab marker locked until paired reconciliation removes it.
      for (const key of parseLegacySessionIds()) {
        if (!next.has(key)) next.set(key, { operationId: `legacy-${key}`, status: 'uncertain', reconciling: false, error: '' })
      }
      setStorageRestoreError('')
      publishUnresolved(next)
    } catch {
      setStorageRestoreError(RESTORE_ERROR)
    }
  }, [publishUnresolved])

  useLayoutEffect(() => {
    mountedRef.current = true
    const onStorage = (event) => {
      if (event.key === STOCK_OPERATION_STORAGE_KEY || event.key === LEGACY_SESSION_KEY || event.key === null) {
        syncFromStorage()
      }
    }
    try {
      window.addEventListener('storage', onStorage)
    } catch {
      // oxlint-disable react/set-state-in-effect -- Listener failure must close controls before paint.
      setStorageReady(false)
      setStorageRestoreError(COORDINATION_ERROR)
      // oxlint-enable react/set-state-in-effect
      return () => {
        mountedRef.current = false
      }
    }
    try {
      if (!globalThis.navigator?.locks || typeof globalThis.navigator.locks.request !== 'function') {
        setStorageRestoreError(COORDINATION_ERROR)
        return () => {
          mountedRef.current = false
          try { window.removeEventListener('storage', onStorage) } catch { /* fail-closed state remains */ }
        }
      }
      // Import Phase 7 session guards into shared origin state under the same lock
      // used by operation reservations. Any crash leaves a conservative locked marker.
      Promise.all([...initial.operations].map(async ([key, entry]) => {
        if (!entry.operationId.startsWith('legacy-')) return
        await reserveStockOperation(key, entry.operationId.slice('legacy-'.length), true)
      }))
        .then(() => {
          syncFromStorage()
          if (mountedRef.current) setStorageReady(true)
        })
        .catch(() => {
          if (mountedRef.current) setStorageRestoreError(STORAGE_ERROR)
        })
    } catch {
      setStorageRestoreError(COORDINATION_ERROR)
    }
    return () => {
      mountedRef.current = false
      try { window.removeEventListener('storage', onStorage) } catch { /* fail-closed state remains */ }
    }
  }, [initial.operations, syncFromStorage])

  const submitStockOperation = useCallback(async (productId, submit) => {
    const key = String(productId)
    if (!storageReady || storageRestoreError) return { ok: false, reason: 'coordination-unavailable' }
    if (stateRef.current.unresolvedProducts.has(key)) return { ok: false, reason: 'already-locked' }
    const operationId = newOperationId()
    try {
      const outcome = await executeStockOperation(key, operationId, () => {
        const pending = new Map(stateRef.current.unresolvedProducts)
        pending.set(key, { operationId, status: 'pending', reconciling: false, error: '' })
        publishUnresolved(pending)
      }, submit)
      if (!outcome.ok) {
        syncFromStorage()
        return outcome
      }
      syncFromStorage()
      if (!outcome.statusPersisted) {
        const next = new Map(stateRef.current.unresolvedProducts)
        next.set(key, { operationId, status: 'confirmed', reconciling: false, error: STORAGE_ERROR })
        publishUnresolved(next)
      }
      return outcome
    } catch (error) {
      // Any coordination/storage error after reservation creation fails closed.
      syncFromStorage()
      try {
        const operations = readSharedOperations()
        const marker = operations.get(key)
        if (marker?.operationId === operationId) {
          const next = new Map(stateRef.current.unresolvedProducts)
          next.set(key, {
            operationId,
            status: isUncertainStockOutcome(error) ? 'uncertain' : marker.status,
            reconciling: false,
            error: isUncertainStockOutcome(error) && marker.status === 'uncertain' ? '' : STORAGE_ERROR,
          })
          publishUnresolved(next)
        }
      } catch {
        const next = new Map(stateRef.current.unresolvedProducts)
        next.set(key, { operationId, status: 'pending', reconciling: false, error: STORAGE_ERROR })
        publishUnresolved(next)
      }
      if (isUncertainStockOutcome(error)) throw error
      if (error?.status !== undefined) throw error
      setStorageRestoreError(STORAGE_ERROR)
      return { ok: false, reason: 'coordination-failed' }
    }
  }, [publishUnresolved, storageReady, storageRestoreError, syncFromStorage])

  const isUnresolved = useCallback((productId) => (
    stateRef.current.unresolvedProducts.has(String(productId))
  ), [])

  const reconcile = useCallback(async (productId, expectedOperationId) => {
    const key = String(productId)
    const current = stateRef.current.unresolvedProducts.get(key)
    if (!current) return { ok: false, reason: 'not-unresolved' }
    if (expectedOperationId && current.operationId !== expectedOperationId) return { ok: false, reason: 'stale' }
    if (current.reconciling) return { ok: false, reason: 'in-progress' }
    const pending = new Map(stateRef.current.unresolvedProducts)
    pending.set(key, { ...current, reconciling: true, error: '' })
    publishUnresolved(pending)

    try {
      const result = await reconcileStockOperation(key, current.operationId, {
        balance: () => inventoryApi.getBalance(key),
        movements: () => inventoryApi.getProductMovements(key, { page: 1, page_size: MOVEMENT_PAGE_SIZE }),
        beforeRelease: () => {
          const ids = parseLegacySessionIds()
          const remaining = ids.filter((id) => id !== key)
          if (remaining.length) globalThis.sessionStorage.setItem(LEGACY_SESSION_KEY, JSON.stringify(remaining))
          else globalThis.sessionStorage.removeItem(LEGACY_SESSION_KEY)
        },
      })
      if (result.ok) {
        setReconciledSnapshots((previous) => new Map(previous).set(key, result.snapshot))
        syncFromStorage()
        return result
      }
      if (result.reason === 'stale') {
        syncFromStorage()
        return result
      }
      const latest = new Map(stateRef.current.unresolvedProducts)
      latest.set(key, { ...current, reconciling: false, error: result.reason === 'refresh-failed' ? RECONCILIATION_ERROR : STORAGE_ERROR })
      publishUnresolved(latest)
      return result
    } catch {
      const latest = new Map(stateRef.current.unresolvedProducts)
      latest.set(key, { ...current, reconciling: false, error: STORAGE_ERROR })
      publishUnresolved(latest)
      return { ok: false, reason: 'storage-failed' }
    }
  }, [publishUnresolved, syncFromStorage])

  const value = {
    unresolvedProducts,
    reconciledSnapshots,
    storageReady,
    storageRestoreError,
    submitStockOperation,
    isUnresolved,
    reconcile,
  }

  return (
    <UncertainStockOperationContext.Provider value={value}>
      {children}
    </UncertainStockOperationContext.Provider>
  )
}
