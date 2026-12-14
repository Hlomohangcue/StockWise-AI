import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { ApiError } from '../api/client.js'
import { reorderApi } from '../api/reorder.js'
import { formatQuantity, formatThreshold, formatUtcTimestamp, reasonLabel } from '../utils/reorderFormatting.js'

function detailError(error) {
  if (error instanceof ApiError && error.status === 401) {
    return 'Your session has expired. Sign in again to view this recommendation.'
  }
  if (error instanceof ApiError && error.status === 404) {
    return 'No product was found for this recommendation.'
  }
  return 'The reorder recommendation could not be loaded. Check your connection and try again.'
}

export default function ReorderDetailPage({ productId }) {
  const [recommendation, setRecommendation] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [refreshKey, setRefreshKey] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    let current = true
    reorderApi.getReorderRecommendation(productId, { signal: controller.signal })
      .then((response) => {
        if (current) setRecommendation(response)
      })
      .catch((requestError) => {
        if (current && requestError?.name !== 'AbortError') setError(detailError(requestError))
      })
      .finally(() => {
        if (current) setLoading(false)
      })
    return () => {
      current = false
      controller.abort()
    }
  }, [productId, refreshKey])

  function retry() {
    setLoading(true)
    setError('')
    setRecommendation(null)
    setRefreshKey((value) => value + 1)
  }

  if (loading) return <p className="catalogue-status" role="status">Loading reorder recommendation…</p>

  if (error) {
    return (
      <section className="product-details-page reorder-detail-page" aria-labelledby="reorder-detail-error-heading">
        <Link className="back-link" to="/app/reorder">← Back to reorder recommendations</Link>
        <div className="catalogue-error" role="alert">
          <h1 id="reorder-detail-error-heading">Recommendation unavailable</h1>
          <p>{error}</p>
          <button className="secondary-button" type="button" onClick={retry}>Try again</button>
        </div>
      </section>
    )
  }

  const item = recommendation

  return (
    <section className="product-details-page reorder-detail-page" aria-labelledby="reorder-detail-heading">
      <Link className="back-link" to="/app/reorder">← Back to reorder recommendations</Link>

      <div className="product-details-heading">
        <div>
          <p className="eyebrow">Reorder recommendation</p>
          <h1 id="reorder-detail-heading">{item.name}</h1>
          <p className="product-sku">SKU {item.sku}</p>
        </div>
        <div className="product-admin-actions">
          <span className={`reorder-status ${item.actionable
            ? (item.reason === 'out_of_stock' ? 'is-out' : item.reason === 'low_stock' ? 'is-low' : 'is-healthy')
            : 'is-nonactionable'}`}>
            {item.actionable ? reasonLabel(item.reason) : 'Non-actionable'}
          </span>
          <Link className="secondary-button button-link" to={`/app/inventory/products/${item.product_id}`}>View product</Link>
        </div>
      </div>

      <section className="product-detail-card" aria-label="Reorder calculation">
        <dl className="product-detail-grid">
          <div><dt>Current stock on hand</dt><dd>{formatQuantity(item.on_hand)} <span>{item.unit}</span></dd></div>
          <div><dt>Calculated as of</dt><dd>{formatUtcTimestamp(item.as_of)}</dd></div>
          <div><dt>Tracking active since</dt><dd>{item.tracking_started_at ? formatUtcTimestamp(item.tracking_started_at) : 'Not activated'}</dd></div>
          <div><dt>Calculation window</dt><dd>{item.window_start ? `${formatUtcTimestamp(item.window_start)} to ${formatUtcTimestamp(item.window_end)}` : '—'}</dd></div>
          <div><dt>Elapsed tracking days</dt><dd>{formatQuantity(item.elapsed_tracking_days)}</dd></div>
          <div><dt>Units sold in window</dt><dd>{formatQuantity(item.total_sold_in_window)}</dd></div>
          <div><dt>Average daily demand</dt><dd>{formatQuantity(item.average_daily_demand)} <span>{item.unit}/day</span></dd></div>
          <div><dt>Lead time</dt><dd>{item.lead_time_days === null ? 'Not configured' : `${item.lead_time_days} days`}</dd></div>
          <div><dt>Safety stock</dt><dd>{formatThreshold(item.safety_stock)}</dd></div>
          <div><dt>Configured reorder level</dt><dd>{formatThreshold(item.configured_reorder_level)}</dd></div>
          <div><dt>Calculated reorder point</dt><dd>{formatQuantity(item.calculated_reorder_point)}</dd></div>
          <div><dt>Effective reorder point</dt><dd>{formatQuantity(item.effective_reorder_point)}</dd></div>
          <div><dt>Target stock level</dt><dd>{formatQuantity(item.target_stock_level)} <span>{item.unit}</span></dd></div>
          <div><dt>Suggested reorder quantity</dt><dd>{item.actionable ? `${formatQuantity(item.suggested_quantity)} ${item.unit}` : '—'}</dd></div>
        </dl>
      </section>

      <section className="operation-review reorder-explanation" aria-labelledby="reorder-explanation-heading">
        <h2 id="reorder-explanation-heading">Why StockWise reports this status</h2>
        {item.actionable ? (
          <p>
            {reasonLabel(item.reason)}. Stock on hand is {formatQuantity(item.on_hand)} {item.unit} against an
            effective reorder point of {formatQuantity(item.effective_reorder_point)}; the suggested replenishment
            quantity is {formatQuantity(item.suggested_quantity)} {item.unit} to reach the calculated target of
            {' '}{formatQuantity(item.target_stock_level)} {item.unit}.
          </p>
        ) : (
          <p>
            {reasonLabel(item.reason)}. StockWise marks this product non-actionable and does not publish a suggested
            reorder quantity for it.
          </p>
        )}
        <p>All figures come from the recorded sales, tracking, and inventory data used for this calculation.</p>
      </section>
    </section>
  )
}
