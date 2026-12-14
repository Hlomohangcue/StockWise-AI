import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { ApiError } from '../api/client.js'
import { reorderApi, REORDER_PAGE_SIZE } from '../api/reorder.js'
import { formatQuantity, formatUtcTimestamp, reasonLabel } from '../utils/reorderFormatting.js'

function listError(error) {
  if (error instanceof ApiError && error.status === 401) {
    return 'Your session has expired. Sign in again to view reorder recommendations.'
  }
  if (error instanceof ApiError && error.status === 403) {
    return 'You do not have permission to view reorder recommendations.'
  }
  return 'Reorder recommendations could not be loaded. Check your connection and try again.'
}

function statusClass(item) {
  if (!item.actionable) return 'is-nonactionable'
  if (item.reason === 'out_of_stock') return 'is-out'
  if (item.reason === 'low_stock') return 'is-low'
  return 'is-healthy'
}

function statusText(item) {
  return item.actionable ? reasonLabel(item.reason) : 'Non-actionable'
}

export default function ReorderPage() {
  const [page, setPage] = useState(1)
  const [result, setResult] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [refreshKey, setRefreshKey] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    let current = true
    reorderApi.listReorderRecommendations({ page, page_size: REORDER_PAGE_SIZE, signal: controller.signal })
      .then((response) => {
        if (current) setResult(response)
      })
      .catch((requestError) => {
        if (current && requestError?.name !== 'AbortError') setError(listError(requestError))
      })
      .finally(() => {
        if (current) setLoading(false)
      })
    return () => {
      current = false
      controller.abort()
    }
  }, [page, refreshKey])

  function changePage(nextPage) {
    setLoading(true)
    setError('')
    setResult(null)
    setPage(nextPage)
  }

  function retry() {
    setLoading(true)
    setError('')
    setResult(null)
    setRefreshKey((value) => value + 1)
  }

  const items = result?.items ?? []

  return (
    <section className="catalogue-page reorder-page" aria-labelledby="reorder-heading">
      <header className="catalogue-heading">
        <div>
          <p className="eyebrow">Reorder</p>
          <h1 id="reorder-heading">Reorder recommendations</h1>
          <p>
            {result
              ? `Calculated by StockWise as of ${formatUtcTimestamp(result.as_of)}.`
              : 'Deterministic recommendations calculated by StockWise from recorded sales.'}
          </p>
        </div>
        <button className="secondary-button catalogue-refresh" type="button" onClick={retry} disabled={loading}>
          Refresh recommendations
        </button>
      </header>

      {error && (
        <div className="catalogue-error" role="alert">
          <p>{error}</p>
          <button className="secondary-button" type="button" onClick={retry}>Try again</button>
        </div>
      )}

      {loading && <p className="catalogue-status" role="status">Loading reorder recommendations…</p>}

      {!loading && !error && items.length === 0 && (
        <div className="catalogue-empty" role="status">
          <h2>{result?.total ? 'No recommendations on this page' : 'No recommendations yet'}</h2>
          <p>{result?.total
            ? 'The recommendation list changed while you were browsing. Return to an available page.'
            : 'Recommendations appear once products are active, tracking is activated, and at least 14 days of history exist with lead time and safety stock configured.'}</p>
          {result?.has_previous && (
            <button className="secondary-button" type="button" onClick={() => changePage(Math.max(1, page - 1))}>Previous page</button>
          )}
        </div>
      )}

      {!error && items.length > 0 && (
        <>
          <div className="catalogue-table-wrap" aria-busy={loading}>
            <table className="catalogue-table">
              <thead>
                <tr>
                  <th scope="col">Product</th>
                  <th scope="col">On hand</th>
                  <th scope="col">Status</th>
                  <th scope="col">Suggested reorder</th>
                  <th scope="col">Explanation</th>
                </tr>
              </thead>
              <tbody>
                {items.map((item) => (
                  <tr key={item.product_id}>
                    <td>
                      <Link className="catalogue-product-name" to={`/app/reorder/${item.product_id}`}>
                        {item.name}
                      </Link>
                      <span className="catalogue-sku">{item.sku}</span>
                    </td>
                    <td className="decimal-cell">{formatQuantity(item.on_hand)} <span className="catalogue-unit-inline">{item.unit}</span></td>
                    <td><span className={`reorder-status ${statusClass(item)}`}>{statusText(item)}</span></td>
                    <td className="decimal-cell">
                      {item.actionable
                        ? <>{formatQuantity(item.suggested_quantity)} <span className="catalogue-unit-inline">{item.unit}</span></>
                        : '—'}
                    </td>
                    <td className="reason-cell">{reasonLabel(item.reason)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <nav className="catalogue-pagination" aria-label="Reorder recommendation pages">
            <span>Recommendation page</span>
            <div>
              <button className="secondary-button" type="button" disabled={!result.has_previous || loading} onClick={() => changePage(page - 1)}>Previous</button>
              <span aria-live="polite">Page {result.page} of {Math.max(result.total_pages, 1)} · {result.total} products</span>
              <button className="secondary-button" type="button" disabled={!result.has_next || loading} onClick={() => changePage(page + 1)}>Next</button>
            </div>
          </nav>
        </>
      )}
    </section>
  )
}
