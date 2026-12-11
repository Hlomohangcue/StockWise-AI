import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { useAuth } from '../auth/useAuth.js'
import { ApiError } from '../api/client.js'
import { salesApi, SALE_PAGE_SIZE } from '../api/sales.js'
import PendingSaleNotice from '../components/PendingSaleNotice.jsx'
import { useSalesSubmission } from '../components/SalesSubmissionContext.js'
import { formatSaleMoney, formatSaleTimestamp } from '../utils/salesFormatting.js'

function historyError(error) {
  if (error instanceof ApiError && error.status === 401) {
    return 'Your session has expired. Sign in again to view sales.'
  }
  if (error instanceof ApiError && error.status === 403) {
    return 'You do not have permission to view sales.'
  }
  if (error instanceof ApiError && error.status === 404) {
    return 'Sales history is unavailable.'
  }
  return 'Sales history could not be loaded. Check your connection and try again.'
}

export default function SalesPage() {
  const { user } = useAuth()
  const { pendingSale, storageError } = useSalesSubmission()
  const [page, setPage] = useState(1)
  const [result, setResult] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [refreshKey, setRefreshKey] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    let current = true
    salesApi.listSales({ page, page_size: SALE_PAGE_SIZE, signal: controller.signal })
      .then((response) => {
        if (current) setResult(response)
      })
      .catch((requestError) => {
        if (current && requestError?.name !== 'AbortError') setError(historyError(requestError))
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

  const sales = result?.items ?? []

  return (
    <section className="sales-page" aria-labelledby="sales-heading">
      <header className="sales-heading">
        <div>
          <p className="eyebrow">Sales</p>
          <h1 id="sales-heading">Sales history</h1>
          <p>Review completed sales recorded by StockWise.</p>
        </div>
        {user?.role === 'owner' && !pendingSale && !storageError && (
          <Link className="primary-button button-link" to="/app/sales/new">Record a sale</Link>
        )}
      </header>

      <PendingSaleNotice />

      {error && (
        <div className="catalogue-error" role="alert">
          <p>{error}</p>
          <button className="secondary-button" type="button" onClick={retry}>Retry history</button>
        </div>
      )}
      {loading && <p className="catalogue-status" role="status">Loading sales history…</p>}
      {!loading && !error && sales.length === 0 && (
        <div className="catalogue-empty" role="status">
          <h2>{result.total > 0 ? 'No sales on this page' : 'No sales recorded yet'}</h2>
          <p>{result.total > 0
            ? 'The history changed while you were browsing. Return to an available page.'
            : 'Recorded sales will appear here.'}</p>
          {result.has_previous && (
            <button className="secondary-button" type="button" onClick={() => changePage(page - 1)}>
              Previous page
            </button>
          )}
        </div>
      )}
      {!error && sales.length > 0 && (
        <>
          <div className="catalogue-table-wrap" aria-busy={loading}>
            <table className="catalogue-table sales-table">
              <thead>
                <tr>
                  <th scope="col">Sale</th>
                  <th scope="col">Date and time (Lesotho)</th>
                  <th scope="col">Reference</th>
                  <th scope="col">Lines</th>
                  <th scope="col">Total</th>
                  <th scope="col"><span className="visually-hidden">Actions</span></th>
                </tr>
              </thead>
              <tbody>
                {sales.map((sale) => (
                  <tr key={sale.id}>
                    <td>#{sale.id}</td>
                    <td>{formatSaleTimestamp(sale.sold_at)}</td>
                    <td>{sale.reference || '—'}</td>
                    <td>{sale.items.length}</td>
                    <td>{formatSaleMoney(sale.total_amount)}</td>
                    <td><Link to={`/app/sales/${sale.id}`}>View details</Link></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <nav className="catalogue-pagination" aria-label="Sales pages">
            <span>Sales page</span>
            <div>
              <button
                className="secondary-button"
                type="button"
                disabled={!result.has_previous || loading}
                onClick={() => changePage(page - 1)}
              >
                Previous
              </button>
              <span aria-live="polite">
                Page {result.page} of {Math.max(result.total_pages, 1)} · {result.total} sales
              </span>
              <button
                className="secondary-button"
                type="button"
                disabled={!result.has_next || loading}
                onClick={() => changePage(page + 1)}
              >
                Next
              </button>
            </div>
          </nav>
        </>
      )}
    </section>
  )
}
