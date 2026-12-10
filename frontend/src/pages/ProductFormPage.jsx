import { useEffect, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { ApiError } from '../api/client.js'
import { inventoryApi } from '../api/inventory.js'
import { parseFieldValidation } from '../utils/fieldValidation.js'

const EMPTY_PRODUCT = {
  sku: '', name: '', description: '', category: '', unit: '', cost_price: '',
  selling_price: '', reorder_level: '0', safety_stock: '0', lead_time_days: '0', is_active: true,
}
const REQUIRED_TEXT = { sku: 100, name: 255, unit: 50 }
const INTEGER_FIELDS = ['reorder_level', 'safety_stock', 'lead_time_days']
const PRODUCT_FIELD_LABELS = {
  sku: 'SKU', name: 'Name', description: 'Description', category: 'Category', unit: 'Unit',
  cost_price: 'Cost price', selling_price: 'Selling price', reorder_level: 'Reorder level',
  safety_stock: 'Safety stock', lead_time_days: 'Lead time (days)',
}
const PRODUCT_VALIDATION_FIELDS = Object.fromEntries(
  Object.keys(PRODUCT_FIELD_LABELS).map((field) => [field, field]),
)

function formFromProduct(product) {
  return {
    ...product,
    description: product.description ?? '',
    category: product.category ?? '',
    cost_price: String(product.cost_price),
    selling_price: String(product.selling_price),
    reorder_level: String(product.reorder_level),
    safety_stock: String(product.safety_stock),
    lead_time_days: String(product.lead_time_days),
  }
}

function validate(values) {
  const errors = {}
  const add = (field, message) => { errors[field] = message }
  for (const [field, max] of Object.entries(REQUIRED_TEXT)) {
    const value = values[field].trim()
    if (!value) add(field, `${PRODUCT_FIELD_LABELS[field]} is required.`)
    else if (value.length > max) add(field, `${PRODUCT_FIELD_LABELS[field]} must be ${max} characters or fewer.`)
  }
  if (values.category.trim().length > 100) add('category', 'Category must be 100 characters or fewer.')
  for (const field of ['cost_price', 'selling_price']) {
    const value = values[field].trim()
    if (!value) add(field, `${PRODUCT_FIELD_LABELS[field]} is required.`)
    else {
      const amount = /^(?:\d+(?:\.\d{0,2})?|\.\d{1,2})$/.test(value)
      const [whole = '', fraction = ''] = value.split('.')
      const significantDigits = whole.replace(/^0+/, '').length + fraction.length
      if (!amount || significantDigits > 12) {
        add(field, `${PRODUCT_FIELD_LABELS[field]} must be a nonnegative amount with up to 12 digits and 2 decimal places.`)
      }
    }
  }
  for (const field of INTEGER_FIELDS) {
    if (!/^\d+$/.test(values[field]) || !Number.isSafeInteger(Number(values[field]))) {
      add(field, `${PRODUCT_FIELD_LABELS[field]} must be a nonnegative whole number.`)
    }
  }
  return errors
}

function toPayload(values) {
  return {
    sku: values.sku.trim(),
    name: values.name.trim(),
    description: values.description.trim() || null,
    category: values.category.trim() || null,
    unit: values.unit.trim(),
    cost_price: values.cost_price.trim(),
    selling_price: values.selling_price.trim(),
    reorder_level: Number(values.reorder_level),
    safety_stock: Number(values.safety_stock),
    lead_time_days: Number(values.lead_time_days),
    is_active: values.is_active,
  }
}

function changesOnly(original, candidate) {
  const changed = {}
  for (const [key, value] of Object.entries(candidate)) {
    const previous = original[key] ?? (key === 'description' || key === 'category' ? null : original[key])
    if (previous !== value) changed[key] = value
  }
  return changed
}

function apiFeedback(error) {
  if (!(error instanceof ApiError)) return 'The product could not be saved. Check your connection and try again.'
  if (error.status === 401) return 'Your session has expired. Sign in again to continue.'
  if (error.status === 403) return 'Only an owner can administer products. Your changes were not saved.'
  if (error.status === 404) return 'This product no longer exists. Return to the catalogue and refresh it.'
  if (error.status === 409 && /SKU/i.test(error.detail)) return 'That SKU is already in use. Choose a different SKU.'
  if (error.status === 409 && /unit/i.test(error.detail)) return 'The unit could not be changed because inventory history exists. Restore the original unit, then save other changes separately.'
  if (error.status === 409) return `${error.detail} Refresh the product and try again.`
  if (error.status === 422) return `The server rejected one or more values. Review the form and correct them. ${error.detail}`
  return error.detail || 'The product could not be saved. Please try again.'
}

export default function ProductFormPage({ productId }) {
  const editing = productId !== undefined
  const navigate = useNavigate()
  const [values, setValues] = useState(EMPTY_PRODUCT)
  const [original, setOriginal] = useState(null)
  const [loading, setLoading] = useState(editing)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const [validationErrors, setValidationErrors] = useState({})
  const fieldRefs = useRef({})

  useEffect(() => {
    const firstInvalidField = Object.keys(validationErrors)[0]
    if (firstInvalidField) fieldRefs.current[firstInvalidField]?.focus()
  }, [validationErrors])

  useEffect(() => {
    if (!editing) return undefined
    const controller = new AbortController()
    let current = true
    inventoryApi.getProduct(productId, { signal: controller.signal })
      .then((product) => {
        if (current) {
          const form = formFromProduct(product)
          setValues(form)
          setOriginal(toPayload(form))
        }
      })
      .catch((requestError) => {
        if (current) setError(apiFeedback(requestError))
      })
      .finally(() => { if (current) setLoading(false) })
    return () => { current = false; controller.abort() }
  }, [editing, productId])

  function change(event) {
    const { name, value, checked, type } = event.target
    const nextValues = { ...values, [name]: type === 'checkbox' ? checked : value }
    setValues(nextValues)
    setValidationErrors((previous) => {
      if (!(name in previous)) return previous
      const updated = { ...previous }
      const nextError = validate(nextValues)[name]
      if (nextError) updated[name] = nextError
      else delete updated[name]
      return updated
    })
  }

  async function submit(event) {
    event.preventDefault()
    const errors = validate(values)
    setValidationErrors(errors)
    setError('')
    if (Object.keys(errors).length) return
    const candidate = toPayload(values)
    const payload = editing ? changesOnly(original, candidate) : candidate
    if (editing && Object.keys(payload).length === 0) {
      setError('There are no changes to save.')
      return
    }
    setSaving(true)
    try {
      const product = editing
        ? await inventoryApi.updateProduct(productId, payload)
        : await inventoryApi.createProduct(payload)
      navigate(`/app/inventory/products/${product.id}`, { replace: true, state: { notice: editing ? 'Product updated.' : 'Product created.' } })
    } catch (requestError) {
      if (requestError instanceof ApiError && requestError.status === 422) {
        const parsed = parseFieldValidation(requestError.detail, PRODUCT_VALIDATION_FIELDS)
        setValidationErrors(parsed.fieldErrors)
        setError(parsed.generalMessage
          ? `${apiFeedback(requestError)} Unassociated details: ${parsed.generalMessage}`
          : 'The server rejected one or more values. Review the fields marked below and correct them.')
      } else {
        setError(apiFeedback(requestError))
      }
    } finally {
      setSaving(false)
    }
  }

  if (loading) return <p className="catalogue-status" role="status">Loading product form…</p>

  if (editing && error && !original) {
    return (
      <section className="product-form-page" aria-labelledby="product-form-heading">
        <Link className="back-link" to="/app/inventory">← Back to catalogue</Link>
        <h1 id="product-form-heading">Product unavailable</h1>
        <div className="catalogue-error" role="alert">{error}</div>
      </section>
    )
  }

  return (
    <section className="product-form-page" aria-labelledby="product-form-heading">
      <Link className="back-link" to={editing ? `/app/inventory/products/${productId}` : '/app/inventory'}>← {editing ? 'Back to product' : 'Back to catalogue'}</Link>
      <div className="product-form-heading">
        <p className="eyebrow">Owner product administration</p>
        <h1 id="product-form-heading">{editing ? 'Edit product' : 'Add product'}</h1>
        <p>Prices are entered as decimal amounts. The server validates every value when saved.</p>
      </div>
      {error && <div className="catalogue-error" role="alert">{error}</div>}
      {Object.keys(validationErrors).length > 0 && (
        <div className="catalogue-error" role="alert" aria-label="Validation errors">
          <p>Please correct the following:</p>
          <ul>{Object.entries(validationErrors).map(([field, message]) => <li key={field}>{message}</li>)}</ul>
        </div>
      )}
      {editing && <p className="unit-lock-note">Product units become immutable once a balance row or stock movement exists. If history exists, the server will reject a unit change; no requested unit change is silently removed.</p>}
      <form className="product-form" onSubmit={submit} noValidate>
        <div className="product-form-grid">
          {['sku', 'name', 'description', 'category', 'unit', 'cost_price', 'selling_price', 'reorder_level', 'safety_stock', 'lead_time_days'].map((field) => {
            const id = `product-${field}`
            const errorId = `${id}-error`
            const value = values[field] ?? ''
            const multiline = field === 'description'
            const numeric = ['cost_price', 'selling_price'].includes(field)
              ? 'decimal'
              : INTEGER_FIELDS.includes(field) ? 'numeric' : undefined
            return (
              <div className="form-field" key={field}>
                <label htmlFor={id}>{PRODUCT_FIELD_LABELS[field]}</label>
                {multiline ? (
                  <textarea id={id} name={field} value={value} onChange={change} rows="3"
                    ref={(element) => { fieldRefs.current[field] = element }}
                    aria-invalid={validationErrors[field] ? 'true' : undefined}
                    aria-describedby={validationErrors[field] ? errorId : undefined} />
                ) : (
                  <input id={id} name={field} type="text" inputMode={numeric} value={value} onChange={change}
                    required={['sku', 'name', 'unit', 'cost_price', 'selling_price'].includes(field)}
                    maxLength={REQUIRED_TEXT[field] || (field === 'category' ? 100 : undefined)}
                    ref={(element) => { fieldRefs.current[field] = element }}
                    aria-invalid={validationErrors[field] ? 'true' : undefined}
                    aria-describedby={validationErrors[field] ? errorId : undefined} />
                )}
                {validationErrors[field] && <span className="field-error" id={errorId}>{validationErrors[field]}</span>}
              </div>
            )
          })}
          <label className="product-active-toggle"><input name="is_active" type="checkbox" checked={values.is_active} onChange={change} /> Active product</label>
        </div>
        <div className="product-form-actions">
          <button className="primary-button" type="submit" disabled={saving}>{saving ? 'Saving…' : editing ? 'Save changes' : 'Create product'}</button>
          <Link className="secondary-button button-link" to={editing ? `/app/inventory/products/${productId}` : '/app/inventory'}>Cancel</Link>
        </div>
      </form>
    </section>
  )
}
