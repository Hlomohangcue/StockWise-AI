import { useState } from 'react'
import { ApiError } from '../api/client.js'
import { inventoryApi } from '../api/inventory.js'
import { formatUtcTimestamp } from '../utils/reorderFormatting.js'

function activationError(error) {
  if (error instanceof ApiError) {
    if (error.status === 401) return 'Your session has expired. Sign in again before activating tracking.'
    if (error.status === 403) return 'Only an owner can activate inventory tracking.'
    if (error.status === 404) return 'This product no longer exists. Return to the catalogue and refresh it.'
    if (error.status >= 500) return 'StockWise is temporarily unavailable. Try activating tracking again.'
    return error.detail || 'Tracking could not be activated. Please try again.'
  }
  return 'Tracking could not be activated. Check your connection and try again.'
}

/**
 * Owner-facing tracking activation control.
 *
 * `canActivate` is supplied by the enclosing page from the authenticated
 * role; the panel never performs its own role checks or stores credentials.
 * The backend owns activation time, actor identity, and idempotency — this
 * component only renders server-returned state and issues the owner request.
 */
export default function TrackingPanel({ product, onActivated, canActivate }) {
  const [activating, setActivating] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [activatedProduct, setActivatedProduct] = useState(null)

  const current = product?.tracking_started_at
    ? product
    : (activatedProduct?.tracking_started_at ? activatedProduct : product)
  const active = Boolean(current?.tracking_started_at)

  async function handleActivate() {
    if (activating || active || !canActivate || !product) return
    if (!window.confirm(`Activate inventory tracking for ${product.name}? The tracking start is recorded once and cannot be reset.`)) return
    setActivating(true)
    setError('')
    setNotice('')
    try {
      const updated = await inventoryApi.activateProductTracking(product.id)
      setActivatedProduct(updated)
      onActivated?.(updated)
      setNotice('Tracking activated. Demand history is measured from this point.')
    } catch (requestError) {
      setError(activationError(requestError))
    } finally {
      setActivating(false)
    }
  }

  return (
    <section className="tracking-panel" aria-labelledby="tracking-heading">
      <p className="eyebrow">Inventory tracking</p>
      <h2 id="tracking-heading">Demand tracking</h2>
      <p className="tracking-status">
        <span className={`activity-pill ${active ? 'is-active' : 'is-inactive'}`}>
          {active ? 'Active' : 'Not activated'}
        </span>
        {active
          ? ` Tracking active since ${formatUtcTimestamp(current.tracking_started_at)}.`
          : ' Tracking has not been activated for this product.'}
      </p>
      {!active && canActivate && (
        <div className="tracking-actions">
          <button className="secondary-button" type="button" onClick={handleActivate} disabled={activating}>
            {activating ? 'Activating tracking…' : 'Activate tracking'}
          </button>
          <p className="tracking-note">Activation records the server timestamp once; repeated activation keeps the original start.</p>
        </div>
      )}
      {active && (
        <p className="tracking-note">Reorder recommendations require 14 days of tracking history and configured lead time and safety stock.</p>
      )}
      {notice && <p className="success-notice" role="status">{notice}</p>}
      {error && (
        <div className="catalogue-error" role="alert">
          <p>{error}</p>
        </div>
      )}
    </section>
  )
}
