import { useEffect, useRef, useState } from 'react'
import { Link, useLocation } from 'react-router-dom'
import { ApiError } from '../api/client.js'
import { inventoryApi, MOVEMENT_PAGE_SIZE } from '../api/inventory.js'
import { useAuth } from '../auth/useAuth.js'
import StockOperationPanel from '../components/StockOperationPanel.jsx'
import TrackingPanel from '../components/TrackingPanel.jsx'
import { useUncertainStockOperations } from '../components/uncertainStockOperationContext.js'
import { formatUtcTimestamp } from '../utils/reorderFormatting.js'

function errorMessage(error) {
  if (error instanceof ApiError) {
    if (error.status === 403) return 'You do not have permission to view this product.'
    if (error.status === 404) return 'This product could not be found.'
    if (error.status >= 500) return 'StockWise is temporarily unavailable. Please try again.'
    return error.detail || 'The product could not be loaded.'
  }
  return 'The product could not be loaded. Please try again.'
}

function displayValue(value) {
  return value === null || value === undefined || value === '' ? '—' : String(value)
}

function displayMovementError(error) {
  if (error instanceof ApiError && error.status === 403) {
    return 'You do not have permission to view movement history.'
  }
  if (error instanceof ApiError && error.status >= 500) {
    return 'Movement history is temporarily unavailable. Please try again.'
  }
  return errorMessage(error)
}

function MovementType({ type }) {
  const className = {
    RECEIVE: 'movement-receive',
    ISSUE: 'movement-issue',
    ADJUSTMENT: 'movement-adjustment',
  }[type] || 'movement-unknown'

  return <span className={`movement-type ${className}`}>{type}</span>
}

export default function ProductDetailsPage({ productId }) {
  const { user } = useAuth()
  const {
    unresolvedProducts,
    reconciledSnapshots,
    storageRestoreError,
    storageReady,
    submitStockOperation,
    isUnresolved,
    reconcile,
  } = useUncertainStockOperations()
  const location = useLocation()
  const productKey = String(productId)
  const unresolvedOperation = unresolvedProducts.get(productKey)
  const reconciledSnapshot = reconciledSnapshots.get(productKey)
  const [product, setProduct] = useState(null)
  const [balance, setBalance] = useState(() => reconciledSnapshot?.balance ?? null)
  const [productLoading, setProductLoading] = useState(true)
  const [productError, setProductError] = useState('')
  const [movements, setMovements] = useState(() => reconciledSnapshot?.movements ?? null)
  const [movementLoading, setMovementLoading] = useState(() => !reconciledSnapshot)
  const [movementError, setMovementError] = useState('')
  const [page, setPage] = useState(1)
  const [movementRefresh, setMovementRefresh] = useState(0)
  const [actionError, setActionError] = useState('')
  const [actionLoading, setActionLoading] = useState(false)
  const [notice, setNotice] = useState(location.state?.notice || '')
  const [balanceRefreshError, setBalanceRefreshError] = useState('')
  const [balanceRefreshing, setBalanceRefreshing] = useState(false)
  const balanceRequestGeneration = useRef(0)
  const movementRequestGeneration = useRef(0)
  const componentMounted = useRef(false)

  useEffect(() => {
    componentMounted.current = true
    return () => {
      componentMounted.current = false
      balanceRequestGeneration.current += 1
    }
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    let current = true
    const requestGeneration = ++balanceRequestGeneration.current

    Promise.all([
      inventoryApi.getProduct(productId, { signal: controller.signal }),
      inventoryApi.getBalance(productId, { signal: controller.signal }),
    ])
      .then(([productResponse, balanceResponse]) => {
        if (!current) return
        setProduct(productResponse)
        if (requestGeneration === balanceRequestGeneration.current) {
          setBalance(balanceResponse)
        }
        setProductLoading(false)
      })
      .catch((error) => {
        if (!current) return
        setProductError(errorMessage(error))
        setProductLoading(false)
      })

    return () => {
      current = false
      balanceRequestGeneration.current += 1
      controller.abort()
    }
  }, [productId])

  useEffect(() => {
    const controller = new AbortController()
    let current = true
    const requestGeneration = ++movementRequestGeneration.current
    inventoryApi.getProductMovements(productId, {
      page,
      page_size: MOVEMENT_PAGE_SIZE,
      signal: controller.signal,
    })
      .then((response) => {
        if (!current || requestGeneration !== movementRequestGeneration.current) return
        setMovements(response)
        setMovementError('')
        setMovementLoading(false)
      })
      .catch((error) => {
        if (!current || requestGeneration !== movementRequestGeneration.current) return
        setMovementError(displayMovementError(error))
        setMovementLoading(false)
      })

    return () => {
      current = false
      movementRequestGeneration.current += 1
      controller.abort()
    }
  }, [productId, page, movementRefresh])

  // Apply a successful app-level reconciliation snapshot to this route's local display state.
  // oxlint-disable react/set-state-in-effect
  useEffect(() => {
    if (!reconciledSnapshot) return
    ++balanceRequestGeneration.current
    ++movementRequestGeneration.current
    setBalance(reconciledSnapshot.balance)
    setBalanceRefreshError('')
    setBalanceRefreshing(false)
    setMovements(reconciledSnapshot.movements)
    setMovementError('')
    setMovementLoading(false)
    setPage(1)
  }, [productKey, reconciledSnapshot])
  // oxlint-enable react/set-state-in-effect

  function changeMovementPage(nextPage) {
    setMovementLoading(true)
    setMovementError('')
    setMovements(null)
    setPage(nextPage)
  }

  function retryMovements() {
    setMovementLoading(true)
    setMovementError('')
    setMovements(null)
    setMovementRefresh((value) => value + 1)
  }

  async function refreshAfterStockOperation(result, operationId) {
    const requestGeneration = ++balanceRequestGeneration.current
    if (!componentMounted.current) return
    setBalance(result.balance)
    setBalanceRefreshError('')
    setBalanceRefreshing(true)
    try {
      const refreshed = await reconcile(productKey, operationId)
      if (refreshed.ok && componentMounted.current && requestGeneration === balanceRequestGeneration.current) {
        setBalance(refreshed.snapshot.balance)
        setMovements(refreshed.snapshot.movements)
        setMovementError('')
        setMovementLoading(false)
        setPage(1)
      } else if (!refreshed.ok && componentMounted.current && requestGeneration === balanceRequestGeneration.current) {
        setBalanceRefreshError('The operation was confirmed, but balance and movement history could not both be reconciled. The product remains locked; use the reconciliation control to retry.')
      }
    } catch {
      if (componentMounted.current && requestGeneration === balanceRequestGeneration.current) {
        setBalanceRefreshError('The operation was confirmed, but balance and movement history could not both be reconciled. The product remains locked; use the reconciliation control to retry.')
      }
    } finally {
      if (componentMounted.current && requestGeneration === balanceRequestGeneration.current) {
        setBalanceRefreshing(false)
      }
    }
  }

  async function retryBalanceRefresh() {
    const requestGeneration = ++balanceRequestGeneration.current
    setBalanceRefreshing(true)
    setBalanceRefreshError('')
    try {
      const updatedBalance = await inventoryApi.getBalance(productId)
      if (componentMounted.current && requestGeneration === balanceRequestGeneration.current) {
        setBalance(updatedBalance)
      }
    } catch {
      if (componentMounted.current && requestGeneration === balanceRequestGeneration.current) {
        setBalanceRefreshError('Balance refresh failed. Retry when the service is available.')
      }
    } finally {
      if (componentMounted.current && requestGeneration === balanceRequestGeneration.current) {
        setBalanceRefreshing(false)
      }
    }
  }

  async function refreshOperationState() {
    const result = await reconcile(productKey)
    if (result.ok && componentMounted.current) {
      ++balanceRequestGeneration.current
      ++movementRequestGeneration.current
      setBalance(result.snapshot.balance)
      setBalanceRefreshError('')
      setBalanceRefreshing(false)
      setMovements(result.snapshot.movements)
      setMovementError('')
      setMovementLoading(false)
      setPage(1)
    }
    return result
  }

  async function changeActivity() {
    if (!product || actionLoading) return
    if (product.is_active && !window.confirm(`Deactivate ${product.name}? It will remain in inventory history and can be reactivated later.`)) return
    setActionLoading(true)
    setActionError('')
    setNotice('')
    try {
      const updated = product.is_active
        ? await inventoryApi.deactivateProduct(productId)
        : await inventoryApi.updateProduct(productId, { is_active: true })
      setProduct(updated)
      setNotice(updated.is_active ? 'Product reactivated.' : 'Product deactivated. Existing stock and movement history were preserved.')
    } catch (error) {
      setActionError(error instanceof ApiError ? error.detail : 'The product activity could not be changed. Please try again.')
    } finally {
      setActionLoading(false)
    }
  }

  if (productLoading) {
    return <p className="catalogue-status" role="status">Loading product details…</p>
  }

  if (productError) {
    return (
      <section className="product-details-page" aria-labelledby="product-error-heading">
        <Link className="back-link" to="/app/inventory">← Back to catalogue</Link>
        <div className="catalogue-error" role="alert">
          <h1 id="product-error-heading">Product unavailable</h1>
          <p>{productError}</p>
        </div>
      </section>
    )
  }

  const totalPages = movements?.total_pages ?? 0

  return (
    <section className="product-details-page" aria-labelledby="product-heading">
      <Link className="back-link" to="/app/inventory">← Back to catalogue</Link>

      <div className="product-details-heading">
        <div>
          <p className="eyebrow">Product details</p>
          <h1 id="product-heading">{product.name}</h1>
          <p className="product-sku">SKU {product.sku}</p>
        </div>
        <div className="product-admin-actions">
          <span className={`activity-pill ${product.is_active ? 'is-active' : 'is-inactive'}`}>
            {product.is_active ? 'Active' : 'Inactive'}
          </span>
          {user?.role === 'owner' && <>
            <Link className="secondary-button button-link" to={`/app/inventory/products/${productId}/edit`}>Edit product</Link>
            <button className={product.is_active ? 'danger-button' : 'secondary-button'} type="button" disabled={actionLoading} onClick={changeActivity}>
              {actionLoading ? 'Updating…' : product.is_active ? 'Deactivate product' : 'Reactivate product'}
            </button>
          </>}
        </div>
      </div>

      {notice && <p className="success-notice" role="status">{notice}</p>}
      {actionError && <div className="catalogue-error" role="alert"><p>{actionError}</p></div>}

      <section className="product-detail-card" aria-label="Product information">
        <dl className="product-detail-grid">
          <div><dt>Description</dt><dd>{displayValue(product.description)}</dd></div>
          <div><dt>Category</dt><dd>{displayValue(product.category)}</dd></div>
          <div><dt>Unit</dt><dd>{product.unit}</dd></div>
          <div><dt>On hand</dt><dd>{displayValue(balance.quantity_on_hand)} <span>{product.unit}</span></dd></div>
          <div><dt>Cost price (LSL)</dt><dd>{displayValue(product.cost_price)}</dd></div>
          <div><dt>Selling price (LSL)</dt><dd>{displayValue(product.selling_price)}</dd></div>
          <div><dt>Reorder level</dt><dd>{displayValue(product.reorder_level)}</dd></div>
          <div><dt>Safety stock</dt><dd>{displayValue(product.safety_stock)}</dd></div>
          <div><dt>Lead time</dt><dd>{displayValue(product.lead_time_days)} days</dd></div>
          <div><dt>Inventory tracking</dt><dd>{product.tracking_started_at ? `Active since ${formatUtcTimestamp(product.tracking_started_at)}` : 'Not activated'}</dd></div>
        </dl>
      </section>

      <TrackingPanel
        product={product}
        canActivate={user?.role === 'owner'}
        onActivated={(updated) => setProduct(updated)}
      />

      {user?.role === 'owner' && (
        <>
          {balanceRefreshing && <p className="catalogue-status" role="status">Refreshing confirmed balance…</p>}
          {balanceRefreshError && <div className="catalogue-error" role="alert"><p>{balanceRefreshError}</p><button className="secondary-button" type="button" disabled={balanceRefreshing} onClick={retryBalanceRefresh}>Retry balance refresh</button></div>}
          <StockOperationPanel
            product={product}
            balance={balance}
            onSuccess={refreshAfterStockOperation}
            onRefreshBalance={retryBalanceRefresh}
            submitStockOperation={submitStockOperation}
            onRefreshState={refreshOperationState}
            isOperationUnresolved={() => isUnresolved(productKey)}
            unresolvedOperation={unresolvedOperation}
            storageRestoreError={storageRestoreError}
            storageReady={storageReady}
            balanceRefreshing={balanceRefreshing}
          />
        </>
      )}

      <section className="movement-history" aria-labelledby="movement-heading">
        <div className="movement-heading">
          <div>
            <p className="eyebrow">Stock record</p>
            <h2 id="movement-heading">Movement history</h2>
          </div>
        </div>

        {movementLoading && <p className="catalogue-status" role="status">Loading movement history…</p>}

        {movementError && (
          <div className="catalogue-error" role="alert">
            <p>{movementError}</p>
            <button className="secondary-button" type="button" onClick={retryMovements}>Try again</button>
          </div>
        )}

        {!movementLoading && !movementError && movements?.items.length === 0 && (
          <div className="catalogue-empty" role="status">
            <h3>No movements recorded</h3>
            <p>This product has no stock movement history.</p>
          </div>
        )}

        {!movementError && movements?.items.length > 0 && (
          <>
            <div className="catalogue-table-wrap movement-table-wrap" aria-busy={movementLoading}>
              <table className="catalogue-table movement-table">
                <thead>
                  <tr>
                    <th scope="col">Type</th>
                    <th scope="col">Quantity</th>
                    <th scope="col">Before</th>
                    <th scope="col">After</th>
                    <th scope="col">Reason</th>
                    <th scope="col">Reference</th>
                    <th scope="col">Date and time (UTC)</th>
                  </tr>
                </thead>
                <tbody>
                  {movements.items.map((movement) => (
                    <tr key={movement.id}>
                      <td><MovementType type={movement.movement_type} /></td>
                      <td className="decimal-cell">{displayValue(movement.quantity)} {product.unit}</td>
                      <td className="decimal-cell">{displayValue(movement.quantity_before)} {product.unit}</td>
                      <td className="decimal-cell">{displayValue(movement.quantity_after)} {product.unit}</td>
                      <td>{displayValue(movement.reason)}</td>
                      <td>{displayValue(movement.reference)}</td>
                      <td><time dateTime={movement.created_at}>{movement.created_at} UTC</time></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <nav className="catalogue-pagination" aria-label="Movement history pages">
              <span>Movement page</span>
              <div>
                <button className="secondary-button" type="button" disabled={!movements.has_previous || movementLoading} onClick={() => changeMovementPage(page - 1)}>
                  Previous
                </button>
                <span aria-live="polite">Page {movements.page} of {Math.max(totalPages, 1)}</span>
                <button className="secondary-button" type="button" disabled={!movements.has_next || movementLoading} onClick={() => changeMovementPage(page + 1)}>
                  Next
                </button>
              </div>
            </nav>
          </>
        )}
      </section>
    </section>
  )
}
