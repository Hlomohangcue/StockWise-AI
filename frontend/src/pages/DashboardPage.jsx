import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { ApiError } from '../api/client.js'
import { inventoryApi } from '../api/inventory.js'
import { reorderApi } from '../api/reorder.js'
import { addDecimalQuantity, formatQuantity, formatUtcTimestamp } from '../utils/reorderFormatting.js'

const DASHBOARD_REORDER_PAGE_SIZE = 100
const MAX_REORDER_PAGES = 50

function dashboardError(error) {
  if (error instanceof ApiError && error.status === 401) {
    return 'Your session has expired. Sign in again to view the dashboard.'
  }
  return 'The dashboard could not be loaded. Check your connection and try again.'
}

/**
 * Load every reorder-recommendation page (bounded) so dashboard aggregates
 * cover the whole catalogue. Every figure rendered by the dashboard comes
 * from these backend responses; nothing is estimated client-side.
 */
async function fetchAllRecommendations(signal) {
  const collected = []
  for (let page = 1; page <= MAX_REORDER_PAGES; page += 1) {
    const result = await reorderApi.listReorderRecommendations({
      page,
      page_size: DASHBOARD_REORDER_PAGE_SIZE,
      signal,
    })
    collected.push(...result.items)
    if (!result.has_next) break
  }
  return collected
}

export default function DashboardPage() {
  const [recommendations, setRecommendations] = useState(null)
  const [activeProducts, setActiveProducts] = useState(null)
  const [movements, setMovements] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [refreshKey, setRefreshKey] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    let current = true
    Promise.all([
      fetchAllRecommendations(controller.signal),
      inventoryApi.listProducts({
        page: 1,
        page_size: 1,
        is_active: true,
        signal: controller.signal,
      }),
      inventoryApi.listMovements({ page: 1, page_size: 5, signal: controller.signal }),
    ])
      .then(([recs, productsPage, movementPage]) => {
        if (!current) return
        setRecommendations(recs)
        setActiveProducts(productsPage?.total ?? 0)
        setMovements(movementPage?.items ?? [])
      })
      .catch((requestError) => {
        if (current && requestError?.name !== 'AbortError') setError(dashboardError(requestError))
      })
      .finally(() => {
        if (current) setLoading(false)
      })
    return () => {
      current = false
      controller.abort()
    }
  }, [refreshKey])

  const metrics = useMemo(() => {
    const items = recommendations ?? []
    const actionable = items.filter((item) => item.actionable)
    const countReason = (reason) => actionable.filter((item) => item.reason === reason).length
    const nonActionable = items.filter((item) => !item.actionable)
    const nonActionableReasons = (reason) => nonActionable.filter((item) => item.reason === reason).length

    const unitTotals = new Map()
    for (const item of actionable) {
      unitTotals.set(item.unit, addDecimalQuantity(unitTotals.get(item.unit) ?? '0', item.on_hand))
    }

    return {
      actionableCount: actionable.length,
      outOfStock: countReason('out_of_stock'),
      lowStock: countReason('low_stock'),
      healthy: countReason('healthy'),
      reorderAttention: countReason('low_stock') + countReason('out_of_stock'),
      nonActionableCount: nonActionable.length,
      untracked: nonActionableReasons('tracking_not_activated'),
      insufficientHistory: nonActionableReasons('insufficient_history'),
      missingConfiguration: nonActionableReasons('missing_configuration'),
      noDemand: nonActionableReasons('no_recorded_demand'),
      inactive: nonActionableReasons('product_inactive'),
      integrityErrors: nonActionableReasons('negative_inventory_integrity_error'),
      unitTotals: [...unitTotals.entries()].map(([unit, quantity]) => ({ unit, quantity })),
    }
  }, [recommendations])

  const asOfText = useMemo(() => {
    const items = recommendations ?? []
    const first = items.find((item) => item.as_of)
    return first ? formatUtcTimestamp(first.as_of) : null
  }, [recommendations])

  function retry() {
    setLoading(true)
    setError('')
    setRecommendations(null)
    setActiveProducts(null)
    setMovements(null)
    setRefreshKey((value) => value + 1)
  }

  const recentMovements = movements ?? []

  return (
    <section className="catalogue-page dashboard-page" aria-labelledby="dashboard-heading">
      <header className="catalogue-heading">
        <div>
          <p className="eyebrow">Overview</p>
          <h1 id="dashboard-heading">Inventory overview</h1>
          <p>
            {asOfText
              ? `Figures calculated by StockWise as of ${asOfText}.`
              : 'A live summary of your inventory, calculated by StockWise.'}
          </p>
        </div>
        <button className="secondary-button catalogue-refresh" type="button" onClick={retry} disabled={loading}>
          Refresh overview
        </button>
      </header>

      {error && (
        <div className="catalogue-error" role="alert">
          <p>{error}</p>
          <button className="secondary-button" type="button" onClick={retry}>Try again</button>
        </div>
      )}

      {loading && <p className="catalogue-status" role="status">Loading inventory overview…</p>}

      {!loading && !error && (
        <>
          <div className="dashboard-grid">
            <div className="metric-card">
              <p className="eyebrow">Active products</p>
              <p className="metric-value">{activeProducts ?? 0}</p>
              <p className="metric-caption">Currently active catalogue entries.</p>
            </div>
            <div className="metric-card is-alert">
              <p className="eyebrow">Out of stock</p>
              <p className="metric-value">{metrics.outOfStock}</p>
              <p className="metric-caption">Active tracked products with zero on hand.</p>
            </div>
            <div className="metric-card is-warn">
              <p className="eyebrow">Low stock</p>
              <p className="metric-value">{metrics.lowStock}</p>
              <p className="metric-caption">At or below the effective reorder point.</p>
            </div>
            <div className="metric-card">
              <p className="eyebrow">Healthy stock</p>
              <p className="metric-value">{metrics.healthy}</p>
              <p className="metric-caption">Above the effective reorder point.</p>
            </div>
            <div className="metric-card is-warn">
              <p className="eyebrow">Reorder attention</p>
              <p className="metric-value">{metrics.reorderAttention}</p>
              <p className="metric-caption">Actionable products needing reorder review.</p>
            </div>
            <div className="metric-card">
              <p className="eyebrow">Non-actionable recommendations</p>
              <p className="metric-value">{metrics.nonActionableCount}</p>
              <p className="metric-caption">Diagnostic only — not reorder alerts.</p>
            </div>
          </div>

          <div className="dashboard-actions">
            <Link className="primary-button button-link" to="/app/reorder">View reorder recommendations</Link>
            <Link className="secondary-button button-link" to="/app/inventory">Open inventory</Link>
          </div>

          <section className="dashboard-section" aria-labelledby="unit-totals-heading">
            <h2 id="unit-totals-heading">Stock on hand by unit</h2>
            {metrics.unitTotals.length === 0 ? (
              <p className="tracking-note">No actionable tracked products yet, so no unit totals are reported.</p>
            ) : (
              <ul className="unit-totals-list">
                {metrics.unitTotals.map(({ unit, quantity }) => (
                  <li key={unit}><span className="catalogue-unit-inline">{unit}</span>: {formatQuantity(quantity)}</li>
                ))}
              </ul>
            )}
            <p className="tracking-note">Quantities are grouped by unit of measure and never combined across different units.</p>
          </section>

          <section className="dashboard-section" aria-labelledby="diagnostics-heading">
            <h2 id="diagnostics-heading">Diagnostics — not actionable</h2>
            <ul className="unit-totals-list">
              <li>Tracking not activated: {metrics.untracked}</li>
              <li>Insufficient tracking history: {metrics.insufficientHistory}</li>
              <li>Reorder configuration incomplete: {metrics.missingConfiguration}</li>
              <li>No recorded demand: {metrics.noDemand}</li>
              <li>Inactive products: {metrics.inactive}</li>
            </ul>
            {metrics.integrityErrors > 0 && (
              <div className="catalogue-error" role="alert">
                <p>{metrics.integrityErrors} product(s) reported invalid stock records. Review inventory before acting.</p>
              </div>
            )}
            <p className="tracking-note">These products never count toward the actionable stock or reorder figures above.</p>
          </section>

          <section className="dashboard-section movement-history" aria-labelledby="recent-movements-heading">
            <div className="movement-heading">
              <div>
                <p className="eyebrow">Activity</p>
                <h2 id="recent-movements-heading">Recent stock movements</h2>
              </div>
            </div>
            {recentMovements.length === 0 ? (
              <div className="catalogue-empty" role="status">
                <h3>No stock movements recorded</h3>
                <p>Movements will appear here once stock is received, issued, adjusted, or sold.</p>
              </div>
            ) : (
              <div className="catalogue-table-wrap">
                <table className="catalogue-table movement-table">
                  <thead>
                    <tr>
                      <th scope="col">Type</th>
                      <th scope="col">Product</th>
                      <th scope="col">Quantity</th>
                      <th scope="col">Resulting balance</th>
                      <th scope="col">When (UTC)</th>
                    </tr>
                  </thead>
                  <tbody>
                    {recentMovements.map((movement) => (
                      <tr key={movement.id}>
                        <td><span className={`movement-type movement-${movement.movement_type.toLowerCase()}`}>{movement.movement_type}</span></td>
                        <td><Link to={`/app/inventory/products/${movement.product_id}`}>Product #{movement.product_id}</Link></td>
                        <td className="decimal-cell">{formatQuantity(movement.quantity)}</td>
                        <td className="decimal-cell">{formatQuantity(movement.quantity_after)}</td>
                        <td><time dateTime={movement.created_at}>{formatUtcTimestamp(movement.created_at)}</time></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        </>
      )}
    </section>
  )
}
