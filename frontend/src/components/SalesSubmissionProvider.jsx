import { useCallback, useLayoutEffect, useMemo, useState } from 'react'
import { salesApi } from '../api/sales.js'
import { useAuth } from '../auth/useAuth.js'
import { SalesSubmissionContext } from './SalesSubmissionContext.js'
import {
  clearConflictedSaleAfterReview,
  executeSaleSubmission,
  newSaleIdempotencyKey,
  PENDING_SALE_STORAGE_KEY,
  readPendingSale,
  SalesCoordinationError,
} from './salesSubmissionCoordination.js'

const STORAGE_ERROR =
  'Saved sale recovery data is unavailable or malformed. Do not clear browser storage until the sale outcome has been reviewed.'
const COORDINATION_ERROR =
  'Safe cross-tab sale submission is unavailable in this browser. Sales can be viewed, but new submissions are disabled.'

function initialState() {
  try {
    const pendingSale = readPendingSale()
    const locksAvailable = typeof globalThis.navigator?.locks?.request === 'function'
    return {
      pendingSale,
      storageError: locksAvailable ? '' : COORDINATION_ERROR,
    }
  } catch {
    return { pendingSale: null, storageError: STORAGE_ERROR }
  }
}

export function SalesSubmissionProvider({ children }) {
  const { user } = useAuth()
  const [initial] = useState(initialState)
  const [pendingSale, setPendingSale] = useState(initial.pendingSale)
  const [storageError, setStorageError] = useState(initial.storageError)
  const [submitting, setSubmitting] = useState(false)

  const syncPendingSale = useCallback(() => {
    try {
      setPendingSale(readPendingSale())
      if (typeof globalThis.navigator?.locks?.request === 'function') {
        setStorageError('')
      } else {
        setStorageError(COORDINATION_ERROR)
      }
    } catch {
      setStorageError(STORAGE_ERROR)
    }
  }, [])

  useLayoutEffect(() => {
    function handleStorage(event) {
      if (event.key === PENDING_SALE_STORAGE_KEY || event.key === null) {
        syncPendingSale()
      }
    }
    try {
      window.addEventListener('storage', handleStorage)
    } catch {
      // oxlint-disable react/set-state-in-effect -- Listener failure must close sale controls before paint.
      setStorageError(STORAGE_ERROR)
      // oxlint-enable react/set-state-in-effect
    }
    return () => {
      try {
        window.removeEventListener('storage', handleStorage)
      } catch {
        // The saved marker remains authoritative if listener cleanup fails.
      }
    }
  }, [syncPendingSale])

  const runSubmission = useCallback(async (action, idempotencyKey, payloadJson) => {
    if (user?.role !== 'owner' || !Number.isSafeInteger(user?.user_id) || user.user_id < 1) {
      throw new SalesCoordinationError('Only a verified owner can submit or replay a sale.')
    }
    if (storageError) throw new SalesCoordinationError(storageError)

    setSubmitting(true)
    try {
      const outcome = await executeSaleSubmission({
        action,
        ownerUserId: user.user_id,
        idempotencyKey,
        payloadJson,
        submit: salesApi.createSale,
        onState: (next) => {
          setPendingSale(next)
          setStorageError('')
        },
      })
      if (outcome.kind === 'busy') {
        syncPendingSale()
        return { kind: 'busy' }
      }
      if (outcome.kind === 'blocked') {
        setPendingSale(outcome.pending || null)
        return outcome
      }
      return outcome
    } catch (error) {
      syncPendingSale()
      if (error instanceof SalesCoordinationError) setStorageError(error.message)
      throw error
    } finally {
      setSubmitting(false)
    }
  }, [storageError, syncPendingSale, user])

  const submitNewSale = useCallback((payload) => {
    const payloadJson = JSON.stringify(payload)
    return runSubmission('new', newSaleIdempotencyKey(), payloadJson)
  }, [runSubmission])

  const replayPendingSale = useCallback(
    () => runSubmission('replay'),
    [runSubmission],
  )

  const clearConflictedSale = useCallback(async () => {
    if (user?.role !== 'owner' || !Number.isSafeInteger(user?.user_id)) {
      throw new SalesCoordinationError('Only the original owner can resolve this sale marker.')
    }
    setSubmitting(true)
    try {
      const cleared = await clearConflictedSaleAfterReview(user.user_id)
      syncPendingSale()
      return cleared
    } catch (error) {
      syncPendingSale()
      if (error instanceof SalesCoordinationError) setStorageError(error.message)
      throw error
    } finally {
      setSubmitting(false)
    }
  }, [syncPendingSale, user])

  const value = useMemo(() => ({
    pendingSale,
    storageError,
    submitting,
    submitNewSale,
    replayPendingSale,
    clearConflictedSale,
  }), [
    clearConflictedSale,
    pendingSale,
    replayPendingSale,
    storageError,
    submitting,
    submitNewSale,
  ])

  return (
    <SalesSubmissionContext.Provider value={value}>
      {children}
    </SalesSubmissionContext.Provider>
  )
}
