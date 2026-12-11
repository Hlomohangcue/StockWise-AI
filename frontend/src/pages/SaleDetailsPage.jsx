import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { ApiError } from '../api/client.js'
import { salesApi } from '../api/sales.js'
import PendingSaleNotice from '../components/PendingSaleNotice.jsx'
import { formatSaleMoney, formatSaleTimestamp } from '../utils/salesFormatting.js'

function detailError(error) {
  if (error instanceof ApiError && error.status === 404) return 'This sale could not be found.'
  if (error instanceof ApiError && error.status === 401) return 'Your session has expired. Sign in again to view this sale.'
  if (error instanceof ApiError && error.status === 403) return 'You do not have permission to view this sale.'
  return 'Sale details could not be loaded. Check your connection and try again.'
}

export default function SaleDetailsPage() {
  const { saleId } = useParams()
  const [sale, setSale] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [refreshKey, setRefreshKey] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    let current = true
    salesApi.getSale(saleId, { signal: controller.signal })
      .then((response) => {
        if (current) setSale(response)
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
  }, [saleId, refreshKey])

  function retry() {
    setLoading(true)
    setError('')
    setSale(null)
    setRefreshKey((value) => value + 1)
  }

  return (
    <section className="sales-page" aria-labelledby="sale-details-heading">
      <Link className="back-link" to="/app/sales">← Back to sales history</Link>
      <PendingSaleNotice />
      {loading && <p className="catalogue-status" role="status">Loading sale details…</p>}
      {error && (
        <div className="catalogue-error" role="alert">
          <p>{error}</p>
          <button className="secondary-button" type="button" onClick={retry}>Retry sale details</button>
        </div>
      )}
      {!loading && !error && sale && (
        <>
          <header className="sales-heading">
            <div>
              <p className="eyebrow">Sale #{sale.id}</p>
              <h1 id="sale-details-heading">Sale details</h1>
            </div>
          </header>
          <dl className="sale-summary">
            <div><dt>Recorded at (Lesotho)</dt><dd>{formatSaleTimestamp(sale.sold_at)}</dd></div>
            <div><dt>Reference</dt><dd>{sale.reference || '—'}</dd></div>
            <div><dt>Sale total</dt><dd>{formatSaleMoney(sale.total_amount)}</dd></div>
          </dl>
          <div className="catalogue-table-wrap">
            <table className="catalogue-table sales-table">
              <caption className="visually-hidden">Items in sale {sale.id}</caption>
              <thead>
                <tr>
                  <th scope="col">SKU</th>
                  <th scope="col">Product</th>
                  <th scope="col">Quantity</th>
                  <th scope="col">Actual unit price</th>
                  <th scope="col">Line total</th>
                </tr>
              </thead>
              <tbody>
                {sale.items.map((item) => (
                  <tr key={item.id}>
                    <td>{item.product_sku}</td>
                    <td>{item.product_name}</td>
                    <td>{item.quantity}</td>
                    <td>{formatSaleMoney(item.unit_price)}</td>
                    <td>{formatSaleMoney(item.line_total)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </section>
  )
}
