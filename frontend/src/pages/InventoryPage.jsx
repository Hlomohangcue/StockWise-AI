import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { useAuth } from '../auth/useAuth.js'
import { ApiError } from '../api/client.js'
import { inventoryApi, PRODUCT_PAGE_SIZE } from '../api/inventory.js'

const BALANCE_CONCURRENCY = 4

function errorMessage(error) {
  if (error instanceof ApiError) {
    if (error.status === 403) return 'You do not have permission to view inventory.'
    if (error.status === 404) return 'The requested inventory data could not be found.'
    if (error.status === 422) return 'The inventory request was not accepted. Please refresh and try again.'
    if (error.status >= 500) return 'StockWise is temporarily unavailable. Please try again.'
    return error.detail || 'Inventory could not be loaded.'
  }
  return 'Inventory could not be loaded. Please try again.'
}

function displayDecimal(value) {
  if (value === null || value === undefined) return '—'
  return String(value)
}

export default function InventoryPage() {
  const { user } = useAuth()
  const [filter, setFilter] = useState('all')
  const [page, setPage] = useState(1)
  const [result, setResult] = useState(null)
  const [balances, setBalances] = useState({})
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [refreshKey, setRefreshKey] = useState(0)
  const balanceCache = useRef(new Map())

  useEffect(() => {
    const controller = new AbortController()
    let current = true

    const is_active = filter === 'all' ? undefined : filter === 'active'
    inventoryApi.listProducts({ page, page_size: PRODUCT_PAGE_SIZE, is_active, signal: controller.signal })
      .then(async (response) => {
        if (!current) return
        setResult(response)
        const pageBalances = {}
        const products = response.items
        let next = 0

        async function loadNextBalance() {
          while (current) {
            const index = next
            next += 1
            if (index >= products.length) return
            const product = products[index]
            const cached = balanceCache.current.get(product.id)
            if (cached !== undefined) {
              pageBalances[product.id] = cached
              if (current) setBalances({ ...pageBalances })
              continue
            }
            try {
              const balance = await inventoryApi.getBalance(product.id, { signal: controller.signal })
              if (!current) return
              balanceCache.current.set(product.id, balance.quantity_on_hand)
              pageBalances[product.id] = balance.quantity_on_hand
              setBalances({ ...pageBalances })
            } catch (balanceError) {
              if (!current) return
              pageBalances[product.id] = { error: errorMessage(balanceError) }
              setBalances({ ...pageBalances })
            }
          }
        }

        await Promise.all(
          Array.from(
            { length: Math.min(BALANCE_CONCURRENCY, products.length) },
            () => loadNextBalance(),
          ),
        )
        if (current) setLoading(false)
      })
      .catch((requestError) => {
        if (!current) return
        setError(errorMessage(requestError))
        setLoading(false)
      })

    return () => {
      current = false
      controller.abort()
    }
  }, [filter, page, refreshKey])

  function changeFilter(event) {
    setLoading(true)
    setError('')
    setResult(null)
    setBalances({})
    setFilter(event.target.value)
    setPage(1)
  }

  function changePage(nextPage) {
    setLoading(true)
    setError('')
    setResult(null)
    setBalances({})
    setPage(nextPage)
  }

  function retry() {
    setLoading(true)
    setError('')
    setResult(null)
    setBalances({})
    setRefreshKey((value) => value + 1)
  }

  function refreshInventory() {
    balanceCache.current.clear()
    retry()
  }

  const products = result?.items ?? []
  const totalPages = result?.total_pages ?? 0

  return (
    <section className="catalogue-page" aria-labelledby="inventory-heading">
      <div className="catalogue-heading">
        <div>
          <p className="eyebrow">Inventory</p>
          <h1 id="inventory-heading">Product catalogue</h1>
          <p>Browse products and their current on-hand quantities.</p>
        </div>
        {user?.role === 'owner' && <Link className="primary-button button-link" to="/app/inventory/products/new">Add product</Link>}
        <label className="catalogue-filter">
          <span>Activity</span>
          <select aria-label="Filter products by activity" value={filter} onChange={changeFilter}>
            <option value="all">All products</option>
            <option value="active">Active</option>
            <option value="inactive">Inactive</option>
          </select>
        </label>
        <button className="secondary-button catalogue-refresh" type="button" onClick={refreshInventory} disabled={loading}>
          Refresh inventory
        </button>
      </div>

      {error && (
        <div className="catalogue-error" role="alert">
          <p>{error}</p>
          <button className="secondary-button" type="button" onClick={retry}>
            Try again
          </button>
        </div>
      )}

      {loading && <p className="catalogue-status" role="status">Loading products and balances…</p>}

      {!loading && !error && products.length === 0 && (
        <div className="catalogue-empty" role="status">
          <h2>{result?.total ? 'No products on this page' : 'No products found'}</h2>
          <p>{result?.total ? 'The catalogue changed while you were browsing. Return to a page with products.' : 'There are no products for this activity filter.'}</p>
          {result?.has_previous && (
            <button className="secondary-button" type="button" onClick={() => changePage(Math.max(1, page - 1))}>
              Previous page
            </button>
          )}
        </div>
      )}

      {!error && products.length > 0 && (
        <>
          <div className="catalogue-table-wrap" aria-busy={loading}>
            <table className="catalogue-table">
              <thead>
                <tr>
                  <th scope="col">SKU</th>
                  <th scope="col">Product</th>
                  <th scope="col">Category</th>
                  <th scope="col">On hand</th>
                  <th scope="col">Status</th>
                </tr>
              </thead>
              <tbody>
                {products.map((product) => {
                  const balance = balances[product.id]
                  return (
                    <tr key={product.id}>
                      <td className="catalogue-sku">{product.sku}</td>
                      <td>
                        <Link className="catalogue-product-name" to={`/app/inventory/products/${product.id}`}>
                          {product.name}
                        </Link>
                        <span className="catalogue-unit">Unit: {product.unit}</span>
                      </td>
                      <td>{product.category || '—'}</td>
                      <td>
                        {balance === undefined ? 'Loading…' : balance?.error ? (
                          <span className="catalogue-balance-error" title={balance.error}>Unavailable</span>
                        ) : <>{displayDecimal(balance)} <span className="catalogue-unit-inline">{product.unit}</span></>}
                      </td>
                      <td>
                        <span className={`activity-pill ${product.is_active ? 'is-active' : 'is-inactive'}`}>
                          {product.is_active ? 'Active' : 'Inactive'}
                        </span>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
          <nav className="catalogue-pagination" aria-label="Product pages">
            <span>Product page</span>
            <div>
              <button className="secondary-button" type="button" disabled={!result.has_previous || loading} onClick={() => changePage(page - 1)}>
                Previous
              </button>
              <span aria-live="polite">Page {result.page} of {Math.max(totalPages, 1)}</span>
              <button className="secondary-button" type="button" disabled={!result.has_next || loading} onClick={() => changePage(page + 1)}>
                Next
              </button>
            </div>
          </nav>
        </>
      )}
    </section>
  )
}
