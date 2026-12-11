import { useCallback, useEffect, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { ApiError } from '../api/client.js'
import { inventoryApi } from '../api/inventory.js'
import PendingSaleNotice from '../components/PendingSaleNotice.jsx'
import { useSalesSubmission } from '../components/SalesSubmissionContext.js'
import { formatSaleMoney } from '../utils/salesFormatting.js'

const PRODUCT_PAGE_SIZE = 100

function normalizeDecimal(value) {
  const trimmed = value.trim()
  if (trimmed === '.') return ''
  if (trimmed.startsWith('.')) return `0${trimmed}`
  if (trimmed.endsWith('.')) return trimmed.slice(0, -1)
  return trimmed
}

function validateDecimal(value, { places, digits, positive, label }) {
  const normalized = normalizeDecimal(value)
  const [whole = '', fraction = ''] = normalized.split('.')
  if (!normalized || !/^\d+(?:\.\d*)?$/.test(normalized) || fraction.length > places) {
    return `${label} must be a decimal value with up to ${places} decimal places.`
  }
  if (whole.replace(/^0+/, '').length + fraction.length > digits) {
    return `${label} exceeds the supported number of digits.`
  }
  const scaled = BigInt(`${whole}${fraction.padEnd(places, '0')}`)
  if (positive && scaled === 0n) return `${label} must be greater than zero.`
  return ''
}

function validateSale(lines, reference) {
  const errors = { lines: {}, reference: '' }
  if (reference.trim().length > 200) errors.reference = 'Reference must be 200 characters or fewer.'
  lines.forEach((line) => {
    const lineErrors = {}
    if (!/^[1-9]\d*$/.test(line.productId)) lineErrors.productId = 'Select an active product.'
    const quantityError = validateDecimal(line.quantity, {
      places: 3, digits: 14, positive: true, label: 'Quantity',
    })
    if (quantityError) lineErrors.quantity = quantityError
    const priceError = validateDecimal(line.unitPrice, {
      places: 2, digits: 12, positive: false, label: 'Actual unit price',
    })
    if (priceError) lineErrors.unitPrice = priceError
    if (Object.keys(lineErrors).length) errors.lines[line.id] = lineErrors
  })
  return errors
}

function hasValidationErrors(errors) {
  return Boolean(errors.reference || Object.keys(errors.lines).length)
}

function apiErrorMessage(error) {
  if (error instanceof ApiError) {
    if (error.status === 401) return 'Your session has expired. Sign in again before recording a sale.'
    if (error.status === 403) return 'Only an owner can record sales.'
    if (error.status === 404) return 'A selected product no longer exists. Review the sale and try again.'
    if (error.status === 422) return `The server rejected one or more sale values. Review the form. ${error.detail}`
    if (error.status === 409 && /Inactive products/i.test(error.detail)) {
      return 'An inactive product cannot be sold. Refresh the active product list and review the sale.'
    }
    if (error.status === 409 && /Idempotency-Key/i.test(error.detail)) {
      return 'The server found this key associated with a different request. The sale remains blocked for manual review.'
    }
    if (error.status === 409) {
      return 'Stock changed or is insufficient for this sale. Review the quantity and current inventory before creating a new sale.'
    }
    if (error.kind === 'network' || error.kind === 'server' || error.kind === 'protocol'
      || !Number.isInteger(error.status) || error.status >= 500) {
      return 'The sale outcome is uncertain. The exact request was saved; do not start another sale.'
    }
    return error.detail || 'The sale could not be recorded.'
  }
  return 'The sale could not be recorded. Check the saved recovery state before continuing.'
}

function emptyLine(id) {
  return { id, productId: '', quantity: '', unitPrice: '' }
}

export default function SaleCreatePage() {
  const navigate = useNavigate()
  const {
    pendingSale,
    storageError,
    submitting,
    submitNewSale,
  } = useSalesSubmission()
  const [products, setProducts] = useState([])
  const [productPage, setProductPage] = useState(0)
  const [hasMoreProducts, setHasMoreProducts] = useState(false)
  const [productsLoading, setProductsLoading] = useState(true)
  const [productsError, setProductsError] = useState('')
  const [lines, setLines] = useState([emptyLine(1)])
  const [reference, setReference] = useState('')
  const [validationErrors, setValidationErrors] = useState({ lines: {}, reference: '' })
  const [reviewing, setReviewing] = useState(false)
  const [submitError, setSubmitError] = useState('')
  const nextLineId = useRef(2)
  const productRequest = useRef(null)

  const loadProducts = useCallback(async (page, append) => {
    productRequest.current?.abort()
    const controller = new AbortController()
    productRequest.current = controller
    setProductsLoading(true)
    setProductsError('')
    try {
      const result = await inventoryApi.listProducts({
        page,
        page_size: PRODUCT_PAGE_SIZE,
        is_active: true,
        signal: controller.signal,
      })
      if (controller.signal.aborted) return
      setProducts((current) => append
        ? [...current, ...result.items.filter((item) => !current.some((existing) => existing.id === item.id))]
        : result.items)
      setProductPage(result.page)
      setHasMoreProducts(result.has_next)
    } catch (error) {
      if (!controller.signal.aborted) {
        setProductsError(error instanceof ApiError
          ? error.detail || 'Active products could not be loaded.'
          : 'Active products could not be loaded. Check your connection and try again.')
      }
    } finally {
      if (!controller.signal.aborted) setProductsLoading(false)
    }
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    productRequest.current = controller
    inventoryApi.listProducts({
      page: 1,
      page_size: PRODUCT_PAGE_SIZE,
      is_active: true,
      signal: controller.signal,
    })
      .then((result) => {
        if (controller.signal.aborted) return
        setProducts(result.items)
        setProductPage(result.page)
        setHasMoreProducts(result.has_next)
      })
      .catch((error) => {
        if (controller.signal.aborted) return
        setProductsError(error instanceof ApiError
          ? error.detail || 'Active products could not be loaded.'
          : 'Active products could not be loaded. Check your connection and try again.')
      })
      .finally(() => {
        if (!controller.signal.aborted) setProductsLoading(false)
      })
    return () => productRequest.current?.abort()
  }, [])

  function updateLine(id, field, value) {
    setLines((current) => current.map((line) => line.id === id
      ? { ...line, [field]: value }
      : line))
    setValidationErrors((current) => {
      const lineErrors = current.lines[id]
      if (!lineErrors || !(field in lineErrors)) return current
      const nextLines = { ...current.lines }
      const nextErrors = { ...lineErrors }
      delete nextErrors[field]
      if (Object.keys(nextErrors).length) nextLines[id] = nextErrors
      else delete nextLines[id]
      return { ...current, lines: nextLines }
    })
  }

  function addLine() {
    setLines((current) => [...current, emptyLine(nextLineId.current++)])
  }

  function removeLine(id) {
    if (lines.length < 2) return
    setLines((current) => current.filter((line) => line.id !== id))
    setValidationErrors((current) => {
      const nextLines = { ...current.lines }
      delete nextLines[id]
      return { ...current, lines: nextLines }
    })
  }

  function reviewSale(event) {
    event.preventDefault()
    setSubmitError('')
    const errors = validateSale(lines, reference)
    setValidationErrors(errors)
    if (hasValidationErrors(errors)) {
      const firstInvalidLine = lines.find((line) => errors.lines[line.id])
      const lineErrors = firstInvalidLine ? errors.lines[firstInvalidLine.id] : null
      const invalidField = lineErrors
        ? lineErrors.productId
          ? `sale-product-${firstInvalidLine.id}`
          : lineErrors.quantity
            ? `sale-quantity-${firstInvalidLine.id}`
            : `sale-price-${firstInvalidLine.id}`
        : errors.reference
          ? 'sale-reference'
          : null
      if (invalidField) document.getElementById(invalidField)?.focus()
      return
    }
    setReviewing(true)
  }

  async function confirmSale() {
    setSubmitError('')
    const payload = {
      items: lines.map((line) => ({
        product_id: Number(line.productId),
        quantity: normalizeDecimal(line.quantity),
        unit_price: normalizeDecimal(line.unitPrice),
      })),
    }
    if (reference.trim()) payload.reference = reference.trim()
    try {
      const outcome = await submitNewSale(payload)
      if (outcome.kind === 'busy') {
        setSubmitError('Another tab is resolving a sale. Wait for it to finish before submitting.')
        return
      }
      if (outcome.kind === 'blocked') {
        setSubmitError('An earlier sale remains unresolved. Resolve it before recording another sale.')
        return
      }
      navigate(`/app/sales/${outcome.result.id}`, { replace: true })
    } catch (error) {
      setSubmitError(apiErrorMessage(error))
    }
  }

  const selectedProducts = new Map(products.map((product) => [String(product.id), product]))
  const blocked = Boolean(storageError || pendingSale || submitting)

  return (
    <section className="sale-create-page" aria-labelledby="sale-create-heading">
      <Link className="back-link" to="/app/sales">← Back to sales history</Link>
      <header className="sales-heading">
        <div>
          <p className="eyebrow">Owner sales</p>
          <h1 id="sale-create-heading">Record a sale</h1>
          <p>Sale time is assigned by the server. Stock is deducted only when the sale is confirmed.</p>
        </div>
      </header>

      <PendingSaleNotice />
      {!pendingSale && !storageError && (
        <>
          {productsError && (
            <div className="catalogue-error" role="alert">
              <p>{productsError}</p>
              <button
                className="secondary-button"
                type="button"
                onClick={() => loadProducts(productPage || 1, productPage > 0)}
              >
                Retry active products
              </button>
            </div>
          )}
          {productsLoading && <p className="catalogue-status" role="status">Loading active products…</p>}
          {!productsLoading && !productsError && products.length === 0 && (
            <div className="catalogue-empty" role="status">
              <h2>No active products</h2>
              <p>Activate a product before recording a sale.</p>
              <Link className="secondary-button button-link" to="/app/inventory">Open inventory</Link>
            </div>
          )}
          {products.length > 0 && (
            <form className="sale-form" onSubmit={reviewSale} noValidate>
              {submitError && <div className="catalogue-error" role="alert"><p>{submitError}</p></div>}
              <div className="sale-lines">
                {lines.map((line, index) => {
                  const fieldErrors = validationErrors.lines[line.id] || {}
                  const selectedProduct = selectedProducts.get(line.productId)
                  return (
                    <fieldset className="sale-line" key={line.id} disabled={blocked || reviewing}>
                      <legend>Item {index + 1}</legend>
                      <div className="sale-line-grid">
                        <div className="form-field">
                          <label htmlFor={`sale-product-${line.id}`}>Active product</label>
                          <select
                            id={`sale-product-${line.id}`}
                            required
                            value={line.productId}
                            onChange={(event) => {
                              updateLine(line.id, 'productId', event.target.value)
                              setLines((current) => current.map((entry) => entry.id === line.id
                                ? { ...entry, productId: event.target.value, unitPrice: '' }
                                : entry))
                            }}
                            aria-invalid={fieldErrors.productId ? 'true' : undefined}
                            aria-describedby={fieldErrors.productId ? `sale-product-${line.id}-error` : undefined}
                          >
                            <option value="">Choose a product</option>
                            {products.map((product) => (
                              <option key={product.id} value={String(product.id)}>
                                {product.sku} — {product.name} ({product.unit})
                              </option>
                            ))}
                          </select>
                          {fieldErrors.productId && (
                            <span className="field-error" id={`sale-product-${line.id}-error`}>{fieldErrors.productId}</span>
                          )}
                        </div>
                        <div className="form-field">
                          <label htmlFor={`sale-quantity-${line.id}`}>Quantity</label>
                          <input
                            id={`sale-quantity-${line.id}`}
                            required
                            inputMode="decimal"
                            type="text"
                            value={line.quantity}
                            onChange={(event) => updateLine(line.id, 'quantity', event.target.value)}
                            aria-invalid={fieldErrors.quantity ? 'true' : undefined}
                            aria-describedby={fieldErrors.quantity ? `sale-quantity-${line.id}-error` : undefined}
                          />
                          {fieldErrors.quantity && (
                            <span className="field-error" id={`sale-quantity-${line.id}-error`}>{fieldErrors.quantity}</span>
                          )}
                        </div>
                        <div className="form-field">
                          <label htmlFor={`sale-price-${line.id}`}>Actual unit price (LSL)</label>
                          <input
                            id={`sale-price-${line.id}`}
                            required
                            inputMode="decimal"
                            type="text"
                            value={line.unitPrice}
                            onChange={(event) => updateLine(line.id, 'unitPrice', event.target.value)}
                            aria-invalid={fieldErrors.unitPrice ? 'true' : undefined}
                            aria-describedby={`sale-price-${line.id}-help${fieldErrors.unitPrice ? ` sale-price-${line.id}-error` : ''}`}
                          />
                          <span id={`sale-price-${line.id}-help`} className="sale-field-help">
                            {selectedProduct
                              ? `Catalogue selling price ${formatSaleMoney(selectedProduct.selling_price)} is a reference only. Enter the actual transaction price.`
                              : 'Enter the actual transaction price; catalogue price is never submitted automatically.'}
                          </span>
                          {fieldErrors.unitPrice && (
                            <span className="field-error" id={`sale-price-${line.id}-error`}>{fieldErrors.unitPrice}</span>
                          )}
                        </div>
                      </div>
                      {lines.length > 1 && (
                        <button
                          className="danger-button sale-remove-line"
                          type="button"
                          onClick={() => removeLine(line.id)}
                        >
                          Remove item {index + 1}
                        </button>
                      )}
                    </fieldset>
                  )
                })}
              </div>
              {hasMoreProducts && (
                <button
                  className="secondary-button"
                  type="button"
                  disabled={productsLoading}
                  onClick={() => loadProducts(productPage + 1, true)}
                >
                  {productsLoading ? 'Loading products…' : 'Load more active products'}
                </button>
              )}
              {productsError && products.length > 0 && <p className="field-error">{productsError}</p>}
              <div className="form-field sale-reference-field">
                <label htmlFor="sale-reference">Reference (optional)</label>
                <input
                  id="sale-reference"
                  type="text"
                  maxLength={200}
                  value={reference}
                  onChange={(event) => {
                    setReference(event.target.value)
                    if (validationErrors.reference) {
                      setValidationErrors((current) => ({ ...current, reference: '' }))
                    }
                  }}
                  disabled={blocked || reviewing}
                  aria-invalid={validationErrors.reference ? 'true' : undefined}
                  aria-describedby={validationErrors.reference ? 'sale-reference-error' : undefined}
                />
                {validationErrors.reference && (
                  <span className="field-error" id="sale-reference-error">{validationErrors.reference}</span>
                )}
              </div>
              {reviewing && (
                <section className="operation-review" aria-labelledby="sale-review-heading">
                  <h2 id="sale-review-heading">Review sale</h2>
                  <ul>
                    {lines.map((line) => {
                      const product = selectedProducts.get(line.productId)
                      return (
                        <li key={line.id}>
                          {product?.name || `Product ${line.productId}`}: {normalizeDecimal(line.quantity)}
                          {' '}at LSL {normalizeDecimal(line.unitPrice)}
                        </li>
                      )
                    })}
                  </ul>
                  <p>{reference.trim() ? `Reference: ${reference.trim()}` : 'No reference supplied.'}</p>
                  <p>The server calculates and returns the sale total. No browser total is used.</p>
                  <div className="product-form-actions">
                    <button className="primary-button" type="button" onClick={confirmSale} disabled={submitting}>
                      {submitting ? 'Recording sale…' : 'Confirm and record sale'}
                    </button>
                    <button className="secondary-button" type="button" onClick={() => setReviewing(false)} disabled={submitting}>
                      Edit sale
                    </button>
                  </div>
                </section>
              )}
              {!reviewing && (
                <div className="product-form-actions">
                  <button
                    className="secondary-button"
                    type="button"
                    onClick={addLine}
                    disabled={blocked || productsLoading}
                  >
                    Add another item
                  </button>
                  <button
                    className="primary-button"
                    type="submit"
                    disabled={blocked || productsLoading}
                  >
                    Review sale
                  </button>
                </div>
              )}
            </form>
          )}
        </>
      )}
    </section>
  )
}
