import { ApiError, apiRequest } from './client.js'

export const SALE_PAGE_SIZE = 20

const IDEMPOTENCY_KEY_PATTERN = /^[A-Za-z0-9_-]{16,128}$/
const SALE_DECIMAL_FIELDS = ['total_amount', 'quantity', 'unit_price', 'line_total']

function isRecord(value) {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
}

function isSafeIntegerAtLeast(value, minimum) {
  return Number.isSafeInteger(value) && value >= minimum
}

function isDecimal(value, maxDecimalPlaces, allowZero, maxDigits = 19) {
  if (typeof value !== 'string' || !/^\d+(?:\.\d+)?$/.test(value)) return false
  const [whole, fraction = ''] = value.split('.')
  if (fraction.length > maxDecimalPlaces) return false
  const significantDigits = whole.replace(/^0+/, '').length + fraction.length
  if (significantDigits > maxDigits) return false
  const scaled = BigInt(`${whole}${fraction.padEnd(maxDecimalPlaces, '0')}`)
  return allowZero || scaled > 0n
}

function isTimestamp(value) {
  return typeof value === 'string'
    && /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$/.test(value)
    && Number.isFinite(Date.parse(value))
}

function isSaleItem(value) {
  return isRecord(value)
    && isSafeIntegerAtLeast(value.id, 1)
    && isSafeIntegerAtLeast(value.product_id, 1)
    && typeof value.product_sku === 'string'
    && value.product_sku.trim().length > 0
    && typeof value.product_name === 'string'
    && value.product_name.trim().length > 0
    && isDecimal(value.quantity, 3, false, 14)
    && isDecimal(value.unit_price, 2, true, 12)
    && isDecimal(value.line_total, 2, true)
    && isSafeIntegerAtLeast(value.stock_movement_id, 1)
}

export function isSaleResponse(value) {
  return isRecord(value)
    && isSafeIntegerAtLeast(value.id, 1)
    && isTimestamp(value.sold_at)
    && (value.reference === null
      || (typeof value.reference === 'string' && value.reference.length <= 200))
    && isDecimal(value.total_amount, 2, true)
    && isTimestamp(value.created_at)
    && Array.isArray(value.items)
    && value.items.length > 0
    && value.items.every(isSaleItem)
}

function requireSaleResponse(value) {
  if (!isSaleResponse(value)) {
    throw new ApiError(null, 'The server returned an invalid sale response.', 'protocol')
  }
  return value
}

function isSalesPage(value, requestedPage, requestedPageSize) {
  if (
    !isRecord(value)
    || !Array.isArray(value.items)
    || !isSafeIntegerAtLeast(value.total, 0)
    || !isSafeIntegerAtLeast(value.page, 1)
    || value.page !== requestedPage
    || !isSafeIntegerAtLeast(value.page_size, 1)
    || value.page_size !== requestedPageSize
    || !isSafeIntegerAtLeast(value.total_pages, 0)
    || typeof value.has_next !== 'boolean'
    || typeof value.has_previous !== 'boolean'
  ) {
    return false
  }

  const expectedTotalPages = value.total === 0 ? 0 : Math.ceil(value.total / value.page_size)
  const expectedItemCount = Math.min(
    value.page_size,
    Math.max(0, value.total - (value.page - 1) * value.page_size),
  )
  return value.total_pages === expectedTotalPages
    && value.items.length === expectedItemCount
    && value.items.every(isSaleResponse)
    && value.has_next === (value.page < value.total_pages)
    && value.has_previous === (value.page > 1 && value.total_pages > 0)
}

export const salesApi = {
  async listSales({
    page = 1,
    page_size = SALE_PAGE_SIZE,
    product_id,
    sold_from,
    sold_before,
    signal,
  } = {}) {
    const query = new URLSearchParams({ page: String(page), page_size: String(page_size) })
    if (product_id !== undefined && product_id !== null) query.set('product_id', String(product_id))
    if (sold_from) query.set('sold_from', sold_from)
    if (sold_before) query.set('sold_before', sold_before)

    const result = await apiRequest(`/sales?${query.toString()}`, {
      signal,
      decimalFields: SALE_DECIMAL_FIELDS,
    })
    if (!isSalesPage(result, page, page_size)) {
      throw new ApiError(null, 'The server returned an invalid sales history page.', 'protocol')
    }
    return result
  },

  async getSale(saleId, { signal } = {}) {
    if (!Number.isSafeInteger(Number(saleId)) || Number(saleId) < 1) {
      throw new TypeError('Sale ID must be a positive integer.')
    }
    const result = await apiRequest(`/sales/${encodeURIComponent(saleId)}`, {
      signal,
      decimalFields: SALE_DECIMAL_FIELDS,
    })
    return requireSaleResponse(result)
  },

  async createSale(payload, idempotencyKey) {
    if (typeof idempotencyKey !== 'string' || !IDEMPOTENCY_KEY_PATTERN.test(idempotencyKey)) {
      throw new TypeError('A valid Idempotency-Key is required.')
    }
    const result = await apiRequest('/sales', {
      method: 'POST',
      body: payload,
      headers: { 'Idempotency-Key': idempotencyKey },
      decimalFields: SALE_DECIMAL_FIELDS,
    })
    return requireSaleResponse(result)
  },
}
