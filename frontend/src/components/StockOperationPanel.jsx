import { useEffect, useRef, useState } from 'react'
import { ApiError } from '../api/client.js'
import { inventoryApi } from '../api/inventory.js'
import { parseFieldValidation } from '../utils/fieldValidation.js'

const OPERATION_LABELS = {
  receive: 'Receive stock',
  issue: 'Issue stock',
  adjustment: 'Adjust to target balance',
}
const STOCK_FIELD_ALIASES = {
  quantity: 'quantity', target_quantity: 'quantity', reason: 'reason', reference: 'reference',
}

function normalizedParts(value) {
  const [wholePart = '', fractional = ''] = value.split('.')
  const whole = wholePart.replace(/^0+/, '') || '0'
  return { whole, fractional }
}

function isValidQuantity(value, { allowZero = false } = {}) {
  if (!/^(?:\d+(?:\.\d{0,3})?|\.\d{1,3})$/.test(value)) return false
  const { whole, fractional } = normalizedParts(value)
  if (whole.length > 11 || whole === '100000000000') return false
  if (!allowZero && whole === '0' && !/[1-9]/.test(fractional)) return false
  return true
}

function operationError(error, type) {
  if (!(error instanceof ApiError)) return 'The operation could not be completed. Check your connection and retry.'
  if (error.kind === 'uncertain') {
    return 'The operation may already have been processed. Do not submit it again immediately. Refresh the product balance and movement history, inspect the resulting state, and only then decide whether another submission is needed.'
  }
  if (error.status === 401) return 'Your session expired. Sign in again. The operation was not confirmed.'
  if (error.status === 403) return 'Only an owner can change stock. The operation was not applied.'
  if (error.status === 404) return 'This product no longer exists. Refresh the catalogue.'
  if (error.status === 409 && type === 'issue') {
    return 'The issue was not applied. Available stock may be insufficient, or inventory may be updating. Refresh the balance before retrying. Stock cannot become negative.'
  }
  if (error.status === 409) return 'Inventory is being updated or the requested stock is unavailable. Refresh the balance and retry.'
  if (error.status === 422) return `The server rejected the operation. Review the values and try again. ${error.detail}`
  if (error.kind === 'network') return 'StockWise could not be reached. The operation was not confirmed; check the balance before retrying.'
  if (error.status >= 500) return 'StockWise is temporarily unavailable. The operation was not confirmed; refresh the balance before retrying.'
  return error.detail || 'The operation could not be completed.'
}

function movementLabel(movement) {
  return `${movement.movement_type}: ${movement.quantity} (${movement.quantity_before} → ${movement.quantity_after})`
}

const UNCERTAIN_OUTCOME_MESSAGE = 'The operation may already have been processed. Do not submit it again immediately. Refresh the product balance and movement history, inspect the resulting state, and only then decide whether another submission is needed.'

export default function StockOperationPanel({
  product,
  balance,
  onSuccess,
  onRefreshBalance,
  submitStockOperation,
  onRefreshState,
  isOperationUnresolved,
  unresolvedOperation,
  storageRestoreError,
  storageReady,
  balanceRefreshing,
}) {
  const [type, setType] = useState('receive')
  const [quantity, setQuantity] = useState('')
  const [reason, setReason] = useState('')
  const [reference, setReference] = useState('')
  const [reviewing, setReviewing] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState('')
  const [success, setSuccess] = useState('')
  const [validationErrors, setValidationErrors] = useState({})
  const submittingRef = useRef(false)
  const fieldRefs = useRef({})
  const fieldIds = {
    quantity: `stock-${product.id}-quantity`,
    reason: `stock-${product.id}-reason`,
    reference: `stock-${product.id}-reference`,
  }
  const unresolved = Boolean(unresolvedOperation)
  const operationBlocked = unresolved || Boolean(storageRestoreError) || !storageReady
  const reconciliationError = unresolvedOperation?.error || ''
  const unresolvedMessage = unresolvedOperation?.status === 'confirmed'
    ? 'The stock operation was confirmed, but its balance and movement history still need reconciliation.'
    : unresolvedOperation?.status === 'pending'
      ? 'A stock operation is submitting in another tab, or that tab closed before recording its result. Reconciliation waits for any active submission to settle; refresh both balance and movement history before continuing.'
      : UNCERTAIN_OUTCOME_MESSAGE
  const displayedError = unresolved
    ? `${unresolvedMessage}${reconciliationError ? ` ${reconciliationError}` : ''}`
    : storageRestoreError || (!storageReady ? 'Checking shared stock-operation state. Stock controls remain disabled.' : error)

  useEffect(() => {
    const firstInvalidField = Object.keys(validationErrors)[0]
    if (firstInvalidField) fieldRefs.current[firstInvalidField]?.focus()
  }, [validationErrors])

  function fieldValidation(field, value, operationType = type) {
    if (field === 'quantity') {
      const allowZero = operationType === 'adjustment'
      if (!isValidQuantity(value, { allowZero })) {
        return allowZero
          ? 'Enter a target balance of zero or more, using no more than three decimal places.'
          : 'Enter a quantity greater than zero using no more than three decimal places.'
      }
    }
    if (field === 'reason') {
      if (operationType === 'adjustment' && !value.trim()) return 'A reason is required for a target-balance adjustment.'
      if (value.trim().length > 500) return 'Reason must be 500 characters or fewer.'
    }
    if (field === 'reference' && value.trim().length > 200) return 'Reference must be 200 characters or fewer.'
    return ''
  }

  function changeField(field, value) {
    if (field === 'quantity') setQuantity(value)
    if (field === 'reason') setReason(value)
    if (field === 'reference') setReference(value)
    setError('')
    setValidationErrors((previous) => {
      if (!(field in previous)) return previous
      const updated = { ...previous }
      const nextError = fieldValidation(field, value)
      if (nextError) updated[field] = nextError
      else delete updated[field]
      return updated
    })
  }

  function changeType(event) {
    setType(event.target.value)
    setQuantity('')
    setReason('')
    setReference('')
    setReviewing(false)
    setError('')
    setSuccess('')
    setValidationErrors({})
  }

  function continueToReview(event) {
    event.preventDefault()
    if (operationBlocked || isOperationUnresolved()) return
    setError('')
    setSuccess('')
    const errors = {
      quantity: fieldValidation('quantity', quantity),
      reason: fieldValidation('reason', reason),
      reference: fieldValidation('reference', reference),
    }
    for (const field of Object.keys(errors)) if (!errors[field]) delete errors[field]
    setValidationErrors(errors)
    if (Object.keys(errors).length) return
    setReviewing(true)
  }

  async function confirmOperation() {
    if (submittingRef.current || operationBlocked || isOperationUnresolved()) return
    submittingRef.current = true
    setSubmitting(true)
    setError('')
    try {
      const payload = {
        product_id: Number(product.id),
        ...(type === 'adjustment' ? { target_quantity: quantity } : { quantity }),
        ...(reason.trim() ? { reason: reason.trim() } : {}),
        ...(reference.trim() ? { reference: reference.trim() } : {}),
      }
      const submission = await submitStockOperation(product.id, () => type === 'receive'
        ? inventoryApi.receiveStock(payload)
        : type === 'issue'
          ? inventoryApi.issueStock(payload)
          : inventoryApi.adjustStock(payload))
      if (!submission.ok) {
        setError(submission.reason === 'already-locked'
          ? 'Another tab has reserved or is reconciling a stock operation for this product. Refresh the product state before continuing.'
          : 'Cross-tab coordination could not be completed. No operation was sent; stock controls remain disabled until coordination is available.')
        setReviewing(false)
        return
      }
      const { result, operationId } = submission

      if (result.movement) {
        setSuccess(`Operation confirmed. ${movementLabel(result.movement)} ${product.unit}. New balance: ${result.balance.quantity_on_hand} ${result.balance.unit}.`)
      } else {
        setSuccess(`No change was needed. The target balance is already ${result.balance.quantity_on_hand} ${result.balance.unit}; no movement was recorded.`)
      }
      setReviewing(false)
      setQuantity('')
      setReason('')
      setReference('')
      await onSuccess(result, operationId)
    } catch (requestError) {
      if (requestError instanceof ApiError && requestError.status === 422) {
        const parsed = parseFieldValidation(requestError.detail, STOCK_FIELD_ALIASES)
        setValidationErrors(parsed.fieldErrors)
        setError(parsed.generalMessage
          ? `${operationError(requestError, type)} Unassociated details: ${parsed.generalMessage}`
          : 'The server rejected the operation. Correct the fields marked below.')
        setReviewing(false)
      } else {
        setError(operationError(requestError, type))
      }
    } finally {
      submittingRef.current = false
      setSubmitting(false)
    }
  }

  async function reconcileUncertainOutcome() {
    if (!unresolved || unresolvedOperation?.reconciling) return
    const result = await onRefreshState()
    if (result?.ok) {
      setError('')
      setSuccess('Balance and movement history were refreshed. Inspect them before deciding whether to submit another operation.')
    }
  }

  const adjustment = type === 'adjustment'
  const operationDescription = adjustment
    ? 'This sets the product balance to the target you enter. It is not an incremental receipt or issue.'
    : type === 'issue'
      ? 'The server will reject an issue that exceeds available stock. Stock cannot become negative.'
      : 'The server records the received quantity and resulting balance.'

  return (
    <section className="stock-operation-panel" aria-labelledby="stock-operation-heading">
      <div className="stock-operation-header">
        <div>
          <p className="eyebrow">Owner stock operation</p>
          <h2 id="stock-operation-heading">Record stock movement</h2>
        </div>
      </div>

      <dl className="operation-product-context">
        <div><dt>Product</dt><dd>{product.name}</dd></div>
        <div><dt>SKU</dt><dd>{product.sku}</dd></div>
        <div><dt>Unit</dt><dd>{product.unit}</dd></div>
        <div><dt>Current balance</dt><dd>{balance.quantity_on_hand} {balance.unit}<button className="inline-refresh-button" type="button" disabled={balanceRefreshing} onClick={onRefreshBalance}>{balanceRefreshing ? 'Refreshing…' : 'Refresh balance'}</button></dd></div>
      </dl>

      <p className="operation-guidance">{operationDescription}</p>
      {displayedError && <div className="catalogue-error" role="alert">
        <p>{displayedError}</p>
        {Object.keys(validationErrors).length > 0 && <ul>{Object.entries(validationErrors).map(([field, message]) => <li key={field}>{message}</li>)}</ul>}
        {unresolved && <button className="secondary-button" type="button" disabled={unresolvedOperation.reconciling} onClick={reconcileUncertainOutcome}>
          {unresolvedOperation.reconciling ? 'Refreshing balance and history…' : 'Refresh balance and movement history'}
        </button>}
      </div>}
      {success && <div className="operation-success" role="status">{success}</div>}
      {!displayedError && Object.keys(validationErrors).length > 0 && <div className="catalogue-error" role="alert" aria-label="Validation errors">
        <p>Please correct the following:</p>
        <ul>{Object.entries(validationErrors).map(([field, message]) => <li key={field}>{message}</li>)}</ul>
      </div>}

      {!reviewing ? (
        <form className="stock-operation-form" onSubmit={continueToReview} noValidate>
          <label htmlFor={`stock-${product.id}-operation`}>Operation
              <select id={`stock-${product.id}-operation`} aria-label="Stock operation" value={type} onChange={changeType} disabled={operationBlocked}>
              <option value="receive">Receive stock</option>
              <option value="issue">Issue stock</option>
              <option value="adjustment">Set target balance</option>
            </select>
          </label>
          <div className="form-field">
          <label htmlFor={fieldIds.quantity}>{adjustment ? 'Target balance' : 'Quantity'}
            <input
              id={fieldIds.quantity}
              aria-label={adjustment ? 'Target balance' : 'Quantity'}
              type="text"
              inputMode="decimal"
              value={quantity}
              onChange={(event) => { changeField('quantity', event.target.value); setSuccess('') }}
              disabled={operationBlocked}
              required
              ref={(element) => { fieldRefs.current.quantity = element }}
              aria-invalid={validationErrors.quantity ? 'true' : undefined}
              aria-describedby={validationErrors.quantity ? `${fieldIds.quantity}-error` : undefined}
            />
          </label>
          {validationErrors.quantity && <span className="field-error" id={`${fieldIds.quantity}-error`}>{validationErrors.quantity}</span>}
          </div>
          <div className="form-field">
            <label htmlFor={fieldIds.reason}>Reason {adjustment ? '(required)' : '(optional)'}</label>
            <input id={fieldIds.reason} aria-label="Reason" type="text" maxLength={500} required={adjustment} value={reason} onChange={(event) => changeField('reason', event.target.value)} disabled={operationBlocked}
              ref={(element) => { fieldRefs.current.reason = element }} aria-invalid={validationErrors.reason ? 'true' : undefined}
              aria-describedby={validationErrors.reason ? `${fieldIds.reason}-error` : undefined} />
            {validationErrors.reason && <span className="field-error" id={`${fieldIds.reason}-error`}>{validationErrors.reason}</span>}
          </div>
          <div className="form-field">
            <label htmlFor={fieldIds.reference}>Reference (optional)</label>
            <input id={fieldIds.reference} aria-label="Reference" type="text" maxLength={200} value={reference} onChange={(event) => changeField('reference', event.target.value)} disabled={operationBlocked}
              ref={(element) => { fieldRefs.current.reference = element }} aria-invalid={validationErrors.reference ? 'true' : undefined}
              aria-describedby={validationErrors.reference ? `${fieldIds.reference}-error` : undefined} />
            {validationErrors.reference && <span className="field-error" id={`${fieldIds.reference}-error`}>{validationErrors.reference}</span>}
          </div>
          <button className="primary-button" type="submit" disabled={operationBlocked}>Review operation</button>
        </form>
      ) : (
        <div className="operation-review" aria-labelledby="operation-review-heading">
          <h3 id="operation-review-heading">Review before confirmation</h3>
          <p>{OPERATION_LABELS[type]}: <strong>{quantity} {product.unit}</strong></p>
          {reason.trim() && <p>Reason: {reason.trim()}</p>}
          {reference.trim() && <p>Reference: {reference.trim()}</p>}
          <p>Current balance: {balance.quantity_on_hand} {balance.unit}</p>
          <div className="product-form-actions">
          <button className="primary-button" type="button" disabled={submitting || operationBlocked} onClick={confirmOperation}>
              {submitting ? 'Submitting…' : `Confirm ${type === 'adjustment' ? 'adjustment' : type}`}
            </button>
            <button className="secondary-button" type="button" disabled={submitting || operationBlocked} onClick={() => setReviewing(false)}>Back to edit</button>
          </div>
        </div>
      )}
    </section>
  )
}
